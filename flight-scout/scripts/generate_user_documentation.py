#!/usr/bin/env python3
"""Independent, read-only documentation screenshot capture utility for Flight Scout.

Strict safety guarantees:
- NEVER modifies application code, CSS, JavaScript, or the SQLite database.
- NEVER starts, stops, restarts, or interferes with Flight Scout or Chromium.
- NEVER launches a new browser instance as a fallback (never calls chromium.launch).
- NEVER submits forms, runs flight searches, refreshes FX rates, or clicks destructive buttons.
- ONLY issues read-only HTTP GET requests to an explicit allowlist of localhost endpoints.
- Redacts CSRF tokens, cookies, emails, and auth strings before saving reports.
- If live screenshots cannot be captured safely, records explicit NOT_CAPTURED statuses
  and reasons instead of fabricating or synthesizing images.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import ipaddress
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_VERSION = "1.0.0"

# Strict allowlist of read-only API endpoints we are permitted to GET.
ALLOWED_GET_PATHS: frozenset[str] = frozenset(
    {
        "/api/bootstrap",
        "/api/rankings",
        "/api/history",
        "/api/fx",
        "/api/auto/status",
    }
)

# Sensitive keys stripped/redacted from any captured JSON summary.
SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "csrf_token",
        "token",
        "authorization",
        "cookie",
        "set-cookie",
        "password",
        "secret",
        "api_key",
    }
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
URL_QUERY_TOKEN_RE = re.compile(r"([?&](?:token|key|sig|session|auth|csrf)=)[^&#\s]+", re.IGNORECASE)


@dataclasses.dataclass(frozen=True)
class ScreenshotSpec:
    filename: str
    screen_id: str
    title: str
    tab: str
    selector: str
    requires_visible_state: bool = False
    state_note: str = ""


SCREENSHOT_SPECS: tuple[ScreenshotSpec, ...] = (
    ScreenshotSpec(
        filename="01-main-screen.png",
        screen_id="main-screen",
        title="Main application screen (header, navigation tabs, initial view)",
        tab="search",
        selector="body",
    ),
    ScreenshotSpec(
        filename="02-search-configuration.png",
        screen_id="search-configuration",
        title="Plan Round-Trip Search form",
        tab="search",
        selector="#searchForm",
    ),
    ScreenshotSpec(
        filename="03-login-assistant-and-coverage.png",
        screen_id="login-assistant-and-coverage",
        title="Browser Account & Login Assistant and Coverage Summary",
        tab="search",
        selector="#coverageCard",
        requires_visible_state=True,
        state_note="Coverage Summary is hidden until at least one search plan exists.",
    ),
    ScreenshotSpec(
        filename="04-search-batches-and-progress.png",
        screen_id="search-progress",
        title="Search batches and Visible Browser Auto-Run progress",
        tab="search",
        selector="#autoRunCard",
        requires_visible_state=True,
        state_note="Auto-Run progress card is only shown when a run is active or has prior results.",
    ),
    ScreenshotSpec(
        filename="05-captcha-guidance.png",
        screen_id="captcha-guidance",
        title="CAPTCHA guidance and pause alert",
        tab="search",
        selector="#autoRunAlert",
        requires_visible_state=True,
        state_note="Only observable when a live CAPTCHA pause occurs naturally; never triggered.",
    ),
    ScreenshotSpec(
        filename="06-smart-import.png",
        screen_id="smart-import",
        title="Smart Import form (and Reconciliation if populated)",
        tab="import",
        selector="#tab-import",
    ),
    ScreenshotSpec(
        filename="07-compare-overview-and-filters.png",
        screen_id="compare-overview",
        title="Compare & Rankings filters, status strip, and KPI summary",
        tab="results",
        selector="#tab-results > .card:first-child",
    ),
    ScreenshotSpec(
        filename="08-compare-rankings-tables.png",
        screen_id="rankings-tables",
        title="Cheapest, Fastest, and Best Balance comparison tables",
        tab="results",
        selector="#tableCheapest",
    ),
    ScreenshotSpec(
        filename="09-exclusions-and-data-quality.png",
        screen_id="exclusions",
        title="Exclusions Explained summary and expandable detail list",
        tab="results",
        selector="#tableExclusions",
    ),
    ScreenshotSpec(
        filename="10-fx-and-history.png",
        screen_id="fx-and-history",
        title="FX rates, Comparable Itinerary Matches, and Source Verifications",
        tab="history",
        selector="#tab-history",
    ),
)


def is_localhost_url(url: str) -> tuple[bool, str]:
    """Allow strictly http:// URLs pointing to localhost / loopback addresses."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False, f"Unsupported scheme '{parsed.scheme}'. Only http/https localhost URLs are allowed."
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "Missing hostname in URL."
    if host == "localhost":
        return True, ""
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback:
            return True, ""
    except ValueError:
        pass
    return False, f"Refusing non-local host '{host}'. This read-only utility only connects to localhost."


