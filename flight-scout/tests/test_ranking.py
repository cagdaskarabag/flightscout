from __future__ import annotations

import unittest
from decimal import Decimal

from app.models import FlightOffer, PriceScope
from app.services.ranking import rank_offers


def _make_offer(
    offer_id: str,
    price_czk: str | None,
    scope: str,
    duration_min: int | None,
    outbound_duration_min: int | None = None,
    return_duration_min: int | None = None,
    airport_mismatch: bool = False,
) -> FlightOffer:
    out_d = outbound_duration_min if outbound_duration_min is not None else (duration_min // 2 if duration_min else None)
    ret_d = return_duration_min if return_duration_min is not None else ((duration_min - out_d) if (duration_min and out_d) else None)
    return FlightOffer(
        offer_id=offer_id,
        search_id="s1",
        import_batch_id="b1",
        source_name="Google Flights",
        capture_date="2026-12-25",
        input_format="text",
        origin_actual="PRG",
        destination_actual="IST",
        outbound_duration_min=out_d,
        return_duration_min=ret_d,
        price_czk=Decimal(price_czk) if price_czk is not None else None,
        currency_original="CZK",
        quality_level="VERIFIED",
        price_scope=scope,
        total_journey_duration_min=duration_min,
        airport_mismatch=airport_mismatch,
        airport_mismatch_reason="Got SAW instead of IST" if airport_mismatch else None,
    )


class TestRanking(unittest.TestCase):
    def test_scope_isolation_and_balance_formula(self) -> None:
        offers = [
            _make_offer("fast_pricey", "12000", PriceScope.TOTAL_ITINERARY.value, 300),   # 5h -> 12000 + 2000 = 14000
            _make_offer("slow_cheap", "10000", PriceScope.TOTAL_ITINERARY.value, 720),    # 12h -> 10000 + 4800 = 14800
            _make_offer("unknown_scope", "2000", PriceScope.UNKNOWN.value, 240),          # excluded from Cheapest & Balance
            _make_offer("per_pax", "3500", PriceScope.PER_PASSENGER.value, 360),          # separate section only
            _make_offer("no_dur", "9500", PriceScope.TOTAL_ITINERARY.value, None),        # Cheapest only, not Fastest/Balance
        ]
        result = rank_offers(offers, value_per_hour_czk=400.0)

        # Cheapest includes TOTAL_ITINERARY only
        self.assertEqual([o["offer_id"] for o in result["cheapest"]], ["no_dur", "slow_cheap", "fast_pricey"])
        # Fastest requires TOTAL_ITINERARY, valid currency, non-UNVERIFIED quality, and verified both-leg duration
        self.assertEqual([o["offer_id"] for o in result["fastest"]], ["fast_pricey", "slow_cheap"])
        # Best Balance ranks fast_pricey (14000) ahead of slow_cheap (14800)
        self.assertEqual([o["offer_id"] for o in result["best_balance"]], ["fast_pricey", "slow_cheap"])
        self.assertEqual(result["best_balance"][0]["balance_score_czk"], 14000.0)
        self.assertEqual(result["best_balance"][1]["balance_score_czk"], 14800.0)
        # PER_PASSENGER isolated
        self.assertEqual([o["offer_id"] for o in result["per_passenger_separate"]], ["per_pax"])
        # Exclusions explained
        excluded_ids = {e["offer_id"] for e in result["exclusions"]}
        self.assertIn("unknown_scope", excluded_ids)
        self.assertIn("per_pax", excluded_ids)
        self.assertIn("no_dur", excluded_ids)

    def test_fastest_excludes_single_leg_and_airport_mismatch(self) -> None:
        offers = [
            _make_offer("outbound_only", "6000", PriceScope.TOTAL_ITINERARY.value, 180, outbound_duration_min=180, return_duration_min=0),
            _make_offer("saw_mismatch", "5000", PriceScope.TOTAL_ITINERARY.value, 240, airport_mismatch=True),
            _make_offer("valid_rt", "7500", PriceScope.TOTAL_ITINERARY.value, 360, outbound_duration_min=180, return_duration_min=180),
        ]
        result = rank_offers(offers, value_per_hour_czk=400.0)
        # outbound_only allowed in Cheapest, excluded from Fastest/Best Balance
        self.assertEqual([o["offer_id"] for o in result["cheapest"]], ["outbound_only", "valid_rt"])
        self.assertEqual([o["offer_id"] for o in result["fastest"]], ["valid_rt"])
        self.assertEqual([o["offer_id"] for o in result["best_balance"]], ["valid_rt"])
        excluded_ids = {e["offer_id"] for e in result["exclusions"]}
        self.assertIn("outbound_only", excluded_ids)
        self.assertIn("saw_mismatch", excluded_ids)


if __name__ == "__main__":
    unittest.main()
