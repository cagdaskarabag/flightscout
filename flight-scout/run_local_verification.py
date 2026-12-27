#!/usr/bin/env python3
"""Flight Scout — Option A: Local Verification & Diagnostic Bundle Script.

Runs comprehensive local checks without modifying your real SQLite database,
invokes standalone spot_check.py (read-only) to include sampled offer quality
results, and writes a single sanitized, shareable report file:
  verification_output_YYYY-MM-DD_HHMMSS.txt

Usage (inside flight-scout/):
  .venv/bin/python run_local_verification.py
  # or:
  python3 run_local_verification.py

Optional:
  Put real copied flight text/HTML snippets into ./real_captures/
  (e.g. google_flights.txt, skyscanner.txt) to include parser reconciliation
  diagnostics in the report.
  Pass --skip-spot-check to omit the spot_check.py section.
"""

from __future__ import annotations

import argparse
import http.client
import importlib
import importlib.util
import json
import os
import platform
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import (  # noqa: E402
    APP_VERSION,
    BIND_HOST,
    BIND_PORT,
    CNB_DAILY_URL,
    DB_PATH,
    ECB_DAILY_XML_URL,
    FX_HTTP_TIMEOUT_SECONDS,
    REPORTS_DIR,
)
from app.db import FlightScoutRepository  # noqa: E402
from app.models import PassengerComposition, VerificationStatus  # noqa: E402
from app.reporting.reporter import RunReporter  # noqa: E402
from app.services.auto_runner import assess_parallel_capacity  # noqa: E402
from app.services.deeplinks import generate_prioritized_batches  # noqa: E402
from app.services.fx import FxService, parse_cnb_daily_txt, parse_ecb_daily_xml  # noqa: E402
from app.services.matching import match_offer_against_history  # noqa: E402
from app.services.parsers import parse_smart_import  # noqa: E402
from app.services.ranking import rank_offers  # noqa: E402
from app.utils.security import sanitize_text_for_log  # noqa: E402


class ReportWriter:
    def __init__(self) -> None:
        self.sections: list[str] = []
        self.summary_rows: list[tuple[str, str, str]] = []

    def record(self, check_name: str, status: str, detail: str) -> None:
        self.summary_rows.append((check_name, status, detail))
        print(f"[{status:4s}] {check_name} — {detail}")

    def add_section(self, title: str, lines: list[str]) -> None:
        self.sections.append(f"\n## {title}\n" + "\n".join(lines) + "\n")

    def render(self) -> str:
        header = [
            f"# Flight Scout v{APP_VERSION} — Local Verification Report",
            f"version: {APP_VERSION}",
            f"generated_at_utc: {datetime.now(timezone.utc).replace(microsecond=0).isoformat()}",
            f"project_root: {PROJECT_ROOT}",
            "",
            "## Summary",
        ]
        for name, status, detail in self.summary_rows:
            safe_detail = sanitize_text_for_log(detail, max_bytes=1024)
            header.append(f"- [{status}] {name}: {safe_detail}")
        counts = {"PASS": 0, "FAIL": 0, "WARN": 0, "SKIP": 0}
        for _, status, _ in self.summary_rows:
            counts[status] = counts.get(status, 0) + 1
        header.append(
            f"\nTotals: PASS={counts['PASS']}  FAIL={counts['FAIL']}  "
            f"WARN={counts['WARN']}  SKIP={counts['SKIP']}"
        )
        return "\n".join(header) + "\n" + "".join(self.sections)


