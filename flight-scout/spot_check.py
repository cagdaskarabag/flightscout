#!/usr/bin/env python3
"""Read-only spot-check tool for auditing real imported offers in SQLite.

Picks random offers per provider from data/flight_scout.db and prints every
extracted field alongside its source link (or reconstructed deep link) and
a short excerpt so you can compare against the live site in ~15-20 minutes.

Usage:
  .venv/bin/python spot_check.py
  .venv/bin/python spot_check.py --cheapest-eligible --total 10
  .venv/bin/python spot_check.py --cheapest-eligible --search-id srch_abc123 --total 10
  .venv/bin/python spot_check.py --per-source 3 --total 12 --seed 42
  .venv/bin/python spot_check.py --format markdown --output spot_check_report.md
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path
from typing import Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import APP_VERSION, DB_PATH, migrate_legacy_state  # noqa: E402
from app.models import PassengerComposition  # noqa: E402
from app.services.deeplinks import SOURCES_SUPPORTED, build_source_link  # noqa: E402
from app.utils.security import sanitize_text_for_log  # noqa: E402

PAX_SIG_RE = re.compile(r"^A(\d+)\|C(\d+)\[([^\]]*)\]\|IL(\d+)\|IS(\d+)$")


def _parse_passenger_signature(sig: str) -> tuple[PassengerComposition, bool]:
    """Parse stored signature like 'A2|C1[6]|IL0|IS0'. Returns (pax, exact_flag)."""
    m = PAX_SIG_RE.match((sig or "").strip())
    if not m:
        return PassengerComposition(adults=1), False
    adults = max(1, int(m.group(1)))
    ages_raw = m.group(3).strip()
    child_ages: tuple[int, ...] = ()
    if ages_raw and ages_raw.lower() != "none":
        parsed_ages = []
        for tok in ages_raw.split(","):
            tok = tok.strip()
            if tok.isdigit():
                val = int(tok)
                if 2 <= val <= 17:
                    parsed_ages.append(val)
        child_ages = tuple(parsed_ages)
    return (
        PassengerComposition(
            adults=adults,
            child_ages=child_ages,
            infants_lap=int(m.group(4)),
            infants_seat=int(m.group(5)),
        ),
        True,
    )


def _resolve_verification_url(row: dict[str, Any]) -> tuple[str, str]:
    """Return (url, note) using stored source_url or reconstructed deep link."""
    if row.get("source_url"):
        return str(row["source_url"]), "stored source_url"
    source = str(row.get("source_name") or "")
    orig = str(row.get("origin_actual") or row.get("origin_requested") or "").upper()
    dest = str(row.get("destination_actual") or row.get("destination_requested") or "").upper()
    dep_s = row.get("departure_date")
    ret_s = row.get("return_date")
    if source in SOURCES_SUPPORTED and len(orig) == 3 and len(dest) == 3 and dep_s and ret_s:
        try:
            dep = date.fromisoformat(str(dep_s))
            ret = date.fromisoformat(str(ret_s))
            pax, exact = _parse_passenger_signature(str(row.get("passenger_signature") or ""))
            url, _sup, _unsup, _caveat = build_source_link(source, orig, dest, dep, ret, pax)
            note = "reconstructed deep link" if exact else "reconstructed deep link (default 1 adult; signature missing)"
            return url, note
        except Exception:
            pass
    return "N/A", "missing source_url and insufficient route/date metadata"


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    for json_col, out_col in (
        ("outbound_flight_numbers_json", "outbound_flight_numbers"),
        ("return_flight_numbers_json", "return_flight_numbers"),
        ("uncertain_fields_json", "uncertain_fields"),
    ):
        try:
            d[out_col] = json.loads(d.get(json_col) or "[]")
        except (TypeError, json.JSONDecodeError):
            d[out_col] = []
    return d


def load_db_summary(db_path: Path) -> dict[str, Any]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        total_offers = int(conn.execute("SELECT COUNT(*) FROM offers;").fetchone()[0])
        fx_rows = int(conn.execute("SELECT COUNT(*) FROM fx_rates;").fetchone()[0])
        by_source = [
            {
                "source_name": r["source_name"],
                "total": int(r["total"]),
                "needs_review": int(r["needs_review"]),
                "unknown_scope": int(r["unknown_scope"]),
                "missing_czk": int(r["missing_czk"]),
                "missing_duration": int(r["missing_duration"]),
            }
            for r in conn.execute(
                """
                SELECT
                    source_name,
                    COUNT(*) AS total,
                    SUM(CASE WHEN needs_review = 1 THEN 1 ELSE 0 END) AS needs_review,
                    SUM(CASE WHEN price_scope = 'UNKNOWN' THEN 1 ELSE 0 END) AS unknown_scope,
                    SUM(CASE WHEN price_czk IS NULL THEN 1 ELSE 0 END) AS missing_czk,
                    SUM(CASE WHEN total_journey_duration_min IS NULL THEN 1 ELSE 0 END) AS missing_duration
                FROM offers
                GROUP BY source_name
                ORDER BY total DESC, source_name ASC;
                """
            ).fetchall()
        ]
        return {
            "total_offers": total_offers,
            "fx_rates_rows": fx_rows,
            "by_source": by_source,
        }
    finally:
        conn.close()


def _is_cheapest_eligible_row(item: dict[str, Any]) -> bool:
    """Apply v0.104 cheapest_eligible gate (price/scope/currency/quality; duration optional)."""
    if bool(item.get("airport_mismatch")):
        return False
    scope = str(item.get("price_scope") or "").strip().upper()
    if scope != "TOTAL_ITINERARY":
        return False
    if item.get("price_czk") in (None, ""):
        return False
    cur = str(item.get("currency_original") or "").strip().upper()
    if cur in ("", "UNKNOWN"):
        return False
    quality = str(item.get("quality_level") or "UNVERIFIED").strip().upper()
    if quality == "UNVERIFIED":
        return False
    return True


def select_spot_check_offers(
    db_path: Path,
    per_source: int = 3,
    total: int = 10,
    seed: Optional[int] = None,
    source_filter: Optional[str] = None,
    only_needs_review: bool = False,
    cheapest_eligible_only: bool = False,
    search_id: Optional[str] = None,
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        clauses: list[str] = []
        params: list[Any] = []
        if source_filter:
            clauses.append("source_name = ?")
            params.append(source_filter)
        if search_id:
            clauses.append("search_id = ?")
            params.append(search_id)
        if only_needs_review:
            clauses.append("needs_review = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"SELECT * FROM offers {where} ORDER BY imported_at DESC;",
            tuple(params),
        ).fetchall()
    finally:
        conn.close()

    by_source: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        item = _row_to_dict(row)
        if cheapest_eligible_only and not _is_cheapest_eligible_row(item):
            continue
        src = str(item.get("source_name") or "Unknown")
        by_source.setdefault(src, []).append(item)

    if not by_source:
        return []

    # Round-robin pick up to per_source from each provider (balanced coverage)
    shuffled: dict[str, list[dict[str, Any]]] = {}
    for src in sorted(by_source):
        pool = list(by_source[src])
        rng.shuffle(pool)
        shuffled[src] = pool[: max(1, per_source)]

    selected: list[dict[str, Any]] = []
    max_cap = max(1, total) if total > 0 else sum(len(v) for v in shuffled.values())
    idx = 0
    while len(selected) < max_cap:
        added_any = False
        for src in sorted(shuffled):
            if idx < len(shuffled[src]):
                selected.append(shuffled[src][idx])
                added_any = True
                if len(selected) >= max_cap:
                    break
        if not added_any:
            break
        idx += 1

    for item in selected:
        url, url_note = _resolve_verification_url(item)
        item["check_url"] = url
        item["check_url_note"] = url_note
    return selected


def _fmt_duration(minutes: Any) -> str:
    if minutes is None:
        return "Unknown"
    m = int(minutes)
    return f"{m // 60}h {m % 60:02d}m ({m} min)"


def render_spot_check_report(
    summary: dict[str, Any],
    offers: list[dict[str, Any]],
    fmt: str = "text",
) -> str:
    lines: list[str] = []
    if fmt == "markdown":
        lines.append(f"# Flight Scout v{APP_VERSION} — Real Offer Spot-Check")
        lines.append("")
        lines.append(f"- **Version:** `{APP_VERSION}`")
        lines.append(f"- **Total Offers in DB:** {summary['total_offers']}")
        lines.append(f"- **Cached FX Rates (`fx_rates`):** {summary['fx_rates_rows']}")
        if summary["fx_rates_rows"] == 0:
            lines.append("- **Warning:** `fx_rates` is empty. Open Tab 4 and click **Refresh CNB/ECB Rates** so non-CZK offers convert to CZK.")
        lines.append("")
        lines.append("| Provider | Offers | Needs Review | UNKNOWN Scope | Missing CZK | Missing Duration |")
        lines.append("| :--- | ---: | ---: | ---: | ---: | ---: |")
        for s in summary["by_source"]:
            lines.append(
                f"| {s['source_name']} | {s['total']} | {s['needs_review']} | {s['unknown_scope']} | {s['missing_czk']} | {s['missing_duration']} |"
            )
        lines.append("")
        lines.append(f"## Sampled Offers ({len(offers)})")
        lines.append("")
        for i, o in enumerate(offers, start=1):
            excerpt = sanitize_text_for_log(str(o.get("raw_excerpt") or "").replace("\n", " "), max_bytes=280)
            lines.append(f"### {i}. {o['source_name']} — `{o['offer_id']}`")
            lines.append(f"- **Captured:** `{o.get('imported_at') or o.get('capture_date')}` (`{o.get('input_format')}`, `{o.get('verification_status')}`)")
            lines.append(f"- **Route:** `{o.get('origin_actual') or '?'} -> {o.get('destination_actual') or '?'}` (requested: `{o.get('origin_requested')} -> {o.get('destination_requested') or '?'}`{', **MISMATCH**' if o.get('airport_mismatch') else ''})")
            lines.append(f"- **Dates:** `{o.get('departure_date') or '?'} -> {o.get('return_date') or '?'}` | **Pax:** `{o.get('passenger_signature')}`")
            lines.append(
                f"- **Price:** `{o.get('price_original') or '?'} {o.get('currency_original') or '?'}` "
                f"| **Scope:** `{o.get('price_scope')}` "
                f"| **CZK:** `{o.get('price_czk') or 'Unavailable'}`"
                + (f" ({o.get('fx_source')} {o.get('fx_rate_date')}, rate={o.get('fx_rate_used')})" if o.get("fx_rate_used") else "")
            )
            lines.append(
                f"- **Airlines:** `{o.get('outbound_airline')}` / `{o.get('return_airline')}` "
                f"| **Stops:** `{o.get('outbound_stops')}` / `{o.get('return_stops')}` "
                f"| **Out Dur:** `{_fmt_duration(o.get('outbound_duration_min'))}` "
                f"| **Ret Dur:** `{_fmt_duration(o.get('return_duration_min'))}` "
                f"| **Total Dur:** `{_fmt_duration(o.get('total_journey_duration_min'))}` (layover={o.get('layover_included')})"
            )
            lines.append(f"- **Baggage:** `{o.get('baggage_info')}` | **Quality:** `{o.get('quality_level') or 'UNVERIFIED'}` (needs_review=`{bool(o.get('needs_review'))}`) | **Uncertain:** `{', '.join(o.get('uncertain_fields') or []) or 'none'}`")
            lines.append(f"- **Open to Verify ({o.get('check_url_note')}, type={o.get('source_url_type') or 'NONE'}):** {o.get('check_url')}")
            if excerpt:
                lines.append(f"- **Excerpt:** `{excerpt}`")
            lines.append("- **Check:** `[ ] Price` `[ ] Scope` `[ ] Duration` `[ ] Stops/Dates`")
            lines.append("")
        return "\n".join(lines)

    lines.append(f"=== Flight Scout v{APP_VERSION} — Real Offer Spot-Check ===")
    lines.append(f"Total offers in DB: {summary['total_offers']} | Cached FX rates: {summary['fx_rates_rows']}")
    if summary["fx_rates_rows"] == 0:
        lines.append("WARNING: fx_rates table is empty. Click 'Refresh CNB/ECB Rates' in Tab 4 before ranking non-CZK offers.")
    lines.append("\nProvider quality overview:")
    for s in summary["by_source"]:
        lines.append(
            f"  - {s['source_name']:<15} total={s['total']:<4} needs_review={s['needs_review']:<4} "
            f"unknown_scope={s['unknown_scope']:<4} missing_czk={s['missing_czk']:<4} missing_dur={s['missing_duration']}"
        )

    lines.append(f"\nSampled {len(offers)} offer(s) for manual verification:")
    for i, o in enumerate(offers, start=1):
        excerpt = sanitize_text_for_log(str(o.get("raw_excerpt") or "").replace("\n", " "), max_bytes=260)
        lines.append(f"\n[{i}] {o['source_name']} | id={o['offer_id']}")
        lines.append(f"    Captured : {o.get('imported_at') or o.get('capture_date')} ({o.get('input_format')}, {o.get('verification_status')})")
        mismatch = f"  <-- MISMATCH: {o.get('airport_mismatch_reason')}" if o.get("airport_mismatch") else ""
        lines.append(f"    Route    : {o.get('origin_actual') or '?'} -> {o.get('destination_actual') or '?'} (req: {o.get('origin_requested')} -> {o.get('destination_requested') or '?'}){mismatch}")
        lines.append(f"    Dates    : {o.get('departure_date') or '?'} -> {o.get('return_date') or '?'} | Pax: {o.get('passenger_signature')}")
        fx_info = f" ({o.get('fx_source')} {o.get('fx_rate_date')} rate={o.get('fx_rate_used')})" if o.get("fx_rate_used") else ""
        lines.append(f"    Price    : {o.get('price_original') or '?'} {o.get('currency_original') or '?'} | Scope: {o.get('price_scope')} | CZK: {o.get('price_czk') or 'Unavailable'}{fx_info}")
        lines.append(
            f"    Flight   : {o.get('outbound_airline')} / {o.get('return_airline')} | "
            f"Stops: {o.get('outbound_stops')}/{o.get('return_stops')} | "
            f"OutDur: {_fmt_duration(o.get('outbound_duration_min'))} | "
            f"RetDur: {_fmt_duration(o.get('return_duration_min'))} | "
            f"TotalDur: {_fmt_duration(o.get('total_journey_duration_min'))} (layover={o.get('layover_included')})"
        )
        lines.append(f"    Baggage  : {o.get('baggage_info')} | Quality: {o.get('quality_level') or 'UNVERIFIED'} | NeedsReview: {bool(o.get('needs_review'))} | Uncertain: {', '.join(o.get('uncertain_fields') or []) or 'none'}")
        lines.append(f"    Open URL : {o.get('check_url')} ({o.get('check_url_note')}, type={o.get('source_url_type') or 'NONE'})")
        if excerpt:
            lines.append(f"    Excerpt  : {excerpt}")
        lines.append("    Checklist: [ ] Price  [ ] Scope  [ ] Duration  [ ] Stops/Dates")

    lines.append("\nTip: If more than 20% of checked offers disagree with the live site, fix that provider's parser first.")
    return "\n".join(lines) + "\n"


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read-only spot-check sampling of imported Flight Scout offers.")
    parser.add_argument("--db", default=str(DB_PATH), help=f"Path to SQLite database (default: {DB_PATH}).")
    parser.add_argument("--per-source", type=int, default=3, help="Max random offers per provider (default: 3).")
    parser.add_argument("--total", type=int, default=10, help="Max total offers to print (default: 10, 0=no cap).")
    parser.add_argument("--source", default=None, help="Filter to a single provider name (e.g. 'KAYAK').")
    parser.add_argument("--search-id", default=None, help="Filter to a single saved search_id.")
    parser.add_argument("--cheapest-eligible", action="store_true", help="Sample only offers passing v0.104+ cheapest_eligible gates (duration optional).")
    parser.add_argument("--only-needs-review", action="store_true", help="Sample only offers flagged needs_review=1.")
    parser.add_argument("--seed", type=int, default=None, help="Optional random seed for reproducible sampling.")
    parser.add_argument("--format", choices=("text", "markdown"), default="text", help="Output format (default: text).")
    parser.add_argument("--output", default=None, help="Optional file path to save report (written with 0600 permissions).")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    db_path = Path(args.db)
    if db_path == DB_PATH:
        migrate_legacy_state()
    if not db_path.exists():
        print(f"Database not found at {db_path}. Run an import or Auto-Run first.", file=sys.stderr)
        return 1

    summary = load_db_summary(db_path)
    if summary["total_offers"] == 0:
        print("Database contains 0 offers yet.", file=sys.stderr)
        return 1

    offers = select_spot_check_offers(
        db_path=db_path,
        per_source=args.per_source,
        total=args.total,
        seed=args.seed,
        source_filter=args.source,
        only_needs_review=args.only_needs_review,
        cheapest_eligible_only=args.cheapest_eligible,
        search_id=args.search_id,
    )
    report = render_spot_check_report(summary, offers, fmt=args.format)
    if args.output:
        out = Path(args.output)
        out.write_text(report, encoding="utf-8")
        try:
            os.chmod(out, 0o600)
        except OSError:
            pass
        print(f"Spot-check report written to {out} ({len(offers)} offers).")
    else:
        print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
