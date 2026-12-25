from __future__ import annotations

import unittest
from decimal import Decimal

from app.models import BaggageStatus, FlightOffer, MatchType, PriceScope
from app.services.matching import compare_two_offers, match_offer_against_history


def _offer(**overrides) -> FlightOffer:
    base = dict(
        offer_id="off_new",
        search_id="s1",
        import_batch_id="b1",
        source_name="Google Flights",
        capture_date="2026-12-25",
        input_format="text",
        origin_actual="PRG",
        destination_actual="IST",
        departure_date="2027-03-10",
        return_date="2027-03-17",
        outbound_airline="Turkish Airlines",
        return_airline="Turkish Airlines",
        outbound_flight_numbers=["TK1768"],
        return_flight_numbers=["TK1769"],
        outbound_stops=0,
        return_stops=0,
        total_journey_duration_min=335,
        baggage_info=BaggageStatus.CHECKED_INCLUDED.value,
        fare_conditions="Refundable",
        passenger_signature="A2|C0[none]|IL0|IS0",
        price_czk=Decimal("18450.50"),
        price_scope=PriceScope.TOTAL_ITINERARY.value,
        imported_at="2026-12-25T10:00:00+00:00",
    )
    base.update(overrides)
    return FlightOffer(**base)


class TestMatching(unittest.TestCase):
    def test_exact_match_computes_decimal_delta(self) -> None:
        prev = _offer(offer_id="off_prev", price_czk=Decimal("19000.00"))
        new = _offer(offer_id="off_new", price_czk=Decimal("18450.50"), total_journey_duration_min=325)
        res = compare_two_offers(new, prev)
        self.assertEqual(res.match_type, MatchType.EXACT.value)
        self.assertEqual(res.price_delta_czk, "-549.50")
        self.assertEqual(res.duration_delta_min, -10)

    def test_approximate_match_explains_baggage_diff(self) -> None:
        prev = _offer(offer_id="off_prev", baggage_info=BaggageStatus.CHECKED_INCLUDED.value)
        new = _offer(offer_id="off_new", baggage_info=BaggageStatus.CABIN_ONLY.value)
        res = compare_two_offers(new, prev)
        self.assertEqual(res.match_type, MatchType.APPROXIMATE.value)
        self.assertTrue(any("Baggage differs" in r for r in res.reasons))

    def test_non_comparable_on_mixed_scope_or_airport_mismatch(self) -> None:
        prev = _offer(offer_id="off_prev", destination_actual="IST", price_scope=PriceScope.TOTAL_ITINERARY.value)
        new_scope = _offer(offer_id="off_scope", destination_actual="IST", price_scope=PriceScope.PER_PASSENGER.value)
        res_scope = compare_two_offers(new_scope, prev)
        self.assertEqual(res_scope.match_type, MatchType.NON_COMPARABLE.value)
        self.assertIsNone(res_scope.price_delta_czk)

        new_airport = _offer(offer_id="off_saw", destination_actual="SAW")
        res_airport = compare_two_offers(new_airport, prev)
        self.assertEqual(res_airport.match_type, MatchType.NON_COMPARABLE.value)
        self.assertTrue(any("Destination differs" in r for r in res_airport.reasons))

    def test_match_prefers_exact_over_approximate(self) -> None:
        approx = _offer(offer_id="p_approx", baggage_info=BaggageStatus.CABIN_ONLY.value)
        exact = _offer(offer_id="p_exact", price_czk=Decimal("18000.00"))
        new = _offer(offer_id="new")
        chosen = match_offer_against_history(new, [approx, exact])
        self.assertEqual(chosen.previous_offer_id, "p_exact")
        self.assertEqual(chosen.match_type, MatchType.EXACT.value)


if __name__ == "__main__":
    unittest.main()
