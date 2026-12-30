"""Read-only shareable HTML report and copyable AI decision prompt builders.

Zero AI API calls, zero external assets/CDNs, zero inline JavaScript.
Every interpolated value in exported HTML is escaped via html.escape().
"""

from __future__ import annotations

import html
from typing import Any, Optional

from app.config import APP_VERSION
from app.utils.security import utc_now_iso, validate_https_url


def _fmt_dur(minutes: Any) -> str:
    if minutes is None:
        return "Unknown"
    try:
        m = int(minutes)
    except (TypeError, ValueError):
        return "Unknown"
    if m <= 0:
        return "Unknown"
    return f"{m // 60}h {m % 60:02d}m"


def _fmt_duration_status(row: dict[str, Any]) -> str:
    label = str(row.get("duration_status") or "").strip()
    total = row.get("total_journey_duration_min")
    out_m = row.get("outbound_duration_min")
    ret_m = row.get("return_duration_min")
    total_txt = _fmt_dur(total)
    out_txt = _fmt_dur(out_m)
    ret_txt = _fmt_dur(ret_m)

    if total_txt != "Unknown":
        if out_txt != "Unknown" and ret_txt != "Unknown":
            suffix = label if label else "BOTH_LEGS"
            return f"{total_txt} ({out_txt} + {ret_txt}, {suffix})"
        if label and label not in ("BOTH_LEGS", "TOTAL_ONLY", "OUTBOUND_ONLY", "RETURN_ONLY", "UNAVAILABLE"):
            return label
        return f"{total_txt} ({label})" if label else f"Total journey: {total_txt}"
    if out_txt != "Unknown":
        return f"{out_txt} (Outbound only)"
    if ret_txt != "Unknown":
        return f"{ret_txt} (Return only)"
    if label and label not in ("BOTH_LEGS", "OUTBOUND_ONLY", "RETURN_ONLY", "TOTAL_ONLY", "UNAVAILABLE"):
        return label
    return "Unavailable"


def _fmt_leg_times(row: dict[str, Any]) -> str:
    out_t = str(row.get("outbound_times_display") or "").strip()
    ret_t = str(row.get("return_times_display") or "").strip()
    if out_t and ret_t:
        return f"Out {out_t} / Ret {ret_t}"
    if out_t:
        return f"Out {out_t}"
    if ret_t:
        return f"Ret {ret_t}"
    return str(row.get("leg_times_display") or "").replace("\n", " / ").strip()


def _fmt_stops(out_s: Any, ret_s: Any) -> str:
    def one(v: Any) -> str:
        if v is None:
            return "?"
        try:
            n = int(v)
        except (TypeError, ValueError):
            return "?"
        if n == 0:
            return "Direct"
        return f"{n} stop" if n == 1 else f"{n} stops"

    if out_s is None and ret_s is None:
        return "Unknown"
    if ret_s is None:
        return f"{one(out_s)} (Out)"
    return f"{one(out_s)} / {one(ret_s)}"


def _fmt_price_orig(row: dict[str, Any]) -> str:
    p = row.get("price_original")
    c = row.get("currency_original") or "UNKNOWN"
    if p is None:
        return "Unknown"
    return f"{p} {c}"


def _fmt_price_czk(row: dict[str, Any]) -> str:
    p = row.get("price_czk")
    if p is None:
        return "Unavailable"
    src = row.get("fx_source") or ""
    dt = row.get("fx_rate_date") or ""
    meta = f" ({src} {dt})".strip() if (src or dt) else ""
    return f"{p} CZK{(' ' + meta) if meta else ''}"


def _safe_route(row: dict[str, Any]) -> str:
    orig = row.get("origin_actual") or row.get("origin_requested") or "?"
    dest = row.get("destination_actual") or row.get("destination_requested") or "?"
    return f"{orig} → {dest}"


def _safe_airline(row: dict[str, Any]) -> str:
    out_a = row.get("outbound_airline") or "Unknown"
    ret_a = row.get("return_airline")
    if ret_a and ret_a != out_a and ret_a != "Unknown":
        return f"{out_a} / {ret_a}"
    return str(out_a)


def _fx_summary_lines(fx_rates: list[dict[str, Any]]) -> list[str]:
    if not fx_rates:
        return ["No cached FX rates found (non-CZK prices may show Unavailable)."]
    key_curs = ("EUR", "USD", "GBP", "PLN", "CHF", "TRY")
    picked = [r for r in fx_rates if str(r.get("currency", "")).upper() in key_curs]
    if not picked:
        picked = fx_rates[:8]
    return [
        f"{r.get('currency')}: {r.get('czk_per_unit')} CZK ({r.get('source')}, date={r.get('rate_date')})"
        for r in picked
    ]


