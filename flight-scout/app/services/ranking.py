"""Strict scope-safe ranking engine for Cheapest, Fastest, and Best Balance.

Rules:
- Cheapest: lowest verified TOTAL_ITINERARY price in CZK.
- Fastest: shortest verified total journey duration (outbound + return incl. layovers).
- Best Balance: score = price_czk + (duration_hours * value_per_hour) — ONLY when
  both TOTAL_ITINERARY price_czk and verified total_journey_duration_min exist.
- UNKNOWN price_scope rows are strictly excluded from Cheapest & Best Balance.
- PER_PASSENGER rows are surfaced separately with explicit scope labels; NEVER
  multiplied or fabricated into family totals.
- Deduplication applies ONLY to ranking views (raw SQLite history is preserved).
  Only records representing the same flight are collapsed; distinct flights on
  the same route/date remain separate. Winner selection prioritizes data quality
  and completeness first, then recency (imported_at).
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from app.models import FlightOffer, MatchType, PriceScope, VerificationStatus
from app.services.matching import compare_two_offers

_TIME_TOKEN_RE = re.compile(
    r"(?i)\b(\d{1,2}:\d{2}\s*(?:AM|PM)?)(?:\s*[–—-]\s*(\d{1,2}:\d{2}\s*(?:AM|PM)?(?:\s*\+\d)?))?"
)


def _norm_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).lower()


def _extract_leg_times(raw_excerpt: str | None) -> tuple[str, ...]:
    if not raw_excerpt:
        return ()
    tokens: list[str] = []
    for m in _TIME_TOKEN_RE.finditer(raw_excerpt):
        t1 = re.sub(r"\s+", " ", m.group(1).strip().upper())
        t2 = re.sub(r"\s+", " ", m.group(2).strip().upper()) if m.group(2) else ""
        tok = f"{t1}-{t2}" if t2 else t1
        if tok not in tokens:
            tokens.append(tok)
    return tuple(tokens[:4])


def _parse_iso_dt(ts: str | None) -> datetime | None:
    if not ts:
        return None
    raw = ts.strip()
    if len(raw) < 10:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _extract_display_leg_times(o: FlightOffer) -> tuple[str | None, str | None]:
    """Extract non-fabricated outbound/return display times from raw_excerpt.

    CRITICAL 2-leg safety rule: never assign a single extracted time token to
    Return unless 2-leg context is explicitly verified.
    """
    tokens = _extract_leg_times(o.raw_excerpt)
    if not tokens:
        return None, None
    has_return_leg_context = bool(
        (o.return_duration_min is not None and o.return_duration_min > 0)
        or (o.return_stops is not None)
        or (o.return_airline and o.return_airline.strip().lower() not in ("", "unknown"))
    )
    if not has_return_leg_context and o.raw_excerpt:
        route_hits = re.findall(r"\b[A-Z]{3}\s*(?:[-–—→]|->)\s*[A-Z]{3}\b", o.raw_excerpt)
        if len(route_hits) >= 2:
            has_return_leg_context = True

    if len(tokens) >= 2 and has_return_leg_context:
        return tokens[0], tokens[1]
    if len(tokens) == 1:
        has_outbound_context = bool(
            (o.outbound_duration_min is not None and o.outbound_duration_min > 0)
            or (o.outbound_stops is not None)
            or (o.outbound_airline and o.outbound_airline.strip().lower() not in ("", "unknown"))
        )
        if has_outbound_context or not has_return_leg_context:
            return tokens[0], None
        return None, None
    return tokens[0], None


def _duration_status(o: FlightOffer) -> str:
    has_out = o.outbound_duration_min is not None and o.outbound_duration_min > 0
    has_ret = o.return_duration_min is not None and o.return_duration_min > 0
    has_total = o.total_journey_duration_min is not None and o.total_journey_duration_min > 0
    if has_out and has_ret and has_total:
        return "BOTH_LEGS"
    if has_out and not has_ret:
        return "OUTBOUND_ONLY"
    if has_ret and not has_out:
        return "RETURN_ONLY"
    if has_total and not has_out and not has_ret:
        return "TOTAL_ONLY"
    return "UNAVAILABLE"


def _offer_quality_key(o: FlightOffer) -> tuple[Any, ...]:
    """Higher tuple wins: (1) verification/completeness/quality, (2) recency."""
    return (
        1 if o.verification_status == VerificationStatus.REAL_CAPTURE_VERIFIED.value else 0,
        1 if o.quality_level == "VERIFIED" else 0,
        1 if not o.needs_review else 0,
        1 if o.price_scope != PriceScope.UNKNOWN.value else 0,
        1 if o.price_czk is not None else 0,
        1 if (o.outbound_duration_min is not None and o.outbound_duration_min > 0 and o.return_duration_min is not None and o.return_duration_min > 0) else 0,
        1 if (o.total_journey_duration_min is not None and o.total_journey_duration_min > 0) else 0,
        1 if o.outbound_airline and o.outbound_airline != "Unknown" else 0,
        1 if o.return_airline and o.return_airline != "Unknown" else 0,
        1 if o.outbound_stops is not None else 0,
        1 if o.return_stops is not None else 0,
        1 if o.baggage_info and o.baggage_info != "UNKNOWN" else 0,
        len(o.outbound_flight_numbers or []) + len(o.return_flight_numbers or []),
        -len(o.uncertain_fields or []),
        1 if o.source_url else 0,
        o.imported_at or "",
        o.capture_date or "",
        o.offer_id or "",
    )


def _base_flight_key(o: FlightOffer) -> tuple[Any, ...]:
    return (
        _norm_text(o.source_name),
        (o.origin_actual or "").upper(),
        (o.destination_actual or "").upper(),
        o.departure_date or "",
        o.return_date or "",
        _norm_text(o.outbound_airline),
        o.price_scope,
        (o.currency_original or "").upper(),
        str(o.price_original) if o.price_original is not None else "",
        (o.passenger_signature or "").strip(),
        bool(o.airport_mismatch),
    )


def _compatible_same_flight(a: FlightOffer, b: FlightOffer) -> bool:
    """Return True only when two offers sharing _base_flight_key represent the same flight.

    If both specify a flight attribute and the values differ (flight numbers, leg times,
    durations, stops, or return airline), treat them as DISTINCT flights. If one is
    missing/Unknown while the other is populated, they can collapse keeping the more
    complete record.
    """
    a_ret = _norm_text(a.return_airline)
    b_ret = _norm_text(b.return_airline)
    if a_ret and a_ret != "unknown" and b_ret and b_ret != "unknown" and a_ret != b_ret:
        return False

    a_out_fn = tuple(sorted(x.upper() for x in (a.outbound_flight_numbers or [])))
    b_out_fn = tuple(sorted(x.upper() for x in (b.outbound_flight_numbers or [])))
    if a_out_fn and b_out_fn and a_out_fn != b_out_fn:
        return False

    a_ret_fn = tuple(sorted(x.upper() for x in (a.return_flight_numbers or [])))
    b_ret_fn = tuple(sorted(x.upper() for x in (b.return_flight_numbers or [])))
    if a_ret_fn and b_ret_fn and a_ret_fn != b_ret_fn:
        return False

    a_times = _extract_leg_times(a.raw_excerpt)
    b_times = _extract_leg_times(b.raw_excerpt)
    if a_times and b_times and a_times != b_times:
        return False

    # Never collapse two offers with different original or converted CZK prices.
    if a.price_original is not None and b.price_original is not None and a.price_original != b.price_original:
        return False
    if a.price_czk is not None and b.price_czk is not None and a.price_czk != b.price_czk:
        return False
    if a.price_original is None and b.price_original is None and (a.price_czk is None) != (b.price_czk is None):
        return False

    for attr in ("outbound_duration_min", "return_duration_min", "total_journey_duration_min", "outbound_stops", "return_stops"):
        va = getattr(a, attr)
        vb = getattr(b, attr)
        if va is not None and vb is not None and va != vb:
            return False

    return True


def _build_search_label_map(searches: list[dict[str, Any]]) -> dict[str, str]:
    labels: dict[str, str] = {}
    for s in searches:
        sid = str(s.get("search_id") or "")
        if not sid:
            continue
        pax_sig = (s.get("passengers") or {}).get("signature", "Unknown")
        dests = ",".join(s.get("destinations") or [])
        labels[sid] = (
            f"{s.get('origin', '?')} → {dests} "
            f"({s.get('window_start', '?')} – {s.get('window_end', '?')}, {pax_sig})"
        )
    return labels


def _find_historical_comparison(
    offer: FlightOffer,
    all_offers: list[FlightOffer],
    search_labels: dict[str, str],
) -> dict[str, Any]:
    """Compare offer against earlier strictly comparable snapshots.

    Returns an explicit NO_HISTORY payload ('No comparable price history') when
    no comparable earlier snapshot exists. Enforces Auto-Run session isolation
    (with conservative legacy same-search_id 6h/same-UTC-date guard), matching
    provider, exact route without airport mismatch, passengers, dates, stops,
    airlines, flight numbers, leg times/duration tolerance, and price scope.
    """
    no_history = {
        "has_history": False,
        "status": "NO_HISTORY",
        "match_type": None,
        "previous_offer_id": None,
        "previous_search_id": None,
        "previous_search_label": None,
        "previous_capture_date": None,
        "previous_imported_at": None,
        "previous_price_czk": None,
        "delta_czk": None,
        "direction": "none",
        "price_change_note": None,
        "note": "No comparable price history",
    }

    curr_cur = (offer.currency_original or "").strip().upper()
    curr_pax = (offer.passenger_signature or "").strip()
    curr_src = _norm_text(offer.source_name)
    if (
        offer.price_czk is None
        or (offer.price_scope or "").strip().upper() == PriceScope.UNKNOWN.value
        or curr_cur in ("", "UNKNOWN")
        or curr_pax.upper() in ("", "UNKNOWN")
        or not offer.origin_actual
        or not offer.destination_actual
        or not offer.departure_date
        or not offer.return_date
        or offer.airport_mismatch
    ):
        return no_history

    curr_ts = offer.imported_at or offer.capture_date or ""
    curr_dt = _parse_iso_dt(curr_ts)
    curr_out_air = _norm_text(offer.outbound_airline)
    curr_ret_air = _norm_text(offer.return_airline)
    curr_out_fn = tuple(sorted(x.upper() for x in (offer.outbound_flight_numbers or [])))
    curr_ret_fn = tuple(sorted(x.upper() for x in (offer.return_flight_numbers or [])))
    curr_times = _extract_leg_times(offer.raw_excerpt)
    candidates: list[tuple[int, int, str, FlightOffer, Any]] = []

    for prev in all_offers:
        if prev.offer_id == offer.offer_id:
            continue
        # Rule 9: Separate import batch & separate Auto-Run session
        if prev.import_batch_id and prev.import_batch_id == offer.import_batch_id:
            continue
        if offer.autorun_run_id and prev.autorun_run_id and prev.autorun_run_id == offer.autorun_run_id:
            continue

        # Rule 1: Matching normalized provider/source
        if _norm_text(prev.source_name) != curr_src:
            continue
        # Rule 2: Neither offer may carry airport_mismatch
        if prev.airport_mismatch:
            continue
        # Rule 8: Valid price, non-Unknown currency, matching non-Unknown price scope
        prev_cur = (prev.currency_original or "").strip().upper()
        if (
            prev.price_czk is None
            or prev_cur in ("", "UNKNOWN")
            or prev.price_scope == PriceScope.UNKNOWN.value
            or prev.price_scope != offer.price_scope
        ):
            continue
        # Rule 3: Matching passenger signature
        if (prev.passenger_signature or "").strip() != curr_pax:
            continue
        # Rule 4: Matching departure & return dates
        if (prev.departure_date or "") != (offer.departure_date or "") or (prev.return_date or "") != (offer.return_date or ""):
            continue

        prev_ts = prev.imported_at or prev.capture_date or ""
        if not prev_ts or prev_ts >= curr_ts:
            continue
        if prev.capture_date and offer.capture_date and prev_ts[:10] == curr_ts[:10] and prev_ts == curr_ts:
            continue

        # Conservative legacy fallback when either record lacks autorun_run_id:
        # block same-search_id comparisons within 6 hours or on the same UTC date.
        if (not offer.autorun_run_id or not prev.autorun_run_id) and offer.search_id and prev.search_id == offer.search_id:
            prev_dt = _parse_iso_dt(prev_ts)
            if curr_dt is not None and prev_dt is not None:
                if abs((curr_dt - prev_dt).total_seconds()) <= 6 * 3600:
                    continue
            if not prev_ts[:10] or not curr_ts[:10] or prev_ts[:10] == curr_ts[:10]:
                continue

        # Rule 5: Compatible outbound & return stops (block conflict AND block int vs None)
        if offer.outbound_stops != prev.outbound_stops:
            continue
        if offer.return_stops != prev.return_stops:
            continue

        # Rule 6: Compatible airlines & flight numbers
        prev_out_air = _norm_text(prev.outbound_airline)
        if curr_out_air and curr_out_air != "unknown" and prev_out_air and prev_out_air != "unknown" and curr_out_air != prev_out_air:
            continue
        prev_ret_air = _norm_text(prev.return_airline)
        if curr_ret_air and curr_ret_air != "unknown" and prev_ret_air and prev_ret_air != "unknown" and curr_ret_air != prev_ret_air:
            continue
        prev_out_fn = tuple(sorted(x.upper() for x in (prev.outbound_flight_numbers or [])))
        if curr_out_fn and prev_out_fn and curr_out_fn != prev_out_fn:
            continue
        prev_ret_fn = tuple(sorted(x.upper() for x in (prev.return_flight_numbers or [])))
        if curr_ret_fn and prev_ret_fn and curr_ret_fn != prev_ret_fn:
            continue

        # Rule 7: Compatible leg times & total journey duration within 60 minutes
        prev_times = _extract_leg_times(prev.raw_excerpt)
        if curr_times and prev_times and curr_times != prev_times:
            continue
        if (
            offer.total_journey_duration_min is not None
            and prev.total_journey_duration_min is not None
            and abs(offer.total_journey_duration_min - prev.total_journey_duration_min) > 60
        ):
            continue

        mr = compare_two_offers(offer, prev)
        if mr.match_type not in (MatchType.EXACT.value, MatchType.APPROXIMATE.value):
            continue

        same_air_rank = 0 if (curr_out_air and prev_out_air and curr_out_air == prev_out_air) else 1
        exact_rank = 0 if mr.match_type == MatchType.EXACT.value else 1
        candidates.append((exact_rank, same_air_rank, prev_ts, prev, mr))

    if not candidates:
        return no_history

    # Prefer EXACT match, same airline, and most recent earlier snapshot
    candidates.sort(key=lambda item: item[2], reverse=True)
    candidates.sort(key=lambda item: (item[0], item[1]))
    _, _, _, best_prev, best_mr = candidates[0]

    delta_czk = round(float(offer.price_czk) - float(best_prev.price_czk), 2)
    direction = "down" if delta_czk < 0 else ("up" if delta_czk > 0 else "same")
    prev_date = (best_prev.capture_date or (best_prev.imported_at or "")[:10] or "earlier")
    prev_label = search_labels.get(best_prev.search_id or "", best_prev.search_id or "Earlier search")
    if delta_czk == 0:
        note = f"Unchanged vs {prev_date}"
    else:
        sign = "+" if delta_czk > 0 else ""
        note = f"{sign}{round(delta_czk)} CZK vs {prev_date}"

    return {
        "has_history": True,
        "status": "AVAILABLE",
        "match_type": best_mr.match_type,
        "previous_offer_id": best_prev.offer_id,
        "previous_search_id": best_prev.search_id,
        "previous_search_label": prev_label,
        "previous_capture_date": best_prev.capture_date,
        "previous_imported_at": best_prev.imported_at,
        "previous_price_czk": float(best_prev.price_czk),
        "delta_czk": delta_czk,
        "direction": direction,
        "price_change_note": best_mr.price_change_note,
        "note": note,
    }


def _enrich_ranked_result(
    result: dict[str, Any],
    offer_by_id: dict[str, FlightOffer],
    all_offers: list[FlightOffer],
    search_labels: dict[str, str],
) -> None:
    history_cache: dict[str, dict[str, Any]] = {}
    for bucket_key in ("cheapest", "fastest", "best_balance", "per_passenger_separate"):
        for row in result.get(bucket_key) or []:
            oid = str(row.get("offer_id") or "")
            sid = str(row.get("search_id") or "")
            row["search_label"] = search_labels.get(sid, sid or "Manual Import")
            if oid not in history_cache:
                offer_obj = offer_by_id.get(oid)
                history_cache[oid] = (
                    _find_historical_comparison(offer_obj, all_offers, search_labels)
                    if offer_obj is not None
                    else {
                        "has_history": False,
                        "status": "NO_HISTORY",
                        "match_type": None,
                        "previous_price_czk": None,
                        "previous_capture_date": None,
                        "delta_czk": None,
                        "direction": "none",
                        "note": "No comparable price history",
                    }
                )
            row["price_history"] = history_cache[oid]


def isolate_and_rank_for_search(
    searches: list[dict[str, Any]],
    all_offers: list[FlightOffer],
    search_id: str | None = None,
    value_per_hour_czk: float = 400.0,
    route: str | None = None,
    source: str | None = None,
    pax_signature: str | None = None,
    include_all: bool = False,
    destination: str | None = None,
) -> dict[str, Any]:
    """Select active search or cross-search destination, isolate pax, filter, and rank."""
    search_labels = _build_search_label_map(searches)
    available_searches = [
        {
            "search_id": s["search_id"],
            "origin": s["origin"],
            "destinations": s.get("destinations") or [],
            "window_start": s.get("window_start"),
            "window_end": s.get("window_end"),
            "target_stay_days": s.get("target_stay_days"),
            "passenger_signature": (s.get("passengers") or {}).get("signature", "Unknown"),
            "created_at": s.get("created_at"),
            "label": search_labels.get(s["search_id"], s["search_id"]),
        }
        for s in searches
    ]

    dest_clean = (destination or "").strip().upper()
    requested_all = bool(include_all or (search_id == "__ALL__"))
    explicit_search_id = search_id.strip() if (search_id and search_id.strip() and search_id != "__ALL__") else None
    effective_search_id: str | None = None
    expected_pax_signature: str | None = None
    search_label = "All Saved Searches (Mixed Pax/Dates)"

    if not requested_all:
        if explicit_search_id:
            effective_search_id = explicit_search_id
        elif dest_clean:
            # Cross-search destination view: keep strict pax isolation!
            effective_search_id = None
        elif searches:
            effective_search_id = searches[0]["search_id"]

    if effective_search_id:
        selected = next((s for s in searches if s["search_id"] == effective_search_id), None)
        if selected is None:
            raise KeyError(f"Search '{effective_search_id}' not found.")
        expected_pax_signature = (selected.get("passengers") or {}).get("signature")
        search_label = search_labels.get(effective_search_id, effective_search_id)
        base_offers = [o for o in all_offers if o.search_id == effective_search_id]
    elif dest_clean and not requested_all:
        base_offers = [
            o for o in all_offers
            if (o.destination_actual or "").upper() == dest_clean
            or (o.destination_requested or "").upper() == dest_clean
        ]
        if pax_signature and pax_signature.strip():
            expected_pax_signature = pax_signature.strip()
        else:
            matching_search = next(
                (s for s in searches if dest_clean in [str(d).upper() for d in (s.get("destinations") or [])]),
                None,
            )
            if matching_search:
                expected_pax_signature = (matching_search.get("passengers") or {}).get("signature")
            elif searches:
                expected_pax_signature = (searches[0].get("passengers") or {}).get("signature")
            else:
                first_known_pax = next(
                    (o.passenger_signature for o in base_offers if o.passenger_signature and o.passenger_signature != "Unknown"),
                    None,
                )
                expected_pax_signature = first_known_pax
        search_label = (
            f"Destination: {dest_clean} (Across Saved Searches, Pax: {expected_pax_signature or 'Unknown'})"
        )
    else:
        base_offers = list(all_offers)

    pax_mismatch_excluded = 0
    isolated_offers: list[FlightOffer] = []
    enforce_pax = bool(expected_pax_signature and (effective_search_id or (dest_clean and not requested_all)))
    for o in base_offers:
        if enforce_pax and expected_pax_signature:
            if (o.passenger_signature or "").strip() != expected_pax_signature.strip():
                pax_mismatch_excluded += 1
                continue
        isolated_offers.append(o)

    available_destinations = sorted(
        {
            d.upper()
            for o in all_offers
            for d in (o.destination_actual, o.destination_requested)
            if d and len(d.strip()) == 3
        }
        | {
            str(d).upper()
            for s in searches
            for d in (s.get("destinations") or [])
            if d and len(str(d).strip()) == 3
        }
    )
    available_routes = sorted(
        {f"{o.origin_actual or '?'} -> {o.destination_actual or '?'}" for o in isolated_offers}
    )
    available_sources = sorted({o.source_name for o in isolated_offers if o.source_name})
    available_pax = sorted({o.passenger_signature for o in base_offers if o.passenger_signature})

    filtered_offers = isolated_offers
    route_clean = (route or "").strip()
    source_clean = (source or "").strip()
    pax_clean = (pax_signature or "").strip()

    if dest_clean and effective_search_id:
        filtered_offers = [
            o for o in filtered_offers
            if (o.destination_actual or "").upper() == dest_clean
            or (o.destination_requested or "").upper() == dest_clean
        ]
    elif dest_clean and requested_all:
        filtered_offers = [
            o for o in filtered_offers
            if (o.destination_actual or "").upper() == dest_clean
            or (o.destination_requested or "").upper() == dest_clean
        ]

    if route_clean:
        filtered_offers = [
            o for o in filtered_offers
            if f"{o.origin_actual or '?'} -> {o.destination_actual or '?'}" == route_clean
        ]
    if source_clean:
        filtered_offers = [o for o in filtered_offers if o.source_name == source_clean]
    if pax_clean and (requested_all or dest_clean):
        filtered_offers = [o for o in filtered_offers if (o.passenger_signature or "").strip() == pax_clean]

    result = rank_offers(filtered_offers, value_per_hour_czk=value_per_hour_czk)
    offer_by_id = {o.offer_id: o for o in filtered_offers}
    _enrich_ranked_result(result, offer_by_id, all_offers, search_labels)

    result["filter_meta"] = {
        "selected_search_id": effective_search_id,
        "include_all": requested_all,
        "search_label": search_label,
        "expected_pax_signature": expected_pax_signature,
        "pax_mismatch_excluded": pax_mismatch_excluded,
        "raw_offers_in_search": len(base_offers),
        "destination_filter": dest_clean or None,
        "route_filter": route_clean or None,
        "source_filter": source_clean or None,
        "pax_filter": pax_clean or None,
        "available_searches": available_searches,
        "available_destinations": available_destinations,
        "available_routes": available_routes,
        "available_sources": available_sources,
        "available_pax_signatures": available_pax,
    }
    return result


def deduplicate_offers(offers: list[FlightOffer]) -> tuple[list[FlightOffer], dict[str, int]]:
    """Collapse duplicate captures of the exact same flight for ranking views.

    Returns (unique_offers, duplicate_counts_by_winner_offer_id).
    Never mutates underlying SQLite history rows.
    """
    if not offers:
        return [], {}

    # Sort best-quality first, then newest first, so each cluster keeps its highest-quality representative.
    ordered = sorted(offers, key=_offer_quality_key, reverse=True)
    buckets: dict[tuple[Any, ...], list[FlightOffer]] = {}
    dup_counts: dict[str, int] = {}
    unique: list[FlightOffer] = []

    for offer in ordered:
        bkey = _base_flight_key(offer)
        group = buckets.setdefault(bkey, [])
        matched_winner: FlightOffer | None = None
        for existing in group:
            if _compatible_same_flight(existing, offer):
                matched_winner = existing
                break
        if matched_winner is not None:
            dup_counts[matched_winner.offer_id] = dup_counts.get(matched_winner.offer_id, 1) + 1
        else:
            group.append(offer)
            unique.append(offer)
            dup_counts[offer.offer_id] = 1

    return unique, dup_counts


def summarize_exclusions(exclusions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group exclusions by (source_name, route, price_scope, reasons_text) with counts."""
    counts: Counter[tuple[str, str, str, str]] = Counter()
    for ex in exclusions:
        reason_text = " ".join(ex.get("reasons") or [])
        key = (
            str(ex.get("source_name") or "Unknown"),
            str(ex.get("route") or "? -> ?"),
            str(ex.get("price_scope") or "UNKNOWN"),
            reason_text,
        )
        counts[key] += 1

    summary = [
        {
            "source_name": src,
            "route": route,
            "price_scope": scope,
            "reason": reason_text,
            "count": cnt,
        }
        for (src, route, scope, reason_text), cnt in counts.items()
    ]
    summary.sort(key=lambda r: (-r["count"], r["source_name"], r["route"], r["price_scope"]))
    return summary


