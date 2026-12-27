#!/usr/bin/env python3
"""Automated end-to-end search runner for Flight Scout Option A+ (PRG -> IST).

Runs the exact multi-provider search against your local running Flight Scout
server (http://127.0.0.1:8000) after you complete login / cookie setup:

  1. Start server first in Terminal 1: ./start.sh
  2. (Recommended) Log in via Login Assistant first (--open-login does this for you)
  3. Run this script in Terminal 2:
       .venv/bin/python run_prg_ist_test_search.py --open-login
     Or, if you already logged in via the web UI:
       .venv/bin/python run_prg_ist_test_search.py --yes

By default, CAPTCHA-blocked providers are automatically skipped so the script
does not lock you at the screen. Pass --pause-on-captcha to pause for manual
resolution instead.
"""

from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
from typing import Any, Optional

DEFAULT_SOURCES = ["Google Flights", "Skyscanner", "KAYAK", "Kiwi", "Expedia"]

PROVIDER_LOGIN_URLS = {
    "Google Flights": "https://www.google.com/travel/flights?hl=en",
    "Skyscanner": "https://www.skyscanner.cz",
    "KAYAK": "https://www.kayak.com",
    "Kiwi": "https://www.kiwi.com/en/",
    "Expedia": "https://www.expedia.com/Flights",
}


class FlightScoutClient:
    def __init__(self, host: str = "127.0.0.1", port: int = 8000) -> None:
        self.host = host
        self.port = port
        self.csrf_token = ""

    def request(
        self,
        method: str,
        path: str,
        payload: Optional[dict[str, Any]] = None,
        timeout: float = 20.0,
    ) -> dict[str, Any]:
        headers: dict[str, str] = {"Host": f"{self.host}:{self.port}"}
        body: Optional[bytes] = None
        if method != "GET":
            headers["X-CSRF-Token"] = self.csrf_token
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode("utf-8")
        conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
        finally:
            conn.close()
        data = json.loads(raw) if raw.strip() else {}
        if resp.status >= 400:
            detail = data.get("detail") if isinstance(data, dict) else raw
            raise RuntimeError(f"HTTP {resp.status} on {method} {path}: {detail}")
        return data

    def bootstrap(self) -> dict[str, Any]:
        data = self.request("GET", "/api/bootstrap")
        self.csrf_token = str(data.get("csrf_token") or "")
        return data


def build_search_payload(args: argparse.Namespace) -> dict[str, Any]:
    dests = [d.strip().upper() for d in args.dest.split(",") if d.strip()]
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    return {
        "origin": args.origin.strip().upper(),
        "destinations": dests,
        "window_start": args.start,
        "window_end": args.end,
        "target_stay_days": args.stay,
        "stay_tolerance_days": args.tolerance,
        "adults": args.adults,
        "child_ages": [],
        "infants_lap": 0,
        "infants_seat": 0,
        "value_per_hour_czk": args.value_per_hour,
        "sources": sources,
    }


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Automatically run the PRG -> IST multi-provider flight search via local Flight Scout server."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Local Flight Scout host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Local Flight Scout port (default: 8000)")
    parser.add_argument("--origin", default="PRG", help="Origin IATA or city (default: PRG)")
    parser.add_argument("--dest", default="IST", help="Comma-separated destinations (default: IST)")
    parser.add_argument("--start", default="2027-02-09", help="Departure window start YYYY-MM-DD (default: 2027-02-09)")
    parser.add_argument("--end", default="2027-02-11", help="Departure window end YYYY-MM-DD (default: 2027-02-11)")
    parser.add_argument("--stay", type=int, default=2, help="Target stay days (default: 2)")
    parser.add_argument("--tolerance", type=int, default=1, help="Stay tolerance +/- days (default: 1)")
    parser.add_argument("--adults", type=int, default=2, help="Number of adult passengers (default: 2)")
    parser.add_argument("--value-per-hour", type=float, default=400.0, help="Time value CZK/hour (default: 400)")
    parser.add_argument(
        "--sources",
        default=",".join(DEFAULT_SOURCES),
        help="Comma-separated providers (default: all 5 supported)",
    )
    parser.add_argument(
        "--pacing",
        choices=("slow", "moderate", "gentle"),
        default="slow",
        help="Per-site pacing: slow=90-180s (default), moderate=40-80s, gentle=15-30s",
    )
    parser.add_argument(
        "--pause-on-captcha",
        action="store_true",
        help="Pause entire run on CAPTCHA and wait for manual input (default auto-skips blocked providers).",
    )
    parser.add_argument(
        "--continue-on-captcha",
        action="store_true",
        help="Deprecated alias for the default behavior (auto-skip CAPTCHA-blocked providers).",
    )
    parser.add_argument(
        "--max-links",
        type=int,
        default=None,
        help="Optional cap on total links to process in this test run.",
    )
    parser.add_argument(
        "--open-login",
        action="store_true",
        help="Open non-automated login tabs first so you can sign in & accept cookies before starting.",
    )
    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Start Auto-Run immediately without waiting for an initial Enter confirmation.",
    )
    return parser.parse_args(argv)