def build_ai_decision_prompt(
    ranking_data: dict[str, Any],
    fx_rates: list[dict[str, Any]],
    user_preferences: str = "",
    max_rows_per_table: int = 10,
) -> str:
    """Build a deterministic, honest, paste-ready prompt for ChatGPT or Gemini (no AI API)."""
    fm = ranking_data.get("filter_meta") or {}
    c = ranking_data.get("summary_counts") or {}
    dedup = ranking_data.get("dedup_summary") or {}
    vph = ranking_data.get("value_per_hour_czk", 400)
    generated = utc_now_iso()

    lines: list[str] = [
        f"You are helping a family compare REAL round-trip flight options exported from Flight Scout v{APP_VERSION}.",
        f"Generated (UTC): {generated}",
        "",
        "STRICT ANTI-HALLUCINATION RULES:",
        "- Use ONLY the verified/listed data below. NEVER invent missing durations, baggage, airlines, currencies, or layover times.",
        "- Anything marked UNKNOWN, Unavailable, or Outbound only must stay explicitly uncertain in your advice.",
        "- NEVER multiply PER_PASSENGER prices to fabricate a family total.",
        "- Flag any AIRPORT MISMATCH (e.g. IST vs SAW) clearly before recommending a flight.",
        "- Note clearly that prices are captured snapshots and must be re-verified on the booking site before purchase.",
        "",
        "SEARCH & RANKING CONTEXT:",
        f"- Scope: {fm.get('search_label') or 'Selected search'}",
        f"- Destination filter: {fm.get('destination_filter') or 'All in scope'}",
        f"- Route filter: {fm.get('route_filter') or 'All in scope'}",
        f"- Source filter: {fm.get('source_filter') or 'All sources'}",
        f"- Passenger signature: {fm.get('expected_pax_signature') or fm.get('pax_filter') or 'See individual rows'}",
        f"- Best Balance formula: price_czk + (total_journey_duration_min / 60) * {vph} CZK/hour",
        (
            f"- Counts: unique={c.get('total_offers', 0)}, duplicates_collapsed={dedup.get('duplicates_collapsed', 0)}, "
            f"cheapest_eligible={c.get('cheapest_eligible', 0)}, fastest_eligible={c.get('fastest_eligible', 0)}, "
            f"best_balance_eligible={c.get('balance_eligible', 0)}, per_passenger_only={c.get('per_passenger_separate', 0)}, "
            f"needs_review={c.get('needs_review', 0)}"
        ),
    ]

    if fm.get("pax_mismatch_excluded"):
        lines.append(f"- Passenger-mismatched rows excluded from scope: {fm['pax_mismatch_excluded']}")

    pref_clean = (user_preferences or "").strip()[:1200]
    lines.append("")
    lines.append("USER PREFERENCES:")
    lines.append(pref_clean if pref_clean else "(None specified — balance total cost, travel duration, stops, and verification quality.)")

    lines.append("")
    lines.append("FX SNAPSHOT USED:")
    for fx_line in _fx_summary_lines(fx_rates):
        lines.append(f"- {fx_line}")

    def add_table(title: str, rows: list[dict[str, Any]], include_score: bool = False) -> None:
        lines.append("")
        lines.append(f"{title} (showing {min(len(rows), max_rows_per_table)} of {len(rows)}):")
        if not rows:
            lines.append("- None eligible.")
            return
        for idx, r in enumerate(rows[:max_rows_per_table], start=1):
            mismatch = f" | AIRPORT MISMATCH: {r.get('airport_mismatch_reason')}" if r.get("airport_mismatch") else ""
            score_txt = f" | Score: {r.get('balance_score_czk')} CZK" if include_score and r.get("balance_score_czk") is not None else ""
            times = _fmt_leg_times(r)
            times_txt = f" | Times: {times}" if times else ""
            lines.append(
                f"{idx}. {_safe_route(r)} | {r.get('departure_date') or '?'} -> {r.get('return_date') or '?'} | "
                f"{_safe_airline(r)} | Stops: {_fmt_stops(r.get('outbound_stops'), r.get('return_stops'))} | "
                f"Orig: {_fmt_price_orig(r)} | CZK: {_fmt_price_czk(r)}{score_txt} | "
                f"Dur: {_fmt_duration_status(r)} | Baggage: {r.get('baggage_info') or 'UNKNOWN'} | "
                f"Quality: {r.get('quality_level') or 'UNVERIFIED'} | Scope: {r.get('price_scope') or 'UNKNOWN'} | "
                f"Source: {r.get('source_name') or '?'} ({r.get('capture_date') or '?'})"
                f"{times_txt}{mismatch}"
            )

    add_table("CHEAPEST (TOTAL_ITINERARY in CZK)", ranking_data.get("cheapest") or [])
    add_table("FASTEST (Verified Total Duration incl. Layovers)", ranking_data.get("fastest") or [])
    add_table("BEST BALANCE", ranking_data.get("best_balance") or [], include_score=True)
    per_pax = ranking_data.get("per_passenger_separate") or []
    lines.append("")
    lines.append(f"PER-PASSENGER OFFERS (SHOWN SEPARATELY — DO NOT MULTIPLY; showing {min(len(per_pax), 5)} of {len(per_pax)}):")
    if not per_pax:
        lines.append("- None.")
    else:
        for idx, r in enumerate(per_pax[:5], start=1):
            times = _fmt_leg_times(r)
            times_txt = f" | Times: {times}" if times else ""
            lines.append(
                f"{idx}. {_safe_route(r)} | {r.get('departure_date') or '?'} -> {r.get('return_date') or '?'} | "
                f"{_safe_airline(r)} | Orig: {_fmt_price_orig(r)} | Dur: {_fmt_duration_status(r)} | "
                f"Source: {r.get('source_name') or '?'} | Quality: {r.get('quality_level') or 'UNVERIFIED'}{times_txt}"
            )

    ex_summary = ranking_data.get("exclusions_summary") or []
    if ex_summary:
        lines.append("")
        lines.append("EXCLUSIONS SUMMARY:")
        for ex in ex_summary[:10]:
            lines.append(
                f"- {ex.get('source_name') or '?'} | {ex.get('route') or '?'} | {ex.get('price_scope') or 'UNKNOWN'} | "
                f"count={ex.get('count', 0)} | {ex.get('reason') or ''}"
            )

    lines.extend(
        [
            "",
            "TASK:",
            "1. Give your top 3 recommendations (best overall, cheapest trustworthy, and best comfort/time tradeoff) referencing exact numbers above.",
            "2. Highlight key caveats and missing information we should verify on the booking page before buying (e.g., return duration, baggage, exact airport, currency).",
            "3. Point out whether any non-eligible / PER_PASSENGER / Needs Review items are worth manually double-checking.",
            "4. Keep the recommendation practical and easy for a non-technical partner/family member to read.",
        ]
    )
    return "\n".join(lines) + "\n"