def rank_offers(offers: list[FlightOffer], value_per_hour_czk: float) -> dict[str, Any]:
    unique_offers, dup_counts = deduplicate_offers(offers)
    duplicates_collapsed = len(offers) - len(unique_offers)

    cheapest_eligible: list[dict[str, Any]] = []
    fastest_eligible: list[dict[str, Any]] = []
    balance_eligible: list[dict[str, Any]] = []
    per_passenger_only: list[dict[str, Any]] = []
    excluded_reasons: list[dict[str, Any]] = []

    for o in unique_offers:
        d = o.to_dict()
        d["duplicate_count"] = dup_counts.get(o.offer_id, 1)
        out_time, ret_time = _extract_display_leg_times(o)
        d["duration_status"] = _duration_status(o)
        d["outbound_times_display"] = out_time
        d["return_times_display"] = ret_time
        reasons: list[str] = []

        is_mismatch = bool(o.airport_mismatch)
        scope_upper = (o.price_scope or "").strip().upper()
        is_unverified = (o.quality_level or "").strip().upper() == "UNVERIFIED"
        has_valid_currency = (o.currency_original or "").strip().upper() not in ("", "UNKNOWN")
        has_total_czk = (
            scope_upper == PriceScope.TOTAL_ITINERARY.value
            and o.price_czk is not None
            and not is_mismatch
        )
        cheapest_eligible_ok = (
            has_total_czk
            and has_valid_currency
            and not is_unverified
        )
        has_both_legs = (
            o.outbound_duration_min is not None
            and o.outbound_duration_min > 0
            and o.return_duration_min is not None
            and o.return_duration_min > 0
        )
        has_verified_dur = (
            has_both_legs
            and o.total_journey_duration_min is not None
            and o.total_journey_duration_min > 0
            and o.layover_included != "NO"
            and not is_mismatch
        )
        fastest_eligible_ok = cheapest_eligible_ok and has_verified_dur

        if is_mismatch:
            reasons.append(o.airport_mismatch_reason or "Airport mismatch vs requested destination; excluded from rankings.")

        if scope_upper == PriceScope.PER_PASSENGER.value:
            per_passenger_only.append(d)
            reasons.append("PER_PASSENGER scope excluded from Cheapest/Fastest/Best Balance (family total not fabricated).")
        elif scope_upper == PriceScope.UNKNOWN.value:
            reasons.append("UNKNOWN price_scope excluded from Cheapest/Fastest/Best Balance.")
        elif o.price_czk is None:
            reasons.append("Missing CZK conversion (price or FX rate unavailable).")
        elif not has_valid_currency:
            reasons.append("Missing or unknown currency; excluded from Cheapest/Fastest/Best Balance.")

        if is_unverified and has_total_czk and has_valid_currency:
            reasons.append("UNVERIFIED offer quality excluded from Cheapest/Fastest/Best Balance.")

        if cheapest_eligible_ok:
            cheapest_eligible.append(d)

        if fastest_eligible_ok:
            fastest_eligible.append(d)
        elif not is_mismatch:
            if not has_verified_dur:
                if o.layover_included == "NO":
                    reasons.append("Layover time excluded from duration; excluded from Fastest/Best Balance.")
                elif o.total_journey_duration_min is None or o.total_journey_duration_min <= 0:
                    reasons.append("Total journey duration (incl. layovers) unavailable; excluded from Fastest/Best Balance.")
                else:
                    reasons.append("Both outbound and return leg durations required; single-leg duration excluded from Fastest/Best Balance.")

        if fastest_eligible_ok:
            duration_hours = o.total_journey_duration_min / 60.0  # type: ignore[operator]
            score = round(float(o.price_czk) + (duration_hours * value_per_hour_czk), 2)  # type: ignore[arg-type]
            entry = dict(d)
            entry["balance_score_czk"] = score
            entry["duration_hours"] = round(duration_hours, 2)
            balance_eligible.append(entry)

        if reasons:
            excluded_reasons.append(
                {
                    "offer_id": o.offer_id,
                    "source_name": o.source_name,
                    "route": f"{o.origin_actual or '?'} -> {o.destination_actual or '?'}",
                    "price_scope": o.price_scope,
                    "reasons": reasons,
                }
            )

    cheapest_eligible.sort(key=lambda x: float(x["price_czk"]))
    fastest_eligible.sort(key=lambda x: int(x["total_journey_duration_min"]))
    balance_eligible.sort(key=lambda x: float(x["balance_score_czk"]))
    per_passenger_only.sort(
        key=lambda x: float(x["price_czk"]) if x["price_czk"] is not None else float("inf")
    )

    exclusions_summary = summarize_exclusions(excluded_reasons)

    return {
        "value_per_hour_czk": value_per_hour_czk,
        "cheapest": cheapest_eligible,
        "fastest": fastest_eligible,
        "best_balance": balance_eligible,
        "per_passenger_separate": per_passenger_only,
        "exclusions": excluded_reasons,
        "exclusions_summary": exclusions_summary,
        "dedup_summary": {
            "raw_count": len(offers),
            "unique_count": len(unique_offers),
            "duplicates_collapsed": duplicates_collapsed,
        },
        "summary_counts": {
            "total_offers": len(unique_offers),
            "raw_offers": len(offers),
            "duplicates_collapsed": duplicates_collapsed,
            "cheapest_eligible": len(cheapest_eligible),
            "fastest_eligible": len(fastest_eligible),
            "balance_eligible": len(balance_eligible),
            "per_passenger_separate": len(per_passenger_only),
            "needs_review": sum(1 for o in unique_offers if o.needs_review),
        },
    }