def section_environment(rw: ReportWriter) -> None:
    lines: list[str] = [
        f"os: {platform.system()} {platform.release()} ({platform.machine()})",
        f"python_executable: {sys.executable}",
        f"python_version: {sys.version.split()[0]}",
        f"venv_active: {sys.prefix != sys.base_prefix}",
        f"effective_uid_is_root: {os.geteuid() == 0 if hasattr(os, 'geteuid') else 'N/A'}",
    ]
    if os.path.exists("/etc/os-release"):
        try:
            for ln in Path("/etc/os-release").read_text(encoding="utf-8", errors="replace").splitlines():
                if ln.startswith(("PRETTY_NAME=", "VERSION_ID=")):
                    lines.append(ln)
        except OSError:
            pass

    missing_pkgs: list[str] = []
    for pkg in ("fastapi", "uvicorn", "pydantic", "multipart", "playwright", "pytest", "sqlite3"):
        try:
            mod = importlib.import_module(pkg)
            ver = getattr(mod, "__version__", getattr(mod, "sqlite_version", "stdlib"))
            lines.append(f"pkg.{pkg}: OK ({ver})")
        except ImportError:
            lines.append(f"pkg.{pkg}: MISSING")
            missing_pkgs.append(pkg)

    for sh in ("kurulum.sh", "start.sh"):
        p = PROJECT_ROOT / sh
        if not p.exists():
            lines.append(f"script.{sh}: MISSING")
            rw.record(f"Script {sh}", "FAIL", "File not found")
            continue
        is_exec = os.access(p, os.X_OK)
        rc = subprocess.run(["bash", "-n", str(p)], capture_output=True, text=True)
        ok = rc.returncode == 0
        lines.append(f"script.{sh}: exists=True executable={is_exec} bash_n_rc={rc.returncode}")
        if not ok:
            lines.append(sanitize_text_for_log(rc.stderr, 1024))
        rw.record(
            f"Script {sh}",
            "PASS" if ok else "FAIL",
            f"bash -n rc={rc.returncode}, executable={is_exec}",
        )

    if missing_pkgs:
        rw.record("Python Dependencies", "WARN", f"Missing in current interpreter: {', '.join(missing_pkgs)}")
    else:
        rw.record("Python Dependencies", "PASS", "All required packages importable")

    cap = assess_parallel_capacity(requested_max=3)
    lines.append(
        f"parallel_capacity: cpu_count={cap['cpu_count']} mem_total_mb={cap['mem_total_mb']} "
        f"mem_available_mb={cap['mem_available_mb']} recommended_max_workers={cap['recommended_max_workers']}"
    )
    rw.record(
        "Parallel Browser Capacity",
        "PASS" if cap["recommended_max_workers"] >= 2 else "WARN",
        f"{cap['reason']} -> max_workers={cap['recommended_max_workers']} (3-provider parallel OK={cap['can_run_parallel_3']})",
    )

    rw.add_section("1. Environment & Dependencies", lines)


def section_offline_tests(rw: ReportWriter) -> None:
    lines: list[str] = []
    tests_dir = PROJECT_ROOT / "tests"
    if not tests_dir.exists():
        rw.record("Offline Test Suite", "FAIL", "tests/ directory missing")
        rw.add_section("2. Offline Test Suite", ["tests/ directory not found."])
        return

    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    has_pytest = importlib.util.find_spec("pytest") is not None
    if has_pytest:
        cmd = [sys.executable, "-m", "pytest", "-v", "tests"]
        runner = "pytest"
    else:
        cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"]
        runner = "unittest"

    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT), env=env, capture_output=True, text=True, timeout=60)
    elapsed = time.monotonic() - t0
    lines.append(f"runner: {runner}")
    lines.append(f"returncode: {proc.returncode}")
    lines.append(f"duration_s: {elapsed:.3f}")
    output = sanitize_text_for_log((proc.stdout + "\n" + proc.stderr).strip(), max_bytes=16384)
    lines.append("```")
    lines.append(output)
    lines.append("```")
    rw.record(
        f"Offline Tests ({runner})",
        "PASS" if proc.returncode == 0 else "FAIL",
        f"exit={proc.returncode} in {elapsed:.2f}s",
    )
    rw.add_section("2. Offline Test Suite", lines)


def _fetch_url(url: str, timeout: float) -> tuple[int, str, float]:
    t0 = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": "FlightScout-LocalCheck/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return resp.status, raw, time.monotonic() - t0