def should_stop_on_captcha(args: argparse.Namespace) -> bool:
    """Auto-skip CAPTCHAs by default; only pause when --pause-on-captcha is set."""
    return bool(getattr(args, "pause_on_captcha", False) and not getattr(args, "continue_on_captcha", False))


def _print_summary(st: dict[str, Any], rankings: Optional[dict[str, Any]]) -> None:
    print("\n=== Auto-Run Result Summary ===")
    print(
        f"State: {st.get('state')} | Links imported: {st.get('completed_links')}/{st.get('total_links')} | "
        f"Offers imported: {st.get('total_offers_imported')} | Skipped: {st.get('skipped_links')} | Failed: {st.get('failed_links')}"
    )
    if st.get("message"):
        print(f"Message: {st['message']}")

    results = st.get("results") or []
    if results:
        print("\nPer-link breakdown:")
        for r in results:
            note = r.get("reason") or (f"{r.get('needs_review')} need review" if r.get("needs_review") else "OK")
            print(
                f"  - [{r.get('status')}] {r.get('source')} | {r.get('route')} {r.get('dates')} "
                f"| offers={r.get('offers_parsed', 0)} | {note}"
            )

    if rankings:
        counts = rankings.get("summary_counts") or {}
        print(
            f"\nRankings Summary: total={counts.get('total_offers', 0)}, "
            f"cheapest_eligible={counts.get('cheapest_eligible', 0)}, "
            f"fastest_eligible={counts.get('fastest_eligible', 0)}, "
            f"per_passenger={counts.get('per_passenger_separate', 0)}, "
            f"needs_review={counts.get('needs_review', 0)}"
        )
        for cat_label, key in (("Top Cheapest (CZK)", "cheapest"), ("Top Fastest", "fastest"), ("Best Balance", "best_balance")):
            rows = (rankings.get(key) or [])[:5]
            if rows:
                print(f"\n{cat_label}:")
                for o in rows:
                    czk_val = o.get("price_czk")
                    orig_val = o.get("price_original")
                    orig_cur = o.get("currency_original")
                    if czk_val is not None:
                        price_txt = f"{czk_val} CZK"
                        if orig_val is not None and orig_cur and orig_cur.upper() != "CZK":
                            price_txt += f" ({orig_val} {orig_cur})"
                    elif orig_val is not None:
                        price_txt = f"{orig_val} {orig_cur or 'Unknown'}"
                    else:
                        price_txt = "Unavailable"
                    print(
                        f"  * {o.get('source_name')} | {o.get('outbound_airline')} | "
                        f"{o.get('departure_date')} -> {o.get('return_date')} | "
                        f"{price_txt}"
                    )


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    client = FlightScoutClient(host=args.host, port=args.port)

    try:
        client.bootstrap()
    except Exception as exc:
        print(
            f"[ERROR] Could not connect to Flight Scout at http://{args.host}:{args.port} ({exc}).\n"
            "Start the local server first in another terminal:\n  cd flight-scout && ./start.sh",
            file=sys.stderr,
        )
        return 2

    payload = build_search_payload(args)
    selected_sources = payload["sources"]
    login_urls = [PROVIDER_LOGIN_URLS[s] for s in selected_sources if s in PROVIDER_LOGIN_URLS]

    stop_on_captcha = should_stop_on_captcha(args)
    if args.open_login and login_urls:
        print(f"Opening non-automated login window for {len(login_urls)} provider(s)...")
        client.request("POST", "/api/browser/open-login", {"url": login_urls[0], "urls": login_urls})
        input(
            "\nSign into accounts and accept cookies in the opened Chrome window.\n"
            "When ready to close that login window and start the automated search, press [Enter]... "
        )
        client.request("POST", "/api/browser/close-login", {})
    else:
        login_st = client.request("GET", "/api/browser/login-status")
        if login_st.get("active"):
            input(
                "\nA Login Assistant browser window is currently open.\n"
                "Finish logging in / accepting cookies, then press [Enter] to close it and start Auto-Run... "
            )
            client.request("POST", "/api/browser/close-login", {})
        elif not args.yes:
            print(
                f"\nReady to create & Auto-Run: {payload['origin']} -> {', '.join(payload['destinations'])} "
                f"({payload['window_start']} .. {payload['window_end']}, stay={payload['target_stay_days']}±{payload['stay_tolerance_days']}d, "
                f"adults={payload['adults']}, pacing={args.pacing}, stop_on_captcha={stop_on_captcha})"
            )
            print("Sources:", ", ".join(selected_sources))
            input("Make sure you have already signed in (e.g. via --open-login or Login Assistant), then press [Enter] to begin... ")

    search_detail = client.request("POST", "/api/searches", payload)
    search_id = search_detail["search_id"]
    batches = search_detail.get("batches") or []
    total_links = sum(len(b.get("links") or []) for b in batches)
    print(
        f"Created search {search_id}: theoretical={search_detail.get('theoretical_combinations')}, "
        f"link_represented={search_detail.get('link_represented_combinations')}, "
        f"batches={len(batches)}, total_links={total_links}"
    )

    start_payload: dict[str, Any] = {
        "search_id": search_id,
        "run_all_batches": True,
        "pacing_mode": args.pacing,
        "stop_on_captcha": stop_on_captcha,
        "auto_skip_captcha": True,
    }
    if args.max_links is not None:
        start_payload["max_links"] = args.max_links

    st = client.request("POST", "/api/auto/start", start_payload)
    print(
        f"Auto-Run started ({st.get('total_links')} links queued, "
        f"captcha_mode={'pause' if stop_on_captcha else 'auto-skip'}). Polling status..."
    )

    last_msg = ""
    last_human_prompt = ""
    while st.get("active"):
        state = st.get("state")
        msg = str(st.get("message") or "")
        if state in ("WAITING_FOR_HUMAN", "STOPPED_CAPTCHA"):
            reason = str(st.get("human_reason") or msg)
            blocked_src = str(st.get("blocked_source") or (st.get("current_link") or {}).get("source") or "provider")
            if state == "STOPPED_CAPTCHA" and not stop_on_captcha:
                print(f"[AUTO-SKIP CAPTCHA] Skipping {blocked_src} and continuing others... ({reason})")
                st = client.request("POST", "/api/auto/skip-provider", {})
                last_human_prompt = ""
                time.sleep(0.5)
                continue
            if reason != last_human_prompt:
                last_human_prompt = reason
                print("\a", end="", flush=True)
                label = "CAPTCHA PAUSED" if state == "STOPPED_CAPTCHA" else "ACTION NEEDED"
                print(f"\n[{label}] {reason}")
                choice = input(
                    f"Chrome is still open. Solve in Chrome & press [Enter] to Continue, "
                    f"'sp' + Enter to Skip {blocked_src} & continue others, 's' to Skip link, or 'q' to Stop: "
                ).strip().lower()
                if choice == "q":
                    st = client.request("POST", "/api/auto/stop", {})
                elif choice == "sp":
                    st = client.request("POST", "/api/auto/skip-provider", {})
                elif choice == "s":
                    st = client.request("POST", "/api/auto/skip", {})
                else:
                    st = client.request("POST", "/api/auto/resume", {})
                last_human_prompt = ""
                time.sleep(0.5)
                continue
        elif msg != last_msg:
            done = int(st.get("completed_links", 0)) + int(st.get("skipped_links", 0)) + int(st.get("failed_links", 0))
            print(f"[{state}] ({done}/{st.get('total_links', 0)}, offers={st.get('total_offers_imported', 0)}) {msg}")
            last_msg = msg
        time.sleep(1.5)
        st = client.request("GET", "/api/auto/status")

    if st.get("state") == "STOPPED_CAPTCHA":
        print("\a", end="", flush=True)

    rankings = None
    try:
        rankings = client.request("GET", f"/api/rankings?search_id={search_id}&value_per_hour={args.value_per_hour}")
    except Exception:
        pass

    _print_summary(st, rankings)
    return 1 if st.get("state") in ("FAILED", "STOPPED_CAPTCHA") else 0


if __name__ == "__main__":
    raise SystemExit(main())