def _render_html_table_section(
    title: str,
    rows: list[dict[str, Any]],
    include_score: bool = False,
    max_rows: int = 40,
) -> str:
    esc = html.escape
    if not rows:
        return (
            f"<section class='card'><h2>{esc(title)}</h2>"
            "<p class='empty'>No eligible offers.</p></section>"
        )
    shown = rows[:max_rows]
    score_th = "<th>Score (CZK)</th>" if include_score else ""
    body_rows = []
    for r in shown:
        route = esc(_safe_route(r))
        dates = esc(f"{r.get('departure_date') or '?'} → {r.get('return_date') or '?'}")
        airline = esc(_safe_airline(r))
        pax = esc(str(r.get("passenger_signature") or "?"))
        stops = esc(_fmt_stops(r.get("outbound_stops"), r.get("return_stops")))
        orig = esc(_fmt_price_orig(r))
        czk = esc(_fmt_price_czk(r))
        dur = esc(_fmt_duration_status(r))
        q_raw = str(r.get("quality_level") or "UNVERIFIED").upper()
        q_cls = "q-ok" if q_raw == "VERIFIED" else ("q-mid" if q_raw == "PARTIALLY_VERIFIED" else "q-warn")
        scope = esc(str(r.get("price_scope") or "UNKNOWN"))
        src = esc(f"{r.get('source_name') or '?'} · {r.get('capture_date') or '?'}")
        bag = esc(str(r.get("baggage_info") or "UNKNOWN"))
        mismatch_html = (
            f"<div class='warn-tag'>AIRPORT MISMATCH: {esc(str(r.get('airport_mismatch_reason') or ''))}</div>"
            if r.get("airport_mismatch")
            else ""
        )
        safe_url = validate_https_url(r.get("source_url")) if r.get("source_url") else None
        link_html = (
            f"<a href='{esc(safe_url, quote=True)}' target='_blank' rel='noopener noreferrer'>Open</a>"
            if safe_url
            else "<span class='muted'>—</span>"
        )
        score_td = (
            f"<td class='num'>{esc(str(r.get('balance_score_czk') if r.get('balance_score_czk') is not None else '—'))}</td>"
            if include_score
            else ""
        )
        times_str = _fmt_leg_times(r)
        times_html = f"<div class='sub'>{esc(times_str)}</div>" if times_str else ""
        body_rows.append(
            "<tr>"
            f"<td><strong>{route}</strong><div class='sub'>{dates}</div>{mismatch_html}</td>"
            f"<td>{airline}{times_html}<div class='sub'>Stops: {stops} · Bag: {bag}</div></td>"
            f"<td>{pax}</td>"
            f"<td class='num'>{orig}</td>"
            f"<td class='num'><strong>{czk}</strong></td>"
            f"<td>{dur}</td>"
            f"<td><span class='badge {q_cls}'>{esc(q_raw)}</span><div class='sub'>{scope}</div></td>"
            f"<td>{src}</td>"
            f"{score_td}"
            f"<td>{link_html}</td>"
            "</tr>"
        )
    more_note = (
        f"<p class='sub'>Showing top {len(shown)} of {len(rows)} rows.</p>"
        if len(rows) > len(shown)
        else ""
    )
    return (
        f"<section class='card'><h2>{esc(title)}</h2>"
        "<div class='table-wrap'><table><thead><tr>"
        "<th>Route / Dates</th><th>Airline / Stops</th><th>Pax</th><th>Original</th>"
        f"<th>CZK</th><th>Duration</th><th>Quality / Scope</th><th>Source</th>{score_th}<th>Link</th>"
        "</tr></thead><tbody>"
        + "".join(body_rows)
        + "</tbody></table></div>"
        + more_note
        + "</section>"
    )