def section_live_fx(rw: ReportWriter, skip_network: bool) -> dict[str, Decimal]:
    lines: list[str] = []
    sample_rates: dict[str, Decimal] = {}
    if skip_network:
        rw.record("Live CNB FX Fetch", "SKIP", "--skip-network specified")
        rw.record("Live ECB FX Fetch", "SKIP", "--skip-network specified")
        rw.add_section("3. Live Keyless FX Feeds (Read-Only)", ["Skipped via --skip-network."])
        return sample_rates

    # CNB daily.txt
    try:
        status, raw, dt = _fetch_url(CNB_DAILY_URL, FX_HTTP_TIMEOUT_SECONDS)
        records = {r.currency: r for r in parse_cnb_daily_txt(raw)}
        picks = {c: str(records[c].czk_per_unit) for c in ("EUR", "USD", "GBP", "TRY", "PLN") if c in records}
        r_date = records["EUR"].rate_date if "EUR" in records else "Unknown"
        lines.append(f"CNB: http={status} time={dt:.2f}s currencies={len(records)} rate_date={r_date} sample={picks}")
        for c in ("EUR", "USD", "GBP"):
            if c in records:
                sample_rates[c] = records[c].czk_per_unit
        rw.record("Live CNB FX Fetch", "PASS", f"HTTP {status}, {len(records)} currencies, rate_date={r_date}")
    except Exception as exc:
        lines.append(f"CNB: FAILED ({type(exc).__name__}: {sanitize_text_for_log(str(exc), 300)})")
        rw.record("Live CNB FX Fetch", "WARN", f"{type(exc).__name__} (fallback ECB will be tested)")

    # ECB daily XML
    try:
        status, raw, dt = _fetch_url(ECB_DAILY_XML_URL, FX_HTTP_TIMEOUT_SECONDS)
        records = {r.currency: r for r in parse_ecb_daily_xml(raw)}
        picks = {c: str(records[c].czk_per_unit) for c in ("EUR", "USD", "GBP", "TRY", "PLN") if c in records}
        r_date = records["EUR"].rate_date if "EUR" in records else "Unknown"
        lines.append(f"ECB: http={status} time={dt:.2f}s currencies={len(records)} rate_date={r_date} sample={picks}")
        if not sample_rates:
            for c in ("EUR", "USD", "GBP"):
                if c in records:
                    sample_rates[c] = records[c].czk_per_unit
        rw.record("Live ECB FX Fetch", "PASS", f"HTTP {status}, {len(records)} currencies, rate_date={r_date}")
    except Exception as exc:
        lines.append(f"ECB: FAILED ({type(exc).__name__}: {sanitize_text_for_log(str(exc), 300)})")
        rw.record("Live ECB FX Fetch", "WARN", f"{type(exc).__name__}")

    rw.add_section("3. Live Keyless FX Feeds (Read-Only)", lines)
    return sample_rates


def _raw_http_request(
    host: str,
    port: int,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], str]:
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        data = resp.read().decode("utf-8", errors="replace")
        return resp.status, resp_headers, data
    finally:
        conn.close()