def sanitize_value(value: Any) -> Any:
    """Recursively redact secrets, tokens, emails, and query credentials."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            if str(k).lower() in SENSITIVE_KEYS:
                cleaned[str(k)] = "[REDACTED]"
            else:
                cleaned[str(k)] = sanitize_value(v)
        return cleaned
    if isinstance(value, list):
        return [sanitize_value(item) for item in value]
    if isinstance(value, str):
        text = EMAIL_RE.sub("[REDACTED_EMAIL]", value)
        text = URL_QUERY_TOKEN_RE.sub(r"\1[REDACTED]", text)
        return text
    return value


def safe_get_json(base_url: str, path: str, timeout: float) -> tuple[int | None, Any, str | None]:
    """Perform a strict allowlisted read-only GET request."""
    if path not in ALLOWED_GET_PATHS:
        raise ValueError(f"Blocked non-allowlisted path: {path}")
    url = base_url.rstrip("/") + path
    req = urllib.request.Request(
        url,
        method="GET",
        headers={"Accept": "application/json", "User-Agent": f"FlightScoutDocCapture/{SCRIPT_VERSION}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read(2 * 1024 * 1024)  # Cap read at 2 MiB
            try:
                return status, json.loads(raw.decode("utf-8", errors="replace")), None
            except json.JSONDecodeError:
                return status, None, "Response was not valid JSON."
    except urllib.error.HTTPError as exc:
        return exc.code, None, f"HTTP {exc.code}: {exc.reason}"
    except urllib.error.URLError as exc:
        return None, None, f"Connection failed: {exc.reason}"
    except TimeoutError:
        return None, None, "Request timed out."
    except OSError as exc:
        return None, None, f"OS/network error: {exc}"


def probe_flight_scout_server(base_url: str, timeout: float) -> dict[str, Any]:
    """Verify whether base_url actually hosts Flight Scout (without modifying anything)."""
    status, data, err = safe_get_json(base_url, "/api/bootstrap", timeout)
    result: dict[str, Any] = {
        "base_url": base_url,
        "reachable": status is not None,
        "http_status": status,
        "is_flight_scout": False,
        "version": None,
        "search_count": 0,
        "auto_run_state": None,
        "auto_run_active": False,
        "error": None,
        "api_summary": {},
    }

    if err is not None:
        if status in (401, 403):
            result["error"] = (
                f"Service on {base_url} returned HTTP {status} on /api/bootstrap. "
                "It does not appear to be an accessible Flight Scout instance (port may belong to another app)."
            )
        else:
            result["error"] = f"Flight Scout server not reachable at {base_url}: {err}"
        return result

    required_keys = {"csrf_token", "defaults", "searches"}
    if not isinstance(data, dict) or not required_keys.issubset(data.keys()):
        result["error"] = (
            f"Service on {base_url} responded HTTP {status}, but JSON shape does not match Flight Scout /api/bootstrap."
        )
        return result

    result["is_flight_scout"] = True
    result["version"] = sanitize_value(data.get("version"))
    searches = data.get("searches") if isinstance(data.get("searches"), list) else []
    result["search_count"] = len(searches)

    # Read-only secondary status summaries (counts only, secrets redacted).
    auto_status, auto_data, auto_err = safe_get_json(base_url, "/api/auto/status", timeout)
    if auto_err is None and isinstance(auto_data, dict):
        result["auto_run_state"] = sanitize_value(auto_data.get("state"))
        result["auto_run_active"] = bool(auto_data.get("active"))
        result["api_summary"]["auto_run"] = {
            "state": sanitize_value(auto_data.get("state")),
            "active": bool(auto_data.get("active")),
            "completed_links": auto_data.get("completed_links", 0),
            "total_links": auto_data.get("total_links", 0),
            "captcha_skipped_links": auto_data.get("captcha_skipped_links", 0),
            "total_offers_imported": auto_data.get("total_offers_imported", 0),
        }
    elif auto_err:
        result["api_summary"]["auto_run_error"] = auto_err

    fx_status, fx_data, fx_err = safe_get_json(base_url, "/api/fx", timeout)
    if fx_err is None and isinstance(fx_data, list):
        result["api_summary"]["fx_cached_count"] = len(fx_data)
    elif fx_err:
        result["api_summary"]["fx_error"] = fx_err

    hist_status, hist_data, hist_err = safe_get_json(base_url, "/api/history", timeout)
    if hist_err is None and isinstance(hist_data, dict):
        result["api_summary"]["history_matches_count"] = len(hist_data.get("matches", []) or [])
        result["api_summary"]["source_verifications_count"] = len(
            hist_data.get("source_verifications", []) or []
        )
    elif hist_err:
        result["api_summary"]["history_error"] = hist_err

    rank_status, rank_data, rank_err = safe_get_json(base_url, "/api/rankings", timeout)
    if rank_err is None and isinstance(rank_data, dict):
        sc = rank_data.get("summary_counts") or {}
        result["api_summary"]["rankings_summary_counts"] = sanitize_value(sc)
        result["api_summary"]["exclusions_summary_groups"] = len(rank_data.get("exclusions_summary") or [])
    elif rank_err:
        result["api_summary"]["rankings_error"] = rank_err

    return result


def probe_cdp_endpoint(cdp_url: str, timeout: float) -> tuple[bool, dict[str, Any] | None, str | None]:
    """Check whether an explicitly supplied localhost CDP endpoint responds."""
    ok, msg = is_localhost_url(cdp_url)
    if not ok:
        return False, None, msg
    url = cdp_url.rstrip("/") + "/json/version"
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(256 * 1024)
            info = json.loads(raw.decode("utf-8", errors="replace"))
            if isinstance(info, dict):
                return True, {
                    "browser": sanitize_value(info.get("Browser")),
                    "protocol_version": sanitize_value(info.get("Protocol-Version")),
                }, None
            return False, None, "CDP /json/version returned unexpected JSON."
    except urllib.error.HTTPError as exc:
        return False, None, f"CDP HTTP {exc.code}: {exc.reason}"
    except urllib.error.URLError as exc:
        return False, None, f"CDP connection failed: {exc.reason}"
    except (json.JSONDecodeError, TimeoutError, OSError) as exc:
        return False, None, f"CDP probe error: {exc}"


def capture_via_existing_cdp(
    *,
    cdp_url: str,
    base_url: str,
    out_dir: Path,
    allow_tab_switch: bool,
    timeout: float,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Attach strictly to an existing Chromium CDP session (never launches a browser)."""
    errors: list[str] = []
    outcomes: list[dict[str, Any]] = []

    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]
    except ImportError:
        reason = (
            "Optional Python package 'playwright' is not installed in this environment; "
            "cannot attach to --cdp-url. No browser was launched."
        )
        errors.append(reason)
        for spec in SCREENSHOT_SPECS:
            outcomes.append(not_captured_record(spec, reason))
        return outcomes, errors

    parsed_base = urllib.parse.urlparse(base_url)
    target_origin = f"{parsed_base.scheme}://{parsed_base.netloc}".lower()

    with sync_playwright() as pw:
        # Strictly attach over CDP — NEVER call pw.chromium.launch(...)
        try:
            browser = pw.chromium.connect_over_cdp(cdp_url, timeout=int(timeout * 1000))
        except Exception as exc:  # noqa: BLE001
            reason = f"Failed to attach to existing CDP browser at {cdp_url}: {exc}"
            errors.append(reason)
            for spec in SCREENSHOT_SPECS:
                outcomes.append(not_captured_record(spec, reason))
            return outcomes, errors

        page = None
        for ctx in browser.contexts:
            for candidate in ctx.pages:
                if (candidate.url or "").lower().startswith(target_origin):
                    page = candidate
                    break
            if page is not None:
                break

        if page is None:
            reason = (
                f"No already-open tab matching {target_origin} was found in the attached browser. "
                "Refusing to open a new tab or navigate existing tabs."
            )
            errors.append(reason)
            for spec in SCREENSHOT_SPECS:
                outcomes.append(not_captured_record(spec, reason))
            return outcomes, errors

        out_dir.mkdir(parents=True, exist_ok=True)
        original_tab = page.evaluate(
            """() => {
                const btn = document.querySelector('.tab-btn.active');
                return btn ? btn.dataset.tab : null;
            }"""
        )

        try:
            for spec in SCREENSHOT_SPECS:
                active_tab = page.evaluate(
                    """() => {
                        const btn = document.querySelector('.tab-btn.active');
                        return btn ? btn.dataset.tab : null;
                    }"""
                )
                if spec.tab != active_tab:
                    if not allow_tab_switch:
                        outcomes.append(
                            not_captured_record(
                                spec,
                                f"Tab '{spec.tab}' is not currently active (active tab: '{active_tab}'). "
                                "Re-run with --allow-tab-switch to switch UI tabs non-destructively and restore the original tab.",
                            )
                        )
                        continue
                    page.evaluate(
                        """(tabName) => {
                            const btn = document.querySelector(`.tab-btn[data-tab="${tabName}"]`);
                            if (btn) btn.click();
                        }""",
                        spec.tab,
                    )
                    page.wait_for_timeout(450)

                locator = page.locator(spec.selector).first
                if locator.count() == 0:
                    outcomes.append(
                        not_captured_record(spec, f"Element selector '{spec.selector}' was not found on the page.")
                    )
                    continue

                if not locator.is_visible():
                    detail = spec.state_note or f"Element '{spec.selector}' is currently hidden."
                    outcomes.append(not_captured_record(spec, f"State not currently visible: {detail}"))
                    continue

                dest = out_dir / spec.filename
                if spec.selector == "body":
                    page.screenshot(path=str(dest), full_page=False)
                else:
                    locator.scroll_into_view_if_needed(timeout=int(timeout * 1000))
                    page.wait_for_timeout(150)
                    locator.screenshot(path=str(dest))

                outcomes.append(
                    {
                        "screen_id": spec.screen_id,
                        "filename": spec.filename,
                        "path": str(dest),
                        "title": spec.title,
                        "status": "CAPTURED",
                        "reason": None,
                        "captured_at": utc_now_iso(),
                        "size_bytes": dest.stat().st_size,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            err_msg = f"Unexpected error while capturing screenshots: {exc}"
            errors.append(err_msg)
            captured_ids = {o["screen_id"] for o in outcomes}
            for spec in SCREENSHOT_SPECS:
                if spec.screen_id not in captured_ids:
                    outcomes.append(not_captured_record(spec, err_msg))
        finally:
            if allow_tab_switch and original_tab:
                try:
                    page.evaluate(
                        """(tabName) => {
                            const btn = document.querySelector(`.tab-btn[data-tab="${tabName}"]`);
                            if (btn) btn.click();
                        }""",
                        original_tab,
                    )
                except Exception:  # noqa: BLE001
                    pass

    return outcomes, errors


def not_captured_record(spec: ScreenshotSpec, reason: str) -> dict[str, Any]:
    return {
        "screen_id": spec.screen_id,
        "filename": spec.filename,
        "path": None,
        "title": spec.title,
        "status": "NOT_CAPTURED",
        "reason": reason,
        "captured_at": None,
        "size_bytes": 0,
    }


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def default_repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    root = default_repo_root()
    parser = argparse.ArgumentParser(
        description=(
            "Read-only Flight Scout documentation screenshot utility. "
            "Never modifies app files/DB, never interrupts Chromium, and never launches a new browser."
        )
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Localhost URL of running Flight Scout instance (default: http://127.0.0.1:8000).",
    )
    parser.add_argument(
        "--cdp-url",
        default=None,
        help="Optional localhost CDP endpoint of an already-running browser (e.g. http://127.0.0.1:9222). "
        "Never launches a browser if absent.",
    )
    parser.add_argument(
        "--allow-tab-switch",
        action="store_true",
        help="When attached via --cdp-url, allow clicking read-only UI tabs (1-4) and restoring the original tab afterwards.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=root / "docs" / "screenshots",
        help="Directory for screenshots and default report output.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Optional custom JSON report path (default: <out-dir>/capture_report.json).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=5.0,
        help="Network timeout in seconds for read-only probes (default: 5.0).",
    )
    parser.add_argument(
        "--only-check",
        action="store_true",
        help="Probe server/CDP availability only; do not capture screenshots or write files.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ok_base, base_err = is_localhost_url(args.base_url)
    if not ok_base:
        print(f"ERROR: {base_err}", file=sys.stderr)
        return 2

    if args.cdp_url:
        ok_cdp, cdp_err = is_localhost_url(args.cdp_url)
        if not ok_cdp:
            print(f"ERROR: {cdp_err}", file=sys.stderr)
            return 2

    if args.timeout <= 0:
        print("ERROR: --timeout must be greater than 0.", file=sys.stderr)
        return 2

    out_dir: Path = args.out_dir.resolve()
    report_path: Path = args.report.resolve() if args.report else out_dir / "capture_report.json"

    errors: list[str] = []
    limitations: list[str] = [
        "Script is strictly read-only: it never modifies app code, SQLite records, or search settings.",
        "Script never calls chromium.launch() and never starts a secondary browser instance.",
        "CAPTCHA states are never artificially triggered; they are captured only if already displayed.",
    ]

    server_probe = probe_flight_scout_server(args.base_url, args.timeout)
    if server_probe.get("error"):
        errors.append(str(server_probe["error"]))

    cdp_info: dict[str, Any] = {
        "provided": bool(args.cdp_url),
        "url": args.cdp_url,
        "reachable": False,
        "browser_info": None,
        "error": None,
    }
    if args.cdp_url:
        cdp_ok, browser_info, cdp_err = probe_cdp_endpoint(args.cdp_url, args.timeout)
        cdp_info["reachable"] = cdp_ok
        cdp_info["browser_info"] = browser_info
        cdp_info["error"] = cdp_err
        if cdp_err:
            errors.append(cdp_err)
    else:
        limitations.append(
            "No --cdp-url was supplied. Running Chromium sessions started without a localhost "
            "remote-debugging port cannot be attached safely without restarting the browser."
        )

    outcomes: list[dict[str, Any]] = []
    if args.only_check:
        reason = "Dry-run check (--only-check): screenshot capture skipped."
        outcomes = [not_captured_record(spec, reason) for spec in SCREENSHOT_SPECS]
    elif not server_probe["is_flight_scout"]:
        reason = str(server_probe.get("error") or f"No accessible Flight Scout server at {args.base_url}.")
        outcomes = [not_captured_record(spec, reason) for spec in SCREENSHOT_SPECS]
    elif not args.cdp_url:
        reason = (
            "No safe attachable browser endpoint (--cdp-url) provided. "
            "Refusing to launch a new browser instance automatically."
        )
        outcomes = [not_captured_record(spec, reason) for spec in SCREENSHOT_SPECS]
    elif not cdp_info["reachable"]:
        reason = f"Provided --cdp-url ({args.cdp_url}) is unreachable: {cdp_info['error']}"
        outcomes = [not_captured_record(spec, reason) for spec in SCREENSHOT_SPECS]
    else:
        outcomes, cap_errors = capture_via_existing_cdp(
            cdp_url=args.cdp_url,
            base_url=args.base_url,
            out_dir=out_dir,
            allow_tab_switch=bool(args.allow_tab_switch),
            timeout=args.timeout,
        )
        errors.extend(cap_errors)

    captured_count = sum(1 for item in outcomes if item["status"] == "CAPTURED")
    not_captured_count = len(outcomes) - captured_count

    report: dict[str, Any] = {
        "script_version": SCRIPT_VERSION,
        "generated_at": utc_now_iso(),
        "mode": "only_check" if args.only_check else "safe_read_only_capture",
        "server_probe": sanitize_value(server_probe),
        "cdp_probe": sanitize_value(cdp_info),
        "summary": {
            "total_specs": len(outcomes),
            "captured": captured_count,
            "not_captured": not_captured_count,
            "error_count": len(errors),
        },
        "screenshots": outcomes,
        "errors": [sanitize_value(e) for e in errors],
        "limitations": limitations,
    }

    if not args.only_check:
        out_dir.mkdir(parents=True, exist_ok=True)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        try:
            os.chmod(report_path, 0o600)
        except OSError:
            pass

    print("=== Flight Scout Safe Documentation Capture Report ===")
    print(f"Base URL:        {args.base_url}")
    print(f"Flight Scout OK: {server_probe['is_flight_scout']} (HTTP {server_probe['http_status']})")
    if server_probe.get("version"):
        print(f"App Version:     {server_probe['version']}")
    print(f"CDP Provided:    {cdp_info['provided']} (reachable: {cdp_info['reachable']})")
    print(f"Captured:        {captured_count} / {len(outcomes)}")
    print(f"Not Captured:    {not_captured_count} / {len(outcomes)}")
    if not args.only_check:
        print(f"Report Written:  {report_path}")
    print("")
    for item in outcomes:
        status_label = "CAPTURED    " if item["status"] == "CAPTURED" else "NOT_CAPTURED"
        extra = f" ({item['size_bytes']} bytes)" if item["status"] == "CAPTURED" else f" — {item['reason']}"
        print(f"  [{status_label}] {item['filename']}: {item['title']}{extra}")
    if errors:
        print("\nErrors / Probes:")
        for err in errors:
            print(f"  - {err}")
    print("\nLimitations:")
    for lim in limitations:
        print(f"  - {lim}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
