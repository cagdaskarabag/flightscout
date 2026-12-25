"""Comparable itinerary matcher for import-driven price history snapshots.

Distinguishes EXACT vs. APPROXIMATE vs. NON_COMPARABLE matches and explicitly
explains why an itinerary was not considered an exact or comparable match.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from app.models import FlightOffer, MatchResult, MatchType, PriceScope


def compare_two_offers(new_offer: FlightOffer, prev_offer: FlightOffer) -> MatchResult:
    hard_mismatches: list[str] = []
    soft_diffs: list[str] = []

    # 1. Airports (exact IATA match required for EXACT or APPROXIMATE)
    if (new_offer.origin_actual or "") != (prev_offer.origin_actual or ""):
        hard_mismatches.append(f"Origin differs ({new_offer.origin_actual or '?'} vs {prev_offer.origin_actual or '?'})")
    if (new_offer.destination_actual or "") != (prev_offer.destination_actual or ""):
        hard_mismatches.append(f"Destination differs ({new_offer.destination_actual or '?'} vs {prev_offer.destination_actual or '?'})")

    # 2. Dates (must match for EXACT; same route different dates = NON_COMPARABLE)
    if (new_offer.departure_date or "") != (prev_offer.departure_date or ""):
        hard_mismatches.append(f"Departure date differs ({new_offer.departure_date or '?'} vs {prev_offer.departure_date or '?'})")
    if (new_offer.return_date or "") != (prev_offer.return_date or ""):
        hard_mismatches.append(f"Return date differs ({new_offer.return_date or '?'} vs {prev_offer.return_date or '?'})")

    # 3. Passenger composition (must match whenever known)
    if new_offer.passenger_signature != prev_offer.passenger_signature:
        if "Unknown" in (new_offer.passenger_signature, prev_offer.passenger_signature):
            soft_diffs.append(f"Passenger composition incomplete ({new_offer.passenger_signature} vs {prev_offer.passenger_signature})")
        else:
            hard_mismatches.append(f"Passenger composition differs ({new_offer.passenger_signature} vs {prev_offer.passenger_signature})")

    # 4. Price scope (never compute delta across mixed scopes!)
    if new_offer.price_scope != prev_offer.price_scope or new_offer.price_scope == PriceScope.UNKNOWN.value:
        hard_mismatches.append(f"Price scope incompatible ({new_offer.price_scope} vs {prev_offer.price_scope})")

    if hard_mismatches:
        return MatchResult(
            new_offer_id=new_offer.offer_id,
            previous_offer_id=prev_offer.offer_id,
            match_type=MatchType.NON_COMPARABLE.value,
            previous_price_czk=None,
            new_price_czk=str(new_offer.price_czk) if new_offer.price_czk is not None else None,
            price_delta_czk=None,
            previous_duration_min=prev_offer.total_journey_duration_min,
            new_duration_min=new_offer.total_journey_duration_min,
            duration_delta_min=None,
            previous_captured_at=prev_offer.imported_at,
            reasons=hard_mismatches,
        )

    # Soft/detail checks determining EXACT vs APPROXIMATE
    if (new_offer.outbound_airline or "Unknown").lower() != (prev_offer.outbound_airline or "Unknown").lower():
        soft_diffs.append(f"Outbound airline differs ({new_offer.outbound_airline} vs {prev_offer.outbound_airline})")
    if (new_offer.return_airline or "Unknown").lower() != (prev_offer.return_airline or "Unknown").lower():
        soft_diffs.append(f"Return airline differs ({new_offer.return_airline} vs {prev_offer.return_airline})")
    if new_offer.outbound_flight_numbers and prev_offer.outbound_flight_numbers:
        if sorted(new_offer.outbound_flight_numbers) != sorted(prev_offer.outbound_flight_numbers):
            soft_diffs.append("Outbound flight numbers differ")
    elif new_offer.outbound_flight_numbers != prev_offer.outbound_flight_numbers:
        soft_diffs.append("Outbound flight numbers missing on one snapshot")

    if new_offer.return_flight_numbers and prev_offer.return_flight_numbers:
        if sorted(new_offer.return_flight_numbers) != sorted(prev_offer.return_flight_numbers):
            soft_diffs.append("Return flight numbers differ")
    elif new_offer.return_flight_numbers != prev_offer.return_flight_numbers:
        soft_diffs.append("Return flight numbers missing on one snapshot")

    if new_offer.outbound_stops != prev_offer.outbound_stops:
        soft_diffs.append(f"Outbound stops differ ({new_offer.outbound_stops} vs {prev_offer.outbound_stops})")
    if new_offer.return_stops != prev_offer.return_stops:
        soft_diffs.append(f"Return stops differ ({new_offer.return_stops} vs {prev_offer.return_stops})")
    if new_offer.baggage_info != prev_offer.baggage_info:
        soft_diffs.append(f"Baggage differs ({new_offer.baggage_info} vs {prev_offer.baggage_info})")
    if (new_offer.fare_conditions or "Unknown").lower() != (prev_offer.fare_conditions or "Unknown").lower():
        soft_diffs.append(f"Fare conditions differ ({new_offer.fare_conditions} vs {prev_offer.fare_conditions})")

    # If airlines & flight numbers are both completely Unknown, downgrade to APPROXIMATE
    if new_offer.outbound_airline == "Unknown" and not new_offer.outbound_flight_numbers:
        soft_diffs.append("Insufficient carrier/flight-number metadata for EXACT match")

    price_delta: Optional[str] = None
    if new_offer.price_czk is not None and prev_offer.price_czk is not None:
        price_delta = str((new_offer.price_czk - prev_offer.price_czk).quantize(Decimal("0.01")))

    dur_delta: Optional[int] = None
    if new_offer.total_journey_duration_min is not None and prev_offer.total_journey_duration_min is not None:
        dur_delta = new_offer.total_journey_duration_min - prev_offer.total_journey_duration_min

    match_type = MatchType.EXACT.value if not soft_diffs else MatchType.APPROXIMATE.value
    reasons = ["Exact match on route, dates, airline, flight numbers, stops, passengers, baggage, fare, and scope."] if not soft_diffs else soft_diffs

    return MatchResult(
        new_offer_id=new_offer.offer_id,
        previous_offer_id=prev_offer.offer_id,
        match_type=match_type,
        previous_price_czk=str(prev_offer.price_czk) if prev_offer.price_czk is not None else None,
        new_price_czk=str(new_offer.price_czk) if new_offer.price_czk is not None else None,
        price_delta_czk=price_delta,
        previous_duration_min=prev_offer.total_journey_duration_min,
        new_duration_min=new_offer.total_journey_duration_min,
        duration_delta_min=dur_delta,
        previous_captured_at=prev_offer.imported_at,
        reasons=reasons,
    )


def match_offer_against_history(new_offer: FlightOffer, previous_offers: list[FlightOffer]) -> MatchResult:
    """Select the single best comparison candidate (EXACT preferred over APPROXIMATE over NON_COMPARABLE)."""
    if not previous_offers:
        return MatchResult(
            new_offer_id=new_offer.offer_id,
            previous_offer_id=None,
            match_type=MatchType.NON_COMPARABLE.value,
            previous_price_czk=None,
            new_price_czk=str(new_offer.price_czk) if new_offer.price_czk is not None else None,
            price_delta_czk=None,
            previous_duration_min=None,
            new_duration_min=new_offer.total_journey_duration_min,
            duration_delta_min=None,
            previous_captured_at=None,
            reasons=["No previous snapshots stored in SQLite yet."],
        )

    evaluated = [compare_two_offers(new_offer, prev) for prev in previous_offers]
    exacts = [m for m in evaluated if m.match_type == MatchType.EXACT.value]
    if exacts:
        return exacts[0]
    approx = [m for m in evaluated if m.match_type == MatchType.APPROXIMATE.value]
    if approx:
        # Prefer fewest differences
        approx.sort(key=lambda m: len(m.reasons))
        return approx[0]
    # Return the most informative non-comparable explanation (same destination if any)
    same_dest = [
        m
        for m, prev in zip(evaluated, previous_offers)
        if prev.destination_actual == new_offer.destination_actual
    ]
    return same_dest[0] if same_dest else evaluated[0]