def section_live_server(rw: ReportWriter, host: str, port: int) -> None:
    lines: list[str] = []
    # Quick TCP probe
    try:
        with socket.create_connection((host, port), timeout=1.5):
            pass
    except OSError:
        lines.append(f"Server not reachable at http://{host}:{port} (start it with ./start.sh to run HTTP checks).")
        rw.record("Live Localhost Server", "SKIP", f"Not listening on {host}:{port}")
        rw.add_section("4. Live Server & Security Middleware Checks", lines)
        return

    try:
        status, hdrs, body = _raw_http_request(host, port, "GET", "/", {"Host": f"{host}:{port}"})
        lines.append(f"GET /: status={status} bytes={len(body)}")
        sec_hdrs = {
            "content-security-policy": hdrs.get("content-security-policy", ""),
            "x-content-type-options": hdrs.get("x-content-type-options", ""),
            "x-frame-options": hdrs.get("x-frame-options", ""),
            "referrer-policy": hdrs.get("referrer-policy", ""),
        }
        lines.append(f"security_headers: {json.dumps(sec_hdrs)}")
        hdr_ok = (
            status == 200
            and sec_hdrs["x-content-type-options"].lower() == "nosniff"
            and sec_hdrs["x-frame-options"].upper() == "DENY"
            and "default-src 'self'" in sec_hdrs["content-security-policy"]
        )
        rw.record("GET / + Security Headers", "PASS" if hdr_ok else "FAIL", f"HTTP {status}, CSP/headers={'OK' if hdr_ok else 'MISSING'}")

        # Bootstrap + read-only API endpoints
        bs_status, _, bs_body = _raw_http_request(host, port, "GET", "/api/bootstrap", {"Host": f"{host}:{port}"})
        csrf_present = False
        if bs_status == 200:
            parsed = json.loads(bs_body)
            csrf_present = bool(parsed.get("csrf_token"))
            lines.append(
                f"GET /api/bootstrap: status=200 csrf_present={csrf_present} "
                f"searches={len(parsed.get('searches', []))} fx_rates={len(parsed.get('fx_rates', []))} "
                f"source_verifications={len(parsed.get('source_verifications', []))}"
            )
        rw.record("GET /api/bootstrap", "PASS" if (bs_status == 200 and csrf_present) else "FAIL", f"HTTP {bs_status}, csrf={csrf_present}")

        for ep in ("/api/fx", "/api/rankings", "/api/history"):
            st, _, ep_body = _raw_http_request(host, port, "GET", ep, {"Host": f"{host}:{port}"})
            lines.append(f"GET {ep}: status={st} bytes={len(ep_body)}")
            if st != 200:
                rw.record(f"GET {ep}", "FAIL", f"HTTP {st}")

        # Security rejection checks (MUST return 403!)
        evil_host_st, _, _ = _raw_http_request(host, port, "GET", "/api/bootstrap", {"Host": "evil.example.com"})
        lines.append(f"Bad Host header test: status={evil_host_st} (expected 403)")
        rw.record("Security: Bad Host Rejected", "PASS" if evil_host_st == 403 else "FAIL", f"HTTP {evil_host_st} (expected 403)")

        evil_org_st, _, _ = _raw_http_request(
            host,
            port,
            "GET",
            "/api/bootstrap",
            {"Host": f"{host}:{port}", "Origin": "https://evil.example.com"},
        )
        lines.append(f"Bad Origin header test: status={evil_org_st} (expected 403)")
        rw.record("Security: Bad Origin Rejected", "PASS" if evil_org_st == 403 else "FAIL", f"HTTP {evil_org_st} (expected 403)")

        no_csrf_st, _, _ = _raw_http_request(
            host,
            port,
            "POST",
            "/api/fx/refresh",
            {"Host": f"{host}:{port}", "Content-Type": "application/json"},
            body=b"{}",
        )
        lines.append(f"Missing CSRF POST test: status={no_csrf_st} (expected 403)")
        rw.record("Security: Missing CSRF Rejected", "PASS" if no_csrf_st == 403 else "FAIL", f"HTTP {no_csrf_st} (expected 403)")

    except Exception as exc:
        lines.append(f"ERROR during live HTTP tests: {type(exc).__name__}: {exc}")
        rw.record("Live Localhost Server", "FAIL", f"{type(exc).__name__}: {exc}")

    rw.add_section("4. Live Server & Security Middleware Checks", lines)


def section_isolated_e2e(rw: ReportWriter, live_rates: dict[str, Decimal]) -> None:
    """Run full pipeline inside a temp folder without touching real DB or reports."""
    lines: list[str] = []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "e2e_temp.db"
            repo = FlightScoutRepository(db_path)
            fx_svc = FxService(repo)
            if live_rates:
                for cur, rate in live_rates.items():
                    fx_svc.set_manual_rate(cur, rate, date.today().isoformat())
            else:
                fx_svc.set_manual_rate("EUR", Decimal("25.10"), date.today().isoformat())

            w_start = date.today() + timedelta(days=45)
            w_end = w_start + timedelta(days=14)
            pax = PassengerComposition(adults=2, child_ages=(6,), infants_lap=0, infants_seat=0)
            theo, rep_cnt, batches = generate_prioritized_batches(
                "PRG", ["IST", "BCN"], w_start, w_end, 7, 2, pax, ("Google Flights", "Skyscanner")
            )
            lines.append(f"deep_links: theoretical={theo} link_represented={rep_cnt} batches={len(batches)}")

            fixtures_dir = PROJECT_ROOT / "tests" / "fixtures"
            all_offers = []
            for fname, fmt in (
                ("google_flights_sample.txt", "text"),
                ("google_flights_sample.html", "html"),
                ("skyscanner_sample.txt", "text"),
                ("offers_sample.csv", "csv"),
                ("offers_sample.json", "json"),
            ):
                raw = (fixtures_dir / fname).read_text(encoding="utf-8")
                offers, recon = parse_smart_import(
                    raw, fmt, "auto", date.today().isoformat(), f"imp_{fname}",
                    origin_default="PRG", dest_default="IST",
                    verification_status=VerificationStatus.UNVERIFIED_FIXTURE.value,
                )
                for o in offers:
                    if o.price_original is not None and o.currency_original:
                        czk, rate = fx_svc.convert_to_czk(o.price_original, o.currency_original, allow_network=False)
                        if czk is not None and rate is not None:
                            o.price_czk = czk
                            o.fx_source = rate.source
                            o.fx_rate_date = rate.rate_date
                all_offers.extend(offers)
                lines.append(
                    f"fixture {fname}: source={recon.source_detected} candidates={recon.candidate_blocks_detected} "
                    f"parsed={recon.parsed_offers_count} needs_review={recon.needs_review_count} "
                    f"unparseable={len(recon.unparseable_blocks)}"
                )

            ranked = rank_offers(all_offers, value_per_hour_czk=400.0)
            lines.append(f"ranking_summary: {json.dumps(ranked['summary_counts'])}")
            if len(all_offers) >= 2:
                match = match_offer_against_history(all_offers[0], all_offers[1:])
                lines.append(f"sample_match: type={match.match_type} reasons={match.reasons}")

            rep = RunReporter(tmp_path / "reports")
            rep_file = rep.finalize("SUCCESS", "Isolated E2E check completed", exit_code=0)
            lines.append(f"atomic_report_ok: {rep_file.exists()} bytes={rep_file.stat().st_size}")

        rw.record("Isolated Temp-DB E2E Pipeline", "PASS", f"theo={theo}, fixtures_parsed={len(all_offers)}, ranking=OK")
    except Exception as exc:
        lines.append(f"ERROR: {type(exc).__name__}: {exc}")
        rw.record("Isolated Temp-DB E2E Pipeline", "FAIL", f"{type(exc).__name__}: {exc}")

    rw.add_section("5. Isolated End-to-End Pipeline Check (Temp DB)", lines)


