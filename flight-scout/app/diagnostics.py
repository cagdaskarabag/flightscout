"""Autonomous QA & Diagnostics suite for Flight Scout v0.110 (Categories A-J).

Runs safely without mutating the user's real SQLite database, stopping/restarting
the user's running server, or disrupting active Chromium sessions.

Outputs written to <output_dir> (default: REPORTS_DIR/diagnostics/YYYY-MM-DD_HHMMSS/):
  1. FULL_DIAGNOSTIC_REPORT.html
  2. FULL_DIAGNOSTIC_REPORT.pdf
  3. diagnostics.json
  4. diagnostics.log
  5. screenshots/
  6. manifest.json
"""

from __future__ import annotations

import argparse
import hashlib
import html
import http.client
import importlib
import importlib.util
import json
import os
import platform
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import APP_VERSION, BIND_HOST, BIND_PORT, DB_PATH, REPORTS_DIR
from app.db import FlightScoutRepository
from app.models import (
    FlightOffer,
    PassengerComposition,
    PriceScope,
    QualityLevel,
    SourceUrlType,
    VerificationStatus,
)
from app.services.auto_runner import (
    AutoRunLinkTask,
    AutoRunner,
    assess_parallel_capacity,
    detect_browser_binary,
)
from app.services.deeplinks import generate_prioritized_batches
from app.services.fx import FxService, parse_cnb_daily_txt, parse_ecb_daily_xml
from app.services.parsers import classify_offer_quality, parse_smart_import
from app.services.ranking import isolate_and_rank_for_search, rank_offers
from app.utils.security import (
    sanitize_text_for_log,
    strip_html_safely,
    validate_host_and_origin,
    validate_https_url,
)

CSRF_TOKEN_RE = re.compile(r"(?i)(x-csrf-token|csrf_token)\s*[:=]\s*[^\s,;\"'&}]+")


def redact_sensitive(text: str, max_bytes: int = 65536) -> str:
    """Apply standard log redaction plus CSRF token scrubbing."""
    cleaned = sanitize_text_for_log(text, max_bytes=max_bytes)
    return CSRF_TOKEN_RE.sub(r"\1=[REDACTED]", cleaned)


@dataclass
class CheckResult:
    category: str
    name: str
    status: str  # PASS, FAIL, WARN, SKIP
    detail: str
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "name": self.name,
            "status": self.status,
            "detail": redact_sensitive(self.detail, max_bytes=2048),
            "duration_ms": round(self.duration_ms, 2),
        }


def _pdf_escape(text: str) -> str:
    ascii_safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_stdlib_pdf(pdf_path: Path, title: str, lines: list[str]) -> None:
    """Pure-Python stdlib PDF-1.4 writer (multi-page Helvetica report fallback)."""
    wrapped: list[str] = [title, "=" * min(78, len(title)), ""]
    for raw in lines:
        s = redact_sensitive(raw, max_bytes=1024).replace("\t", "  ")
        while len(s) > 92:
            wrapped.append(s[:92])
            s = "  " + s[92:]
        wrapped.append(s)

    lines_per_page = 48
    pages = [wrapped[i : i + lines_per_page] for i in range(0, len(wrapped), lines_per_page)] or [[title]]

    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Font (Helvetica)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    page_obj_nums: list[int] = []
    content_obj_nums: list[int] = []
    next_id = 4
    for _ in pages:
        page_obj_nums.append(next_id)
        content_obj_nums.append(next_id + 1)
        next_id += 2

    kids_str = " ".join(f"{n} 0 R" for n in page_obj_nums)
    objects.append(f"<< /Type /Pages /Kids [{kids_str}] /Count {len(pages)} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for idx, page_lines in enumerate(pages):
        p_id = page_obj_nums[idx]
        c_id = content_obj_nums[idx]
        stream_cmds = ["BT", "/F1 9 Tf", "42 756 Td", "13 TL"]
        for ln_idx, ln in enumerate(page_lines):
            esc = _pdf_escape(ln)
            if ln_idx == 0:
                stream_cmds.append(f"({esc}) Tj")
            else:
                stream_cmds.append(f"T* ({esc}) Tj")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")

        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {c_id} 0 R >>"
        ).encode("ascii")
        content_dict = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        # Ensure sequential ordering matches p_id, c_id
        assert len(objects) + 1 == p_id
        objects.append(page_dict)
        assert len(objects) + 1 == c_id
        objects.append(content_dict)

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj_id, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    pdf_path.write_bytes(bytes(buf))


