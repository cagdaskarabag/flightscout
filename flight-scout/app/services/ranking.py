"""Strict scope-safe ranking engine for Cheapest, Fastest, and Best Balance.

Rules:
- Cheapest: lowest verified TOTAL_ITINERARY price in CZK.
- Fastest: shortest verified total journey duration (outbound + return incl. layovers).
- Best Balance: score = price_czk + (duration_hours * value_per_hour) — ONLY when
  both TOTAL_ITINERARY price_czk and verified total_journey_duration_min exist.
- UNKNOWN price_scope rows are strictly excluded from Cheapest & Best Balance.
- PER_PASSENGER rows are surfaced separately with explicit scope labels; NEVER
  multiplied or fabricated into family totals.
"""

from __future__ import annotations

from typing import Any

from app.models import FlightOffer, PriceScope


def rank_offers(offers: list[FlightOffer], value_per_hour_czk: float) -> dict[str, Any]:
    cheapest_eligible: list[dict[str, Any]] = []
    fastest_eligible: list[dict[str, Any]] = []
    balance_eligible: list[dict[str, Any]] = []
    per_passenger_only: list[dict[str, Any]] = []
    excluded_reasons: list[dict[str, Any]] = []

    for o in offers:
        d = o.to_dict()
        reasons: list[str] = []

        has_total_czk = o.price_scope == PriceScope.TOTAL_ITINERARY.value and o.price_czk is not None
        has_verified_dur = o.total_journey_duration_min is not None and o.total_journey_duration_min > 0

        if o.price_scope == PriceScope.PER_PASSENGER.value:
            per_passenger_only.append(d)
            reasons.append("PER_PASSENGER scope excluded from Cheapest/Best Balance (family total not fabricated).")
        elif o.price_scope == PriceScope.UNKNOWN.value:
            reasons.append("UNKNOWN price_scope excluded from Cheapest/Best Balance.")
        elif o.price_czk is None:
            reasons.append("Missing CZK conversion (price or FX rate unavailable).")

        if has_total_czk:
            cheapest_eligible.append(d)

        if has_verified_dur:
            fastest_eligible.append(d)
        else:
            reasons.append("Total journey duration (incl. layovers) unavailable; excluded from Fastest/Best Balance.")

        if has_total_czk and has_verified_dur:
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

    return {
        "value_per_hour_czk": value_per_hour_czk,
        "cheapest": cheapest_eligible,
        "fastest": fastest_eligible,
        "best_balance": balance_eligible,
        "per_passenger_separate": per_passenger_only,
        "exclusions": excluded_reasons,
        "summary_counts": {
            "total_offers": len(offers),
            "cheapest_eligible": len(cheapest_eligible),
            "fastest_eligible": len(fastest_eligible),
            "balance_eligible": len(balance_eligible),
            "per_passenger_separate": len(per_passenger_only),
            "needs_review": sum(1 for o in offers if o.needs_review),
        },
    }