def section_real_captures(rw: ReportWriter) -> None:
    cap_dir = PROJECT_ROOT / "real_captures"
    lines: list[str] = []
    if not cap_dir.exists():
        lines.append("Optional folder ./real_captures/ does not exist.")
        lines.append("Tip: save genuine copied browser results (e.g. google_flights.txt, skyscanner.html) in ./real_captures/ and re-run this script.")
        rw.record("Real-World Capture Files", "SKIP", "No ./real_captures/ folder yet")
        rw.add_section("6. Real-World Capture Parser Check (Optional)", lines)
        return

    files = sorted(p for p in cap_dir.iterdir() if p.is_file() and p.suffix.lower() in {".txt", ".html", ".htm", ".csv", ".json"})
    if not files:
        lines.append("./real_captures/ exists but contains no .txt/.html/.csv/.json files.")
        rw.record("Real-World Capture Files", "SKIP", "./real_captures/ is empty")
        rw.add_section("6. Real-World Capture Parser Check (Optional)", lines)
        return

    distinct_sources: set[str] = set()
    non_empty_files = 0
    for p in files:
        ext = p.suffix.lower()
        fmt = "html" if ext in (".html", ".htm") else ext.lstrip(".")
        raw = p.read_text(encoding="utf-8", errors="replace")[: 2 * 1024 * 1024]
        if not raw.strip():
            lines.append(f"### {p.name} (0 chars — EMPTY, paste copied browser results into this file)")
            continue
        non_empty_files += 1
        offers, recon = parse_smart_import(
            raw, fmt, "auto", date.today().isoformat(), f"real_{p.stem}",
            origin_default="PRG", verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
        )
        distinct_sources.add(recon.source_detected)
        lines.append(
            f"### {p.name} ({len(raw)} chars)\n"
            f"- detected_source: {recon.source_detected}\n"
            f"- format: {recon.input_format}\n"
            f"- candidates: {recon.candidate_blocks_detected}, parsed: {recon.parsed_offers_count}, "
            f"needs_review: {recon.needs_review_count}, unparseable: {len(recon.unparseable_blocks)}\n"
            f"- warnings: {recon.warnings}"
        )
        for idx, o in enumerate(offers[:5], start=1):
            lines.append(
                f"  - offer[{idx}]: {o.origin_actual or '?'}->{o.destination_actual or '?'} "
                f"dates={o.departure_date or '?'}/{o.return_date or '?'} "
                f"airline={o.outbound_airline} fnums={o.outbound_flight_numbers} "
                f"stops={o.outbound_stops}/{o.return_stops} dur_min={o.total_journey_duration_min} "
                f"bag={o.baggage_info} price={o.price_original} {o.currency_original} scope={o.price_scope} "
                f"mismatch={o.airport_mismatch} uncertain={o.uncertain_fields}"
            )
        if recon.unparseable_blocks:
            lines.append("  - unparseable_sample (sanitized):")
            for blk in recon.unparseable_blocks[:3]:
                lines.append(f"    > {sanitize_text_for_log(blk, 400)}")

    if non_empty_files == 0:
        rw.record("Real-World Capture Files", "SKIP", f"{len(files)} file(s) found but all are empty")
    else:
        rw.record(
            "Real-World Capture Files",
            "PASS" if len(distinct_sources) >= 2 else "WARN",
            f"{non_empty_files} non-empty file(s), {len(distinct_sources)} distinct source(s): {', '.join(sorted(distinct_sources))}",
        )
    rw.add_section("6. Real-World Capture Parser Check (Optional)", lines)