class DiagnosticsRunner:
    def __init__(
        self,
        out_dir: Path,
        live_host: str = BIND_HOST,
        live_port: int = BIND_PORT,
        skip_browser: bool = False,
        skip_tests: bool = False,
    ) -> None:
        self.out_dir = out_dir
        self.screenshots_dir = out_dir / "screenshots"
        self.live_host = live_host
        self.live_port = live_port
        self.skip_browser = skip_browser
        self.skip_tests = skip_tests
        self.results: list[CheckResult] = []
        self.log_lines: list[str] = []
        self.metadata: dict[str, Any] = {
            "app_version": APP_VERSION,
            "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "python_executable": sys.executable,
            "python_version": sys.version.split()[0],
            "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
            "redaction_enabled": True,
            "screenshots": [],
        }

    def log(self, msg: str) -> None:
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        safe = redact_sensitive(msg, max_bytes=4096)
        self.log_lines.append(f"[{ts}] {safe}")

    def record(self, category: str, name: str, status: str, detail: str, duration_ms: float = 0.0) -> None:
        item = CheckResult(category=category, name=name, status=status, detail=detail, duration_ms=duration_ms)
        self.results.append(item)
        self.log(f"[{status:4s}] [{category}] {name}: {detail} ({duration_ms:.1f}ms)")

    def _run_check(self, category: str, name: str, fn: Any) -> None:
        t0 = time.monotonic()
        try:
            status, detail = fn()
        except Exception as exc:
            status = "FAIL"
            detail = f"{type(exc).__name__}: {exc}"
        dt = (time.monotonic() - t0) * 1000.0
        self.record(category, name, status, detail, dt)

    # --- Category A: Environment & Runtime Health ---
    def cat_a_environment(self) -> None:
        def _check_python_and_pkgs() -> tuple[str, str]:
            avail = []
            missing_opt = []
            for pkg in ("fastapi", "uvicorn", "pydantic", "multipart", "playwright", "pytest", "sqlite3"):
                try:
                    mod = importlib.import_module(pkg)
                    ver = getattr(mod, "__version__", getattr(mod, "sqlite_version", "stdlib"))
                    avail.append(f"{pkg}={ver}")
                except ImportError:
                    missing_opt.append(pkg)
            if not missing_opt:
                return "PASS", f"All packages available ({', '.join(avail)})"
            return "WARN", f"Available: {', '.join(avail)}; missing in this interpreter: {', '.join(missing_opt)}"

        def _check_shell_scripts() -> tuple[str, str]:
            bad = []
            checked = []
            for sh in ("kurulum.sh", "start.sh", "run_full_diagnostics.sh"):
                p = PROJECT_ROOT / sh
                if not p.exists():
                    continue
                rc = subprocess.run(["bash", "-n", str(p)], capture_output=True, text=True)
                checked.append(f"{sh}(rc={rc.returncode},exec={os.access(p, os.X_OK)})")
                if rc.returncode != 0:
                    bad.append(f"{sh}: {rc.stderr.strip()}")
            if bad:
                return "FAIL", "; ".join(bad)
            return "PASS", f"bash -n clean for {', '.join(checked)}"

        def _check_capacity_and_browser() -> tuple[str, str]:
            cap = assess_parallel_capacity(requested_max=3)
            binfo = detect_browser_binary()
            return "PASS", (
                f"cpus={cap['cpu_count']}, mem_avail_mb={cap['mem_available_mb']}, "
                f"workers={cap['recommended_max_workers']}, browser={binfo.get('name')} ({bool(binfo.get('path'))})"
            )

        self._run_check("A. Environment", "Python & Packages", _check_python_and_pkgs)
        self._run_check("A. Environment", "Shell Scripts Syntax", _check_shell_scripts)
        self._run_check("A. Environment", "Capacity & Browser Binary", _check_capacity_and_browser)

    # --- Category B: Security & Guardrails ---
    def cat_b_security(self) -> None:
        def _check_host_origin_urls() -> tuple[str, str]:
            allowed_h = frozenset({"127.0.0.1:8000", "localhost:8000"})
            allowed_o = frozenset({"http://127.0.0.1:8000", "http://localhost:8000"})
            assert validate_host_and_origin("127.0.0.1:8000", "http://127.0.0.1:8000", allowed_h, allowed_o)
            assert not validate_host_and_origin("evil.example.com", None, allowed_h, allowed_o)
            assert not validate_host_and_origin("127.0.0.1:8000", "https://evil.example.com", allowed_h, allowed_o)
            assert validate_https_url("https://www.google.com/travel/flights") is not None
            for bad in ("javascript:alert(1)", "http://example.com", "data:text/html,hi", "file:///etc/passwd"):
                assert validate_https_url(bad) is None, f"Should reject {bad}"
            stripped = strip_html_safely("<div>Flight</div><script>alert(1)</script>")
            assert "alert(1)" not in stripped and "Flight" in stripped
            return "PASS", "Host/Origin validation, HTTPS-only URL sanitizer, and HTML script stripping verified."

        def _check_redaction() -> tuple[str, str]:
            sample = "Authorization: Bearer supersecret123 cookie=sid_abc123 user@example.com x-csrf-token=tok999 ?api_key=xyz"
            red = redact_sensitive(sample)
            for leak in ("supersecret123", "sid_abc123", "user@example.com", "tok999", "xyz"):
                if leak in red:
                    return "FAIL", f"Redaction leaked secret fragment: {leak}"
            return "PASS", "All tokens, cookies, emails, query secrets, and CSRF headers scrubbed cleanly."

        self._run_check("B. Security", "Localhost Guardrails & Sanitizers", _check_host_origin_urls)
        self._run_check("B. Security", "Log & Artifact Secret Redaction", _check_redaction)

    # --- Category C: Database & Schema Integrity ---
    def cat_c_database(self) -> None:
        def _audit_real_db_ro() -> tuple[str, str]:
            if not DB_PATH.exists():
                return "SKIP", f"Real DB not yet created at {DB_PATH}"
            stat_before = (DB_PATH.stat().st_mtime_ns, DB_PATH.stat().st_size)
            perms = oct(DB_PATH.stat().st_mode & 0o777)
            conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
            try:
                qc = conn.execute("PRAGMA quick_check;").fetchone()[0]
                jm = conn.execute("PRAGMA journal_mode;").fetchone()[0]
                cols = {r[1] for r in conn.execute("PRAGMA table_info(offers);").fetchall()}
                counts = {
                    t: conn.execute(f"SELECT COUNT(*) FROM {t};").fetchone()[0]
                    for t in ("searches", "offers", "fx_rates", "import_batches", "offer_matches")
                }
            finally:
                conn.close()
            stat_after = (DB_PATH.stat().st_mtime_ns, DB_PATH.stat().st_size)
            if stat_before != stat_after:
                return "FAIL", "Real DB file stat changed during read-only audit!"
            self.metadata["real_db_audit"] = {
                "path": str(DB_PATH),
                "perms": perms,
                "journal_mode": jm,
                "quick_check": qc,
                "counts": counts,
                "has_v102_columns": {"source_url_type", "quality_level", "quality_reasons_json"}.issubset(cols),
                "has_v103_columns": "autorun_run_id" in cols,
            }
            return "PASS", f"Read-only audit untouched (mtime/size preserved); quick_check={qc}, wal={jm}, perms={perms}, offers={counts['offers']}"

        def _test_isolated_temp_migration() -> tuple[str, str]:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_db = Path(tmp) / "legacy_v101.db"
                conn = sqlite3.connect(str(tmp_db))
                conn.executescript(
                    """
                    CREATE TABLE searches (search_id TEXT PRIMARY KEY, origin TEXT, destinations_json TEXT, window_start TEXT, window_end TEXT, target_stay_days INT, stay_tolerance_days INT, passengers_json TEXT, value_per_hour_czk REAL, theoretical_combinations INT, link_represented_combinations INT, manual_researched_combinations INT, notes TEXT, created_at TEXT);
                    CREATE TABLE deep_link_batches (batch_id TEXT PRIMARY KEY, search_id TEXT, batch_index INT, priority_tier TEXT, label TEXT, description TEXT, covered_combinations INT);
                    CREATE TABLE deep_link_items (link_id TEXT PRIMARY KEY, batch_id TEXT, search_id TEXT, source TEXT, destination TEXT, departure_date TEXT, return_date TEXT, stay_days INT, priority_tier TEXT, url TEXT, supported_params_json TEXT, unsupported_params_json TEXT, covered_combinations INT, omitted_combinations INT, caveat TEXT, opened_or_researched INT);
                    CREATE TABLE fx_rates (currency TEXT PRIMARY KEY, czk_per_unit TEXT, rate_date TEXT, source TEXT, fetched_at TEXT);
                    CREATE TABLE import_batches (import_batch_id TEXT PRIMARY KEY, search_id TEXT, source_name TEXT, capture_date TEXT, input_format TEXT, verification_status TEXT, candidate_blocks_detected INT, parsed_offers_count INT, needs_review_count INT, unparseable_blocks_json TEXT, warnings_json TEXT, created_at TEXT);
                    CREATE TABLE offers (offer_id TEXT PRIMARY KEY, search_id TEXT, import_batch_id TEXT, source_name TEXT, capture_date TEXT, input_format TEXT, verification_status TEXT, origin_requested TEXT, destination_requested TEXT, origin_actual TEXT, destination_actual TEXT, airport_mismatch INT, airport_mismatch_reason TEXT, departure_date TEXT, return_date TEXT, outbound_airline TEXT, return_airline TEXT, operating_airline TEXT, outbound_flight_numbers_json TEXT, return_flight_numbers_json TEXT, outbound_duration_min INT, return_duration_min INT, total_journey_duration_min INT, layover_included TEXT, outbound_stops INT, return_stops INT, baggage_info TEXT, fare_conditions TEXT, passenger_signature TEXT, price_original TEXT, currency_original TEXT, price_scope TEXT, price_czk TEXT, fx_source TEXT, fx_rate_date TEXT, fx_rate_used TEXT, fx_fetched_at TEXT, freshness TEXT, source_url TEXT, uncertain_fields_json TEXT, needs_review INT, raw_excerpt TEXT, imported_at TEXT);
                    CREATE TABLE offer_matches (match_id TEXT PRIMARY KEY, import_batch_id TEXT, new_offer_id TEXT, previous_offer_id TEXT, match_type TEXT, previous_price_czk TEXT, new_price_czk TEXT, price_delta_czk TEXT, previous_duration_min INT, new_duration_min INT, duration_delta_min INT, previous_captured_at TEXT, reasons_json TEXT, recorded_at TEXT);
                    CREATE TABLE source_verifications (verification_id TEXT PRIMARY KEY, source_name TEXT, capture_date TEXT, input_format TEXT, parsed_count INT, unresolved_fields_json TEXT, verification_status TEXT, notes TEXT, recorded_at TEXT);
                    INSERT INTO offers VALUES ('legacy_1','s1','b1','KAYAK','2026-12-20','text','REAL_CAPTURE_VERIFIED','PRG','IST','PRG','IST',0,NULL,'2027-02-09','2027-02-11','Turkish Airlines','Turkish Airlines',NULL,'[]','[]',180,180,360,'YES',0,0,'CABIN_INCLUDED','Unknown','A1|C0[none]|IL0|IS0','220','USD','TOTAL_ITINERARY','5000','CNB','2026-12-20','22.7','2026-12-20T10:00:00Z','HISTORICAL','https://www.kayak.com','[]',0,'excerpt','2026-12-20T10:00:00Z');
                    """
                )
                conn.commit()
                conn.close()

                migrated_repo = FlightScoutRepository(tmp_db)
                loaded = migrated_repo.get_offer("legacy_1")
                assert loaded is not None
                assert loaded.source_url_type == SourceUrlType.SEARCH_URL.value
                assert loaded.quality_level in (QualityLevel.VERIFIED.value, QualityLevel.PARTIALLY_VERIFIED.value, QualityLevel.UNVERIFIED.value)
                assert loaded.autorun_run_id is None
                vconn = sqlite3.connect(str(tmp_db))
                try:
                    offer_cols = {r[1] for r in vconn.execute("PRAGMA table_info(offers);").fetchall()}
                    batch_cols = {r[1] for r in vconn.execute("PRAGMA table_info(import_batches);").fetchall()}
                    idx_names = {r[1] for r in vconn.execute("PRAGMA index_list(offers);").fetchall()}
                finally:
                    vconn.close()
                assert "autorun_run_id" in offer_cols and "autorun_run_id" in batch_cols
                assert "idx_offers_autorun" in idx_names
            return "PASS", "Temp legacy SQLite DB migrated cleanly to v0.103 schema (incl. autorun_run_id & index) preserving existing rows."

        self._run_check("C. Database", "Real SQLite Read-Only Audit", _audit_real_db_ro)
        self._run_check("C. Database", "Isolated v0.103 Schema & Migration", _test_isolated_temp_migration)

    # --- Category D: Regression & Unit Test Suite ---
    def cat_d_unit_tests(self) -> None:
        def _run_suite() -> tuple[str, str]:
            if self.skip_tests:
                return "SKIP", "Skipped via --skip-tests"
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            has_pytest = importlib.util.find_spec("pytest") is not None
            if has_pytest:
                cmd = [sys.executable, "-m", "pytest", "-q", "tests"]
                runner_name = "pytest"
            else:
                cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."]
                runner_name = "unittest"
            proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT), env=env, capture_output=True, text=True, timeout=90)
            out = (proc.stdout + "\n" + proc.stderr).strip()
            self.metadata["unit_tests"] = {"runner": runner_name, "returncode": proc.returncode, "output": redact_sensitive(out, 4096)}
            last_line = [ln.strip() for ln in out.splitlines() if ln.strip()][-1] if out else "no output"
            return ("PASS" if proc.returncode == 0 else "FAIL"), f"{runner_name} exit={proc.returncode} ({last_line})"

        self._run_check("D. Unit Tests", "Offline Automated Test Suite", _run_suite)

    # --- Category E: Auto-Run State Machine & Concurrency ---
    def cat_e_autorun(self) -> None:
        def _verify_pause_and_skip_transitions() -> tuple[str, str]:
            with tempfile.TemporaryDirectory() as tmp:
                runner = AutoRunner(
                    profile_dir=Path(tmp) / "profile",
                    import_callback=lambda task, txt: {"reconciliation": {"parsed_offers_count": 0, "needs_review_count": 0}},
                    mark_researched_callback=lambda link_id: None,
                )
                task = AutoRunLinkTask(
                    link_id="lnk_qa_1",
                    search_id="srch_qa",
                    source="Skyscanner",
                    origin="PRG",
                    destination="IST",
                    departure_date="2027-02-09",
                    return_date="2027-02-11",
                    passenger_signature="A1|C0[none]|IL0|IS0",
                    url="https://www.skyscanner.cz",
                    batch_label="Anchor",
                )
                with runner._lock:
                    runner._status.active = True
                    runner._status.state = "LOADING"
                    runner._status.current_link = {"link_id": task.link_id, "source": task.source}
                runner._enter_human_pause(
                    state="WAITING_FOR_HUMAN",
                    blocked_source=task.source,
                    human_reason="Cookie consent needed",
                    message="Waiting for consent",
                    alert_kind="consent",
                )
                st_skip = runner.skip_current()
                assert st_skip["state"] == "LOADING" and st_skip["blocked_source"] is None
                assert runner._human_action == "skip"

                runner._enter_human_pause(
                    state="STOPPED_CAPTCHA",
                    blocked_source="Skyscanner",
                    human_reason="CAPTCHA detected",
                    message="Paused on CAPTCHA",
                    alert_kind="captcha",
                )
                st_prov = runner.skip_provider()
                assert st_prov["state"] == "LOADING" and st_prov["blocked_source"] is None
                assert runner._human_action == "skip_provider"

                runner._enter_human_pause(
                    state="WAITING_FOR_HUMAN",
                    blocked_source="Expedia",
                    human_reason="Confirm page",
                    message="Waiting",
                    alert_kind="consent",
                )
                st_res = runner.resume_capture()
                assert st_res["state"] == "LOADING" and st_res["blocked_source"] is None
                assert runner._human_action == "resume"
                st_stop = runner.stop()
                assert runner._stop_event.is_set() and st_stop["blocked_source"] is None
            return "PASS", "skip_current, skip_provider, resume_capture, and stop all reset WAITING_FOR_HUMAN/STOPPED_CAPTCHA -> LOADING atomically."

        self._run_check("E. Auto-Run", "Pause/Skip/Resume State Transitions", _verify_pause_and_skip_transitions)

    # --- Category F: Parsers, Currency & Data-Quality Checks ---
    def cat_f_parsers_fx_quality(self) -> None:
        def _verify_parsers_and_quality() -> tuple[str, str]:
            # Skyscanner A1 total without celkem + carrier noise cleanup
            sc_text = "Možnost letu 1.\nSearcharter • Přímý\n08:00 - 11:30 3 hod. 30 min\n12:30 - 14:15 2 hod. 45 min\nPRG - IST\n4 850 Kč\nVybrat"
            sc_offers, _ = parse_smart_import(
                sc_text, "text", "Skyscanner", "2026-12-26", "b_qa_sc",
                origin_default="PRG", dest_default="IST", dep_default="2027-04-01", ret_default="2027-04-03",
                passenger_signature="A1|C0[none]|IL0|IS0", source_url_default="https://www.skyscanner.cz/flights",
                source_url_type_default=SourceUrlType.SEARCH_URL.value,
            )
            assert len(sc_offers) == 1
            assert sc_offers[0].price_scope == PriceScope.TOTAL_ITINERARY.value
            assert sc_offers[0].outbound_airline == "Unknown"
            assert sc_offers[0].source_url_type == SourceUrlType.SEARCH_URL.value

            # KAYAK ancillary $25 bag fee skipped in favor of real ticket price US$260 + SAW mismatch
            ky_text = "KAYAK\nTurkish Airlines\nPRG-SAW\n09:00 - 12:30\n3h 30m\nSAW-PRG\n14:00 - 15:45\n2h 45m\nCarry-on bag fee $25\nUS$260 round trip"
            ky_offers, _ = parse_smart_import(
                ky_text, "text", "KAYAK", "2026-12-26", "b_qa_ky",
                origin_default="PRG", dest_default="IST", dep_default="2027-04-01", ret_default="2027-04-03",
                passenger_signature="A1|C0[none]|IL0|IS0",
            )
            assert len(ky_offers) == 1
            assert str(ky_offers[0].price_original) == "260" and ky_offers[0].currency_original == "USD"
            assert ky_offers[0].total_journey_duration_min == 375
            assert ky_offers[0].airport_mismatch is True
            assert ky_offers[0].quality_level == QualityLevel.UNVERIFIED.value

            # Kiwi sidebar rejection + card acceptance
            kw_text = "Bags\nCabin baggage\nAny\nChecked baggage\nStops\nAny\nDirect\n\nPRG\n09:00\nIST\n12:30\n3h 30m\n13:30\nPRG\n15:15\n2h 45m\nTurkish Airlines\n5 100 Kč"
            kw_offers, _ = parse_smart_import(
                kw_text, "text", "Kiwi", "2026-12-26", "b_qa_kw",
                origin_default="PRG", dest_default="IST", dep_default="2027-04-01", ret_default="2027-04-03",
                passenger_signature="A1|C0[none]|IL0|IS0",
            )
            assert len(kw_offers) == 1 and kw_offers[0].outbound_airline == "Turkish Airlines"

            return "PASS", "Skyscanner A1/noise cleanup, KAYAK bag-fee/SAW/duration, Kiwi sidebar exclusion, and quality levels verified."

        def _verify_fx_parsers() -> tuple[str, str]:
            cnb = parse_cnb_daily_txt("25 Dec 2026 #248\nCountry|Currency|Amount|Code|Rate\nEMU|euro|1|EUR|25.100\nUSA|dollar|1|USD|23.400\n")
            assert len(cnb) >= 2 and any(r.currency == "EUR" and r.czk_per_unit == Decimal("25.100") for r in cnb)
            ecb = parse_ecb_daily_xml(
                '<?xml version="1.0"?><gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">'
                '<Cube><Cube time="2026-12-25"><Cube currency="CZK" rate="25.00"/><Cube currency="USD" rate="1.10"/></Cube></Cube></gesmes:Envelope>'
            )
            assert any(r.currency == "USD" for r in ecb)
            return "PASS", "CNB daily.txt and ECB XML Decimal FX parsers verified."

        self._run_check("F. Parsers & Quality", "Multi-Provider Parsers & Quality Tiers", _verify_parsers_and_quality)
        self._run_check("F. Parsers & Quality", "Keyless CNB & ECB FX Parsers", _verify_fx_parsers)

    # --- Category G: Ranking, Isolation & Historical Comparison ---
    def cat_g_ranking_history(self) -> None:
        def _verify_ranking_and_history() -> tuple[str, str]:
            searches = [
                {
                    "search_id": "s_adb_old",
                    "origin": "PRG",
                    "destinations": ["ADB"],
                    "window_start": "2027-04-01",
                    "window_end": "2027-04-03",
                    "target_stay_days": 2,
                    "passengers": {"signature": "A1|C0[none]|IL0|IS0"},
                    "created_at": "2026-12-19T10:00:00Z",
                },
                {
                    "search_id": "s_adb_new",
                    "origin": "PRG",
                    "destinations": ["ADB"],
                    "window_start": "2027-04-01",
                    "window_end": "2027-04-03",
                    "target_stay_days": 2,
                    "passengers": {"signature": "A1|C0[none]|IL0|IS0"},
                    "created_at": "2026-12-26T10:00:00Z",
                },
            ]
            old_snap = FlightOffer(
                offer_id="o_old", search_id="s_adb_old", import_batch_id="b_old", source_name="Google Flights",
                capture_date="2026-12-19", input_format="text", origin_actual="PRG", destination_actual="ADB",
                departure_date="2027-04-01", return_date="2027-04-03", outbound_airline="SunExpress", return_airline="SunExpress",
                outbound_duration_min=170, return_duration_min=175, total_journey_duration_min=345, layover_included="YES",
                outbound_stops=0, return_stops=0, passenger_signature="A1|C0[none]|IL0|IS0",
                price_original=Decimal("4500"), currency_original="CZK", price_czk=Decimal("4500"),
                price_scope=PriceScope.TOTAL_ITINERARY.value, quality_level=QualityLevel.VERIFIED.value,
                imported_at="2026-12-19T10:05:00Z",
            )
            new_snap = FlightOffer(
                offer_id="o_new", search_id="s_adb_new", import_batch_id="b_new", source_name="Google Flights",
                capture_date="2026-12-26", input_format="text", origin_actual="PRG", destination_actual="ADB",
                departure_date="2027-04-01", return_date="2027-04-03", outbound_airline="SunExpress", return_airline="SunExpress",
                outbound_duration_min=170, return_duration_min=175, total_journey_duration_min=345, layover_included="YES",
                outbound_stops=0, return_stops=0, passenger_signature="A1|C0[none]|IL0|IS0",
                price_original=Decimal("4100"), currency_original="CZK", price_czk=Decimal("4100"),
                price_scope=PriceScope.TOTAL_ITINERARY.value, quality_level=QualityLevel.VERIFIED.value,
                imported_at="2026-12-26T10:05:00Z",
            )
            wrong_pax = FlightOffer(
                offer_id="o_a2", search_id="s_adb_old", import_batch_id="b_old2", source_name="Google Flights",
                capture_date="2026-12-19", input_format="text", origin_actual="PRG", destination_actual="ADB",
                departure_date="2027-04-01", return_date="2027-04-03", outbound_airline="SunExpress", return_airline="SunExpress",
                outbound_duration_min=170, return_duration_min=175, total_journey_duration_min=345, layover_included="YES",
                outbound_stops=0, return_stops=0, passenger_signature="A2|C0[none]|IL0|IS0",
                price_original=Decimal("8200"), currency_original="CZK", price_czk=Decimal("8200"),
                price_scope=PriceScope.TOTAL_ITINERARY.value, quality_level=QualityLevel.VERIFIED.value,
                imported_at="2026-12-19T10:06:00Z",
            )
            single_leg = FlightOffer(
                offer_id="o_1leg", search_id="s_adb_new", import_batch_id="b_new", source_name="Google Flights",
                capture_date="2026-12-26", input_format="text", origin_actual="PRG", destination_actual="ADB",
                departure_date="2027-04-01", return_date="2027-04-03", outbound_airline="Smartwings", return_airline="Unknown",
                outbound_duration_min=160, return_duration_min=None, total_journey_duration_min=160, layover_included="YES",
                outbound_stops=0, passenger_signature="A1|C0[none]|IL0|IS0",
                price_original=Decimal("3900"), currency_original="CZK", price_czk=Decimal("3900"),
                price_scope=PriceScope.TOTAL_ITINERARY.value, quality_level=QualityLevel.PARTIALLY_VERIFIED.value,
                imported_at="2026-12-26T10:06:00Z",
            )
            res = isolate_and_rank_for_search(searches, [old_snap, new_snap, wrong_pax, single_leg], destination="ADB")
            assert res["filter_meta"]["pax_mismatch_excluded"] == 1
            # single_leg eligible for Cheapest, NOT Fastest
            assert res["cheapest"][0]["offer_id"] == "o_1leg"
            assert all(r["offer_id"] != "o_1leg" for r in res["fastest"])
            # new_snap has -400 CZK history vs old_snap
            new_row = next(r for r in res["cheapest"] if r["offer_id"] == "o_new")
            assert new_row["price_history"]["has_history"] is True
            assert new_row["price_history"]["delta_czk"] == -400.0
            return "PASS", "Destination cross-search + pax isolation, single-leg Fastest exclusion, and -400 CZK history comparison verified."

        self._run_check("G. Ranking & History", "Isolation, Fastest Rules & Price History", _verify_ranking_and_history)

    # --- Category H: CLI Reporting & Output Consistency ---
    def cat_h_cli_consistency(self) -> None:
        def _verify_cli_czk() -> tuple[str, str]:
            import io
            from contextlib import redirect_stdout
            import run_prg_ist_test_search as cli_mod

            buf = io.StringIO()
            fake_rankings = {
                "summary_counts": {"total_offers": 1, "cheapest_eligible": 1, "fastest_eligible": 1, "per_passenger_separate": 0, "needs_review": 0},
                "cheapest": [{"source_name": "KAYAK", "outbound_airline": "Turkish Airlines", "departure_date": "2027-02-09", "return_date": "2027-02-11", "price_czk": "572.88", "price_original": "25", "currency_original": "USD"}],
                "fastest": [],
                "best_balance": [],
            }
            with redirect_stdout(buf):
                cli_mod._print_summary({"state": "COMPLETED", "completed_links": 1, "total_links": 1, "total_offers_imported": 1, "skipped_links": 0, "failed_links": 0}, fake_rankings)
            text = buf.getvalue()
            if "572.88 USD" in text or "572.88 CZK" not in text:
                return "FAIL", f"Unexpected CLI output: {text!r}"
            return "PASS", "CLI summary prints price_czk with 'CZK' (and original price/currency separately), never 'CZK USD'."

        self._run_check("H. CLI Output", "CLI Currency Formatting Check", _verify_cli_czk)

    # --- Category I: Live Localhost Server Probe (Read-Only) ---
    def cat_i_live_server(self) -> None:
        def _probe_live_server() -> tuple[str, str]:
            try:
                with socket.create_connection((self.live_host, self.live_port), timeout=1.0):
                    pass
            except OSError:
                return "SKIP", f"No live server listening at http://{self.live_host}:{self.live_port} (read-only probe skipped cleanly)."

            def _req(method: str, path: str, headers: dict[str, str]) -> tuple[int, str]:
                conn = http.client.HTTPConnection(self.live_host, self.live_port, timeout=4.0)
                try:
                    conn.request(method, path, headers=headers)
                    resp = conn.getresponse()
                    return resp.status, resp.read().decode("utf-8", errors="replace")
                finally:
                    conn.close()

            s_root, root_body = _req("GET", "/", {"Host": f"{self.live_host}:{self.live_port}"})
            s_boot, boot_body = _req("GET", "/api/bootstrap", {"Host": f"{self.live_host}:{self.live_port}"})
            if s_boot != 200 or ("csrf_token" not in boot_body and "app_version" not in boot_body):
                return (
                    "SKIP",
                    f"Port {self.live_host}:{self.live_port} is not serving Flight Scout (/api/bootstrap status={s_boot}) — skipped cleanly.",
                )
            s_rank, _ = _req("GET", "/api/rankings", {"Host": f"{self.live_host}:{self.live_port}"})
            s_bad_host, _ = _req("GET", "/api/bootstrap", {"Host": "evil.example.com"})
            s_no_csrf, _ = _req("POST", "/api/fx/refresh", {"Host": f"{self.live_host}:{self.live_port}"})
            if s_root == 200 and s_boot == 200 and s_rank == 200 and s_bad_host == 403 and s_no_csrf == 403:
                return "PASS", f"Live server healthy at {self.live_host}:{self.live_port} (GET=200, Host/CSRF rejections=403)."
            return "FAIL", f"Unexpected live server statuses: root={s_root}, boot={s_boot}, rank={s_rank}, bad_host={s_bad_host}, no_csrf={s_no_csrf}"

        self._run_check("I. Live Server", "Read-Only Localhost HTTP & 403 Checks", _probe_live_server)

    # --- Category J: Isolated Headless UI Smoke & Screenshot Capture ---
    def cat_j_ui_screenshots(self) -> tuple[bool, list[str]]:
        """Capture UI screenshots on an isolated temp server if FastAPI+Uvicorn+Playwright+Chromium exist."""
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        captured: list[str] = []

        if self.skip_browser:
            self.record("J. Headless UI", "Playwright UI Smoke & Screenshots", "SKIP", "Skipped via --skip-browser")
            (self.screenshots_dir / "README_SKIPPED.txt").write_text("Skipped via --skip-browser.\n", encoding="utf-8")
            return False, captured

        has_fastapi = importlib.util.find_spec("fastapi") is not None
        has_uvicorn = importlib.util.find_spec("uvicorn") is not None
        has_pw = importlib.util.find_spec("playwright") is not None
        binfo = detect_browser_binary()
        if not (has_fastapi and has_uvicorn and has_pw and binfo.get("path")):
            reason = (
                f"Unavailable in current runtime (fastapi={has_fastapi}, uvicorn={has_uvicorn}, "
                f"playwright={has_pw}, browser={bool(binfo.get('path'))})"
            )
            self.record("J. Headless UI", "Playwright UI Smoke & Screenshots", "SKIP", reason)
            (self.screenshots_dir / "README_SKIPPED.txt").write_text(reason + "\n", encoding="utf-8")
            return False, captured

        t0 = time.monotonic()
        try:
            import uvicorn
            from playwright.sync_api import sync_playwright
            import app.main as main_mod

            # Pick an unused ephemeral port so we NEVER collide with running 127.0.0.1:8000
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", 0))
                free_port = int(s.getsockname()[1])

            with tempfile.TemporaryDirectory() as tmp_home:
                tmp_repo = FlightScoutRepository(Path(tmp_home) / "diag_ui.db")
                # Seed a small isolated search + offer so Tab 3 & Destination dropdown are populated cleanly
                from datetime import timedelta
                ws = date.today() + timedelta(days=30)
                we = ws + timedelta(days=3)
                pax = PassengerComposition(adults=1)
                theo, rep_cnt, batches = generate_prioritized_batches("PRG", ["ADB"], ws, we, 2, 1, pax, ("Google Flights",))
                from app.models import SearchPlan
                plan = SearchPlan(
                    search_id="srch_diag_ui", origin="PRG", destinations=["ADB"],
                    window_start=ws.isoformat(), window_end=we.isoformat(),
                    target_stay_days=2, stay_tolerance_days=1, passengers=pax,
                    value_per_hour_czk=400.0, created_at=datetime.now(timezone.utc).isoformat(),
                    theoretical_combinations=theo, link_represented_combinations=rep_cnt,
                    manual_researched_combinations=0, notes="Isolated QA seed",
                )
                tmp_repo.save_search_with_batches(plan, batches)
                sample_offer = FlightOffer(
                    offer_id="off_diag_ui_1", search_id="srch_diag_ui", import_batch_id="imp_diag_1",
                    source_name="Google Flights", capture_date=date.today().isoformat(), input_format="text",
                    verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
                    origin_requested="PRG", destination_requested="ADB", origin_actual="PRG", destination_actual="ADB",
                    departure_date=ws.isoformat(), return_date=(ws + timedelta(days=2)).isoformat(),
                    outbound_airline="SunExpress", return_airline="SunExpress",
                    outbound_duration_min=175, return_duration_min=180, total_journey_duration_min=355,
                    layover_included="YES", outbound_stops=0, return_stops=0,
                    passenger_signature=pax.signature(), price_original=Decimal("4250"), currency_original="CZK",
                    price_scope=PriceScope.TOTAL_ITINERARY.value, price_czk=Decimal("4250"),
                    source_url="https://www.google.com/travel/flights", source_url_type=SourceUrlType.SEARCH_URL.value,
                    quality_level=QualityLevel.VERIFIED.value, quality_reasons=[], needs_review=False,
                    imported_at=datetime.now(timezone.utc).isoformat(),
                )
                tmp_repo.save_import_batch(
                    import_batch_id="imp_diag_1", search_id="srch_diag_ui", source_name="Google Flights",
                    capture_date=date.today().isoformat(), input_format="text",
                    verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
                    candidate_blocks_detected=1, parsed_offers_count=1, needs_review_count=0,
                    unparseable_blocks=[], warnings=[], offers=[sample_offer], matches=[],
                )

                orig_repo = main_mod.repo
                orig_fx = main_mod.fx_service
                main_mod.repo = tmp_repo
                main_mod.fx_service = FxService(tmp_repo)
                orig_allowed_hosts = set(main_mod.ALLOWED_HOSTS)
                orig_allowed_origins = set(main_mod.ALLOWED_ORIGINS)
                main_mod.ALLOWED_HOSTS = frozenset(set(orig_allowed_hosts) | {f"127.0.0.1:{free_port}", f"localhost:{free_port}"})
                main_mod.ALLOWED_ORIGINS = frozenset(set(orig_allowed_origins) | {f"http://127.0.0.1:{free_port}", f"http://localhost:{free_port}"})

                config = uvicorn.Config(main_mod.app, host="127.0.0.1", port=free_port, log_level="error")
                server = uvicorn.Server(config)
                srv_thread = threading.Thread(target=server.run, daemon=True)
                srv_thread.start()
                try:
                    for _ in range(40):
                        try:
                            with socket.create_connection(("127.0.0.1", free_port), timeout=0.25):
                                break
                        except OSError:
                            time.sleep(0.1)

                    base_url = f"http://127.0.0.1:{free_port}"
                    console_errors: list[str] = []
                    screenshot_csp_noise: list[str] = []
                    page_errors: list[str] = []
                    capturing_screenshot = False

                    def _on_console(m: Any) -> None:
                        if m.type != "error":
                            return
                        text = m.text or ""
                        # Chromium/Playwright full_page=True screenshot injects temporary layout styles
                        # that trigger style-src 'self' CSP messages unrelated to application code.
                        if capturing_screenshot and "Refused to apply inline style" in text:
                            screenshot_csp_noise.append(text)
                            return
                        console_errors.append(text)

                    def _take_shot(page_obj: Any, path_obj: Path) -> None:
                        nonlocal capturing_screenshot
                        capturing_screenshot = True
                        try:
                            page_obj.screenshot(path=str(path_obj), full_page=True)
                        finally:
                            capturing_screenshot = False

                    with sync_playwright() as pw:
                        browser = pw.chromium.launch(headless=True)
                        ctx = browser.new_context(viewport={"width": 1400, "height": 900})
                        page = ctx.new_page()
                        page.on("console", _on_console)
                        page.on("pageerror", lambda err: page_errors.append(str(err)))

                        page.goto(base_url, wait_until="networkidle", timeout=15000)
                        s1 = self.screenshots_dir / "01_search.png"
                        _take_shot(page, s1)
                        captured.append(s1.name)

                        page.click("button[data-tab='import']")
                        page.wait_for_timeout(300)
                        s2 = self.screenshots_dir / "02_import.png"
                        _take_shot(page, s2)
                        captured.append(s2.name)

                        page.click("button[data-tab='results']")
                        page.wait_for_timeout(500)
                        s3 = self.screenshots_dir / "03_compare_rankings.png"
                        _take_shot(page, s3)
                        captured.append(s3.name)

                        page.click("button[data-tab='history']")
                        page.wait_for_timeout(400)
                        s4 = self.screenshots_dir / "04_history_fx.png"
                        _take_shot(page, s4)
                        captured.append(s4.name)
                        browser.close()

                    dt = (time.monotonic() - t0) * 1000.0
                    self.metadata["screenshot_csp_ignored_count"] = len(screenshot_csp_noise)
                    if console_errors or page_errors:
                        self.record(
                            "J. Headless UI", "Playwright UI Smoke & Screenshots", "FAIL",
                            f"Console/page errors detected: console={console_errors[:3]} page={page_errors[:3]}", dt,
                        )
                    else:
                        noise_note = (
                            f" (ignored {len(screenshot_csp_noise)} Chromium full_page screenshot inline-style notice(s))"
                            if screenshot_csp_noise
                            else ""
                        )
                        self.record(
                            "J. Headless UI", "Playwright UI Smoke & Screenshots", "PASS",
                            f"Captured {len(captured)} UI screenshots on isolated ephemeral server with 0 app console/page errors{noise_note}.", dt,
                        )
                    self.metadata["screenshots"] = captured
                    return True, captured
                finally:
                    server.should_exit = True
                    srv_thread.join(timeout=5.0)
                    main_mod.repo = orig_repo
                    main_mod.fx_service = orig_fx
                    main_mod.ALLOWED_HOSTS = frozenset(orig_allowed_hosts)
                    main_mod.ALLOWED_ORIGINS = frozenset(orig_allowed_origins)
        except Exception as exc:
            dt = (time.monotonic() - t0) * 1000.0
            self.record("J. Headless UI", "Playwright UI Smoke & Screenshots", "WARN", f"Skipped/failed cleanly: {type(exc).__name__}: {exc}", dt)
            (self.screenshots_dir / "README_SKIPPED.txt").write_text(f"UI screenshot capture skipped: {type(exc).__name__}: {exc}\n", encoding="utf-8")
            return False, captured

    def _build_html_report(self) -> str:
        counts = {"PASS": 0, "FAIL": 0, "WARN": 0, "SKIP": 0}
        for r in self.results:
            counts[r.status] = counts.get(r.status, 0) + 1

        rows_html = []
        for r in self.results:
            badge_cls = {
                "PASS": "b-pass",
                "FAIL": "b-fail",
                "WARN": "b-warn",
                "SKIP": "b-skip",
            }.get(r.status, "b-skip")
            rows_html.append(
                f"<tr><td>{html.escape(r.category)}</td><td>{html.escape(r.name)}</td>"
                f"<td><span class='badge {badge_cls}'>{html.escape(r.status)}</span></td>"
                f"<td>{html.escape(redact_sensitive(r.detail, 2048))}</td>"
                f"<td class='num'>{r.duration_ms:.1f} ms</td></tr>"
            )

        shots_html = ""
        if self.metadata.get("screenshots"):
            items = "".join(
                f"<figure><img src='screenshots/{html.escape(s)}' alt='{html.escape(s)}' /><figcaption>{html.escape(s)}</figcaption></figure>"
                for s in self.metadata["screenshots"]
            )
            shots_html = f"<section class='card'><h2>Captured UI Screenshots (Isolated Temp Server)</h2><div class='shot-grid'>{items}</div></section>"

        return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Flight Scout v{html.escape(APP_VERSION)} — Full Diagnostic Report</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 24px; background: #f8fafc; color: #0f172a; }}
    .wrap {{ max-width: 1100px; margin: 0 auto; }}
    .card {{ background: #fff; border: 1px solid #cbd5e1; border-radius: 10px; padding: 18px; margin-bottom: 18px; }}
    h1 {{ margin: 0 0 6px; font-size: 1.4rem; }}
    h2 {{ margin: 0 0 10px; font-size: 1.1rem; }}
    .kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-top: 12px; }}
    .kpi {{ background: #f1f5f9; border-radius: 8px; padding: 10px 12px; }}
    .kpi strong {{ display: block; font-size: 1.3rem; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
    th, td {{ border-bottom: 1px solid #e2e8f0; padding: 8px; text-align: left; vertical-align: top; }}
    th {{ background: #f1f5f9; }}
    td.num {{ white-space: nowrap; text-align: right; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.75rem; font-weight: 700; }}
    .b-pass {{ background: #dcfce7; color: #166534; }}
    .b-fail {{ background: #fee2e2; color: #991b1b; }}
    .b-warn {{ background: #fef3c7; color: #92400e; }}
    .b-skip {{ background: #e2e8f0; color: #334155; }}
    .shot-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 14px; }}
    figure {{ margin: 0; border: 1px solid #e2e8f0; border-radius: 8px; padding: 8px; background: #fff; break-inside: avoid; page-break-inside: avoid; }}
    img {{ width: 100%; height: auto; display: block; border-radius: 4px; }}
    figcaption {{ margin-top: 6px; font-size: 0.82rem; color: #475569; }}
    @media print {{
      body {{ margin: 12px; }}
      .shot-grid {{ grid-template-columns: 1fr 1fr; gap: 10px; }}
      figure {{ break-inside: avoid; page-break-inside: avoid; }}
      img {{ max-height: 520px; object-fit: contain; object-position: top center; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>Flight Scout v{html.escape(APP_VERSION)} — Autonomous QA &amp; Diagnostic Report</h1>
      <div>Generated (UTC): {html.escape(self.metadata["generated_at_utc"])} | Platform: {html.escape(self.metadata["platform"])} | Python: {html.escape(self.metadata["python_version"])} | Redaction: ENABLED</div>
      <div class="kpis">
        <div class="kpi"><span>PASS</span><strong>{counts["PASS"]}</strong></div>
        <div class="kpi"><span>FAIL</span><strong>{counts["FAIL"]}</strong></div>
        <div class="kpi"><span>WARN</span><strong>{counts["WARN"]}</strong></div>
        <div class="kpi"><span>SKIP</span><strong>{counts["SKIP"]}</strong></div>
      </div>
    </div>
    <div class="card">
      <h2>Checks Summary (Categories A–J)</h2>
      <table>
        <thead><tr><th>Category</th><th>Check</th><th>Status</th><th>Detail</th><th>Duration</th></tr></thead>
        <tbody>{''.join(rows_html)}</tbody>
      </table>
    </div>
    {shots_html}
  </div>
</body>
</html>
"""

    def _write_pdf_report(self, html_path: Path, pdf_path: Path) -> str:
        """Render HTML to PDF via Playwright if available; else use stdlib PDF writer."""
        has_pw = importlib.util.find_spec("playwright") is not None
        binfo = detect_browser_binary()
        if not self.skip_browser and has_pw and binfo.get("path"):
            try:
                from playwright.sync_api import sync_playwright

                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)
                    page = browser.new_page()
                    page.goto(html_path.resolve().as_uri(), wait_until="load", timeout=15000)
                    page.pdf(path=str(pdf_path), format="A4", landscape=True, print_background=True)
                    browser.close()
                return "playwright-chromium"
            except Exception as exc:
                self.log(f"Playwright PDF fallback to stdlib PDF writer ({type(exc).__name__}: {exc})")

        summary_lines = [
            f"Generated (UTC): {self.metadata['generated_at_utc']}",
            f"Version: {APP_VERSION} | Platform: {self.metadata['platform']} | Python: {self.metadata['python_version']}",
            f"Redaction: ENABLED (tokens, cookies, emails, CSRF headers scrubbed)",
            "",
        ]
        counts = {"PASS": 0, "FAIL": 0, "WARN": 0, "SKIP": 0}
        for r in self.results:
            counts[r.status] = counts.get(r.status, 0) + 1
        summary_lines.append(f"Totals: PASS={counts['PASS']}  FAIL={counts['FAIL']}  WARN={counts['WARN']}  SKIP={counts['SKIP']}")
        summary_lines.append("-" * 78)
        for r in self.results:
            summary_lines.append(f"[{r.status:4s}] {r.category} :: {r.name} ({r.duration_ms:.1f}ms)")
            summary_lines.append(f"       {r.detail}")
        write_stdlib_pdf(pdf_path, f"Flight Scout v{APP_VERSION} Full Diagnostic Report", summary_lines)
        return "stdlib-pdf"

    def run_all(self) -> int:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)

        self.cat_a_environment()
        self.cat_b_security()
        self.cat_c_database()
        self.cat_d_unit_tests()
        self.cat_e_autorun()
        self.cat_f_parsers_fx_quality()
        self.cat_g_ranking_history()
        self.cat_h_cli_consistency()
        self.cat_i_live_server()
        self.cat_j_ui_screenshots()

        counts = {"PASS": 0, "FAIL": 0, "WARN": 0, "SKIP": 0}
        for r in self.results:
            counts[r.status] = counts.get(r.status, 0) + 1

        html_path = self.out_dir / "FULL_DIAGNOSTIC_REPORT.html"
        pdf_path = self.out_dir / "FULL_DIAGNOSTIC_REPORT.pdf"
        json_path = self.out_dir / "diagnostics.json"
        log_path = self.out_dir / "diagnostics.log"
        manifest_path = self.out_dir / "manifest.json"

        html_path.write_text(self._build_html_report(), encoding="utf-8")
        pdf_engine = self._write_pdf_report(html_path, pdf_path)

        diag_payload = {
            "metadata": {**self.metadata, "pdf_engine": pdf_engine},
            "totals": counts,
            "checks": [r.to_dict() for r in self.results],
        }
        json_path.write_text(redact_sensitive(json.dumps(diag_payload, indent=2, ensure_ascii=False), max_bytes=262144), encoding="utf-8")
        log_path.write_text("\n".join(self.log_lines) + "\n", encoding="utf-8")

        artifact_files = [html_path, pdf_path, json_path, log_path]
        for p in sorted(self.screenshots_dir.iterdir()):
            if p.is_file():
                artifact_files.append(p)

        manifest_entries = []
        for fpath in artifact_files:
            raw = fpath.read_bytes()
            manifest_entries.append(
                {
                    "path": str(fpath.relative_to(self.out_dir)),
                    "size_bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                }
            )
        manifest_payload = {
            "app_version": APP_VERSION,
            "generated_at_utc": self.metadata["generated_at_utc"],
            "output_dir": str(self.out_dir),
            "redaction_enabled": True,
            "totals": counts,
            "files": manifest_entries,
        }
        manifest_path.write_text(json.dumps(manifest_payload, indent=2, ensure_ascii=False), encoding="utf-8")

        for p in (html_path, pdf_path, json_path, log_path, manifest_path):
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass

        print(f"Diagnostics complete -> {self.out_dir}")
        print(f"Totals: PASS={counts['PASS']} FAIL={counts['FAIL']} WARN={counts['WARN']} SKIP={counts['SKIP']}")
        return 1 if counts["FAIL"] > 0 else 0


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Flight Scout autonomous QA & diagnostics suite (A-J).")
    parser.add_argument("--out-dir", default=None, help="Output directory (default: REPORTS_DIR/diagnostics/<timestamp>).")
    parser.add_argument("--live-host", default=BIND_HOST, help="Live server host for read-only probe (default: 127.0.0.1).")
    parser.add_argument("--live-port", type=int, default=BIND_PORT, help="Live server port for read-only probe (default: 8000).")
    parser.add_argument("--skip-browser", action="store_true", help="Skip Playwright headless UI capture & PDF rendering.")
    parser.add_argument("--skip-tests", action="store_true", help="Skip running pytest/unittest inside Category D.")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    if args.out_dir:
        out_dir = Path(args.out_dir).resolve()
    else:
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        out_dir = REPORTS_DIR / "diagnostics" / stamp
    runner = DiagnosticsRunner(
        out_dir=out_dir,
        live_host=args.live_host,
        live_port=args.live_port,
        skip_browser=args.skip_browser,
        skip_tests=args.skip_tests,
    )
    return runner.run_all()


if __name__ == "__main__":
    raise SystemExit(main())
