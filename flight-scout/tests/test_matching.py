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

    def test_fx_only_change_separated_from_ticket_price(self) -> None:
        prev = _offer(
            offer_id="p_eur",
            price_original=Decimal("200.00"),
            currency_original="EUR",
            fx_rate_used=Decimal("24.500000"),
            fx_rate_date="2026-12-20",
            price_czk=Decimal("4900.00"),
        )
        new = _offer(
            offer_id="n_eur",
            price_original=Decimal("200.00"),
            currency_original="EUR",
            fx_rate_used=Decimal("25.000000"),
            fx_rate_date="2026-12-25",
            price_czk=Decimal("5000.00"),
        )
        res = compare_two_offers(new, prev)
        self.assertEqual(res.match_type, MatchType.EXACT.value)
        self.assertEqual(res.currency_original, "EUR")
        self.assertEqual(res.original_price_delta, "0.00")
        self.assertEqual(res.price_delta_czk, "100.00")
        self.assertTrue(res.fx_changed)
        self.assertIn("unchanged", res.price_change_note or "")

    def test_native_and_fx_combined_change_and_czk_identity(self) -> None:
        prev_eur = _offer(
            offer_id="p_eur",
            price_original=Decimal("200.00"),
            currency_original="EUR",
            fx_rate_used=Decimal("24.500000"),
            price_czk=Decimal("4900.00"),
        )
        new_eur = _offer(
            offer_id="n_eur",
            price_original=Decimal("210.00"),
            currency_original="EUR",
            fx_rate_used=Decimal("25.000000"),
            price_czk=Decimal("5250.00"),
        )
        res_eur = compare_two_offers(new_eur, prev_eur)
        self.assertEqual(res_eur.original_price_delta, "10.00")
        self.assertEqual(res_eur.price_delta_czk, "350.00")
        self.assertTrue(res_eur.fx_changed)

        prev_czk = _offer(offer_id="p_czk", price_original=Decimal("10000.00"), currency_original="CZK", price_czk=Decimal("10000.00"))
        new_czk = _offer(offer_id="n_czk", price_original=Decimal("9500.00"), currency_original="CZK", price_czk=Decimal("9500.00"))
        res_czk = compare_two_offers(new_czk, prev_czk)
        self.assertEqual(res_czk.original_price_delta, "-500.00")
        self.assertFalse(res_czk.fx_changed)


if __name__ == "__main__":
    unittest.main()