def section_existing_state(rw: ReportWriter) -> None:
    lines: list[str] = []
    if DB_PATH.exists():
        perms = oct(DB_PATH.stat().st_mode & 0o777)
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        try:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            lines.append(f"db_path: {DB_PATH} perms={perms} journal_mode={mode}")
            for tbl in ("searches", "fx_rates", "import_batches", "offers", "offer_matches", "source_verifications"):
                try:
                    cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl};").fetchone()[0]
                    lines.append(f"table.{tbl}_rows: {cnt}")
                except sqlite3.Error as exc:
                    lines.append(f"table.{tbl}_error: {exc}")
            # Summarize verified real-world sources (no PII)
            try:
                rows = conn.execute(
                    "SELECT source_name, capture_date, input_format, parsed_count FROM source_verifications ORDER BY recorded_at DESC LIMIT 10;"
                ).fetchall()
                if rows:
                    lines.append("source_verifications_recent:")
                    for r in rows:
                        lines.append(f"  - source={r[0]} date={r[1]} format={r[2]} parsed={r[3]}")
            except sqlite3.Error:
                pass
            rw.record("Existing SQLite DB Audit", "PASS", f"journal_mode={mode}, perms={perms}")
        finally:
            conn.close()
    else:
        lines.append(f"No database file yet at {DB_PATH}.")
        rw.record("Existing SQLite DB Audit", "SKIP", "DB not created yet")

    if REPORTS_DIR.exists():
        runs = sorted([p for p in REPORTS_DIR.iterdir() if p.is_dir()], key=lambda p: p.name)
        lines.append(f"\nreports_count: {len(runs)}")
        if runs:
            latest = runs[-1]
            contents = sorted(f.name for f in latest.iterdir())
            lines.append(f"latest_report_dir: {latest.name}")
            lines.append(f"latest_report_files: {contents}")
            rep_md = latest / "report.md"
            if rep_md.exists():
                lines.append("latest_report_md_excerpt:")
                lines.append("```")
                lines.append(sanitize_text_for_log(rep_md.read_text(encoding="utf-8", errors="replace"), 2048))
                lines.append("```")
            err_log = latest / "errors.log"
            if err_log.exists() and err_log.stat().st_size > 0:
                lines.append("latest_errors_log_tail:")
                lines.append("```")
                lines.append(sanitize_text_for_log(err_log.read_text(encoding="utf-8", errors="replace")[-2048:], 2048))
                lines.append("```")
    else:
        lines.append("No reports/ directory yet.")

    rw.add_section("7. Existing Database & Latest Report Audit (Read-Only)", lines)


