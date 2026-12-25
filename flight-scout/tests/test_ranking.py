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
) -> FlightOffer:
    return FlightOffer(
        offer_id=offer_id,
        search_id="s1",
        import_batch_id="b1",
        source_name="Google Flights",
        capture_date="2026-12-25",
        input_format="text",
        origin_actual="PRG",
        destination_actual="IST",
        price_czk=Decimal(price_czk) if price_czk is not None else None,
        price_scope=scope,
        total_journey_duration_min=duration_min,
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
        # Fastest excludes missing duration
        self.assertEqual([o["offer_id"] for o in result["fastest"]], ["unknown_scope", "fast_pricey", "per_pax", "slow_cheap"])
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


if __name__ == "__main__":
    unittest.main()