def build_shareable_html_report(
    ranking_data: dict[str, Any],
    fx_rates: list[dict[str, Any]],
    user_note: Optional[str] = None,
) -> str:
    """Generate a self-contained, read-only, mobile-friendly HTML summary file for sharing."""
    esc = html.escape
    fm = ranking_data.get("filter_meta") or {}
    c = ranking_data.get("summary_counts") or {}
    dedup = ranking_data.get("dedup_summary") or {}
    vph = ranking_data.get("value_per_hour_czk", 400)
    generated = utc_now_iso()
    scope_label = str(fm.get("search_label") or "Selected search")

    kpis = [
        ("Unique Offers", c.get("total_offers", 0)),
        ("Duplicates Collapsed", dedup.get("duplicates_collapsed", 0)),
        ("Cheapest Eligible", c.get("cheapest_eligible", 0)),
        ("Fastest Eligible", c.get("fastest_eligible", 0)),
        ("Best Balance", c.get("balance_eligible", 0)),
        ("Per-Passenger Only", c.get("per_passenger_separate", 0)),
        ("Needs Review", c.get("needs_review", 0)),
    ]
    kpi_html = "".join(
        f"<div class='kpi'><span>{esc(label)}</span><strong>{esc(str(val))}</strong></div>"
        for label, val in kpis
    )
    note_clean = (user_note or "").strip()[:1000]
    note_html = (
        f"<section class='card note-box'><strong>Note:</strong> {esc(note_clean)}</section>"
        if note_clean
        else ""
    )
    fx_html = "".join(f"<li>{esc(line)}</li>" for line in _fx_summary_lines(fx_rates))

    ex_rows = ranking_data.get("exclusions_summary") or []
    if ex_rows:
        ex_body = "".join(
            f"<tr><td>{esc(str(x.get('source_name') or '?'))}</td>"
            f"<td>{esc(str(x.get('route') or '?'))}</td>"
            f"<td>{esc(str(x.get('price_scope') or 'UNKNOWN'))}</td>"
            f"<td>{esc(str(x.get('reason') or ''))}</td>"
            f"<td class='num'>{esc(str(x.get('count', 0)))}</td></tr>"
            for x in ex_rows
        )
        ex_html = (
            "<section class='card'><h2>Exclusions Explained</h2>"
            "<div class='table-wrap'><table><thead><tr>"
            "<th>Source</th><th>Route</th><th>Scope</th><th>Reason</th><th>Count</th>"
            f"</tr></thead><tbody>{ex_body}</tbody></table></div></section>"
        )
    else:
        ex_html = "<section class='card'><h2>Exclusions Explained</h2><p class='empty'>No excluded offers.</p></section>"

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Flight Scout Report — {esc(scope_label)}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 0; background: #f4f6f9; color: #0f172a; line-height: 1.4; }}
  .wrap {{ max-width: 1180px; margin: 0 auto; padding: 16px; }}
  .header {{ background: #0f172a; color: #fff; border-radius: 12px; padding: 18px 20px; margin-bottom: 14px; }}
  .header h1 {{ margin: 0 0 6px; font-size: 1.35rem; }}
  .header p {{ margin: 2px 0; font-size: 0.88rem; color: #cbd5e1; }}
  .card {{ background: #fff; border: 1px solid #dbe2ea; border-radius: 10px; padding: 14px 16px; margin-bottom: 14px; }}
  .card h2 {{ margin: 0 0 10px; font-size: 1.05rem; }}
  .note-box {{ background: #eff6ff; border-color: #bfdbfe; color: #1e3a8a; font-size: 0.9rem; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(125px, 1fr)); gap: 8px; margin-top: 12px; }}
  .kpi {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 9px 10px; }}
  .kpi span {{ display: block; font-size: 0.72rem; color: #64748b; text-transform: uppercase; letter-spacing: 0.03em; }}
  .kpi strong {{ font-size: 1.25rem; color: #0f172a; }}
  .table-wrap {{ overflow-x: auto; -webkit-overflow-scrolling: touch; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.84rem; }}
  th, td {{ border-bottom: 1px solid #e5e7eb; padding: 8px 6px; text-align: left; vertical-align: top; }}
  th {{ background: #f8fafc; font-weight: 600; color: #334155; white-space: nowrap; }}
  td.num, th.num {{ text-align: right; white-space: nowrap; }}
  .sub {{ font-size: 0.75rem; color: #64748b; margin-top: 2px; }}
  .muted {{ color: #94a3b8; }}
  .empty {{ margin: 0; color: #64748b; font-size: 0.88rem; }}
  .badge {{ display: inline-block; padding: 2px 7px; border-radius: 6px; font-size: 0.72rem; font-weight: 700; }}
  .q-ok {{ background: #dcfce7; color: #166534; }}
  .q-mid {{ background: #e0f2fe; color: #075985; }}
  .q-warn {{ background: #fef3c7; color: #92400e; }}
  .warn-tag {{ display: inline-block; margin-top: 3px; font-size: 0.72rem; font-weight: 700; color: #991b1b; background: #fee2e2; padding: 2px 6px; border-radius: 4px; }}
  .fx-list {{ margin: 6px 0 0; padding-left: 18px; font-size: 0.82rem; color: #334155; }}
  a {{ color: #1d4ed8; font-weight: 600; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  footer {{ font-size: 0.78rem; color: #64748b; text-align: center; padding: 12px 0 24px; }}
  @media print {{ body {{ background: #fff; }} .header {{ background: #fff; color: #000; border: 1px solid #999; }} .header p {{ color: #333; }} .card {{ break-inside: auto; }} .card h2 {{ break-after: avoid; }} tr {{ break-inside: avoid; }} }}
</style>
</head>
<body>
<div class="wrap">
  <header class="header">
    <h1>Flight Scout — Shareable Flight Comparison</h1>
    <p><strong>Scope:</strong> {esc(scope_label)} · <strong>CZK/hour:</strong> {esc(str(vph))}</p>
    <p>Snapshot generated: {esc(generated)} · Flight Scout v{esc(APP_VERSION)} · Read-only offline export</p>
  </header>
  {note_html}
  <section class="card">
    <h2>Summary</h2>
    <div class="kpis">{kpi_html}</div>
    <p class="sub">Always re-check live price, baggage rules, currency, and exact airport on the airline or booking page before purchasing. PER_PASSENGER prices are never multiplied into family totals.</p>
  </section>
  {_render_html_table_section("Cheapest (TOTAL_ITINERARY in CZK)", ranking_data.get("cheapest") or [])}
  {_render_html_table_section("Fastest (Verified Total Duration incl. Layovers)", ranking_data.get("fastest") or [])}
  {_render_html_table_section("Best Balance", ranking_data.get("best_balance") or [], include_score=True)}
  {_render_html_table_section("Per-Passenger Offers (Shown Separately)", ranking_data.get("per_passenger_separate") or [])}
  {ex_html}
  <section class="card">
    <h2>FX Snapshot Used</h2>
    <ul class="fx-list">{fx_html}</ul>
  </section>
  <footer>Generated locally by Flight Scout v{esc(APP_VERSION)} — no tracking scripts, no external assets.</footer>
</div>
</body>
</html>
"""