def section_spot_check(
    rw: ReportWriter,
    skip_spot_check: bool = False,
    per_source: int = 3,
    total: int = 10,
    seed: int | None = None,
) -> None:
    """Invoke standalone spot_check.py (read-only) and embed its output in the report."""
    lines: list[str] = []
    title = "8. Real Offer Spot-Check (spot_check.py)"
    if skip_spot_check:
        rw.record("Real Offer Spot-Check", "SKIP", "--skip-spot-check specified")
        rw.add_section(title, ["Skipped via --skip-spot-check."])
        return

    spot_script = PROJECT_ROOT / "spot_check.py"
    if not spot_script.exists():
        rw.record("Real Offer Spot-Check", "FAIL", "spot_check.py not found")
        rw.add_section(title, [f"Missing script: {spot_script}"])
        return

    if not DB_PATH.exists():
        rw.record("Real Offer Spot-Check", "SKIP", "DB not created yet")
        rw.add_section(title, [f"No database file yet at {DB_PATH}."])
        return

    cmd = [
        sys.executable,
        str(spot_script),
        "--db",
        str(DB_PATH),
        "--per-source",
        str(per_source),
        "--total",
        str(total),
    ]
    if seed is not None:
        cmd.extend(["--seed", str(seed)])

    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    lines.append(
        f"command: {spot_script.name} --db {DB_PATH} --per-source {per_source} --total {total}"
        + (f" --seed {seed}" if seed is not None else "")
    )
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        rw.record("Real Offer Spot-Check", "FAIL", "spot_check.py timed out after 30s")
        rw.add_section(title, lines + ["ERROR: subprocess timed out after 30s."])
        return
    except OSError as exc:
        err_msg = sanitize_text_for_log(str(exc), max_bytes=512)
        rw.record("Real Offer Spot-Check", "FAIL", f"{type(exc).__name__}: {err_msg}")
        rw.add_section(title, lines + [f"ERROR: {type(exc).__name__}: {err_msg}"])
        return

    lines.append(f"returncode: {proc.returncode}")
    if proc.returncode == 0:
        out_clean = sanitize_text_for_log((proc.stdout or "").strip(), max_bytes=24576)
        lines.append("```")
        lines.append(out_clean)
        lines.append("```")
        summary_line = next(
            (ln.strip() for ln in out_clean.splitlines() if ln.startswith("Total offers in DB:")),
            "Completed",
        )
        if "WARNING: fx_rates table is empty" in out_clean:
            rw.record("Real Offer Spot-Check", "WARN", f"{summary_line} (fx_rates empty — refresh in Tab 4)")
        else:
            rw.record("Real Offer Spot-Check", "PASS", summary_line)
    else:
        err_clean = sanitize_text_for_log(((proc.stderr or "") + "\n" + (proc.stdout or "")).strip(), max_bytes=2048)
        lines.append(err_clean or "(no output)")
        if "0 offers" in err_clean.lower():
            rw.record("Real Offer Spot-Check", "SKIP", "Database contains 0 offers yet")
        else:
            rw.record("Real Offer Spot-Check", "FAIL", f"exit={proc.returncode}: {err_clean[:200]}")

    rw.add_section(title, lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Flight Scout Option A local verification checks.")
    parser.add_argument("--skip-network", action="store_true", help="Skip live CNB/ECB HTTPS fetches.")
    parser.add_argument("--skip-spot-check", action="store_true", help="Skip calling standalone spot_check.py.")
    parser.add_argument("--spot-per-source", type=int, default=3, help="Max sampled offers per provider for spot_check.py (default: 3).")
    parser.add_argument("--spot-total", type=int, default=10, help="Max total sampled offers for spot_check.py (default: 10).")
    parser.add_argument("--spot-seed", type=int, default=None, help="Optional random seed for spot_check.py.")
    parser.add_argument("--host", default=BIND_HOST, help="Server host (default 127.0.0.1).")
    parser.add_argument("--port", type=int, default=BIND_PORT, help="Server port (default 8000).")
    args = parser.parse_args()

    rw = ReportWriter()
    print(f"=== Flight Scout v{APP_VERSION} — Local Verification ===")
    section_environment(rw)
    section_offline_tests(rw)
    live_rates = section_live_fx(rw, skip_network=args.skip_network)
    section_live_server(rw, host=args.host, port=args.port)
    section_isolated_e2e(rw, live_rates=live_rates)
    section_real_captures(rw)
    section_existing_state(rw)
    section_spot_check(
        rw,
        skip_spot_check=args.skip_spot_check,
        per_source=args.spot_per_source,
        total=args.spot_total,
        seed=args.spot_seed,
    )

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out_file = PROJECT_ROOT / f"verification_output_{stamp}.txt"
    out_file.write_text(rw.render(), encoding="utf-8")
    try:
        os.chmod(out_file, 0o600)
    except OSError:
        pass

    print(f"\nReport written to: {out_file}")
    print("Share the contents of that file to review results.")
    has_fail = any(status == "FAIL" for _, status, _ in rw.summary_rows)
    return 1 if has_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
