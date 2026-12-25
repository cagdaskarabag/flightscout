from __future__ import annotations

import unittest
from datetime import date

from app.models import PassengerComposition
from app.services.deeplinks import (
    build_source_link,
    compute_theoretical_date_pairs,
    generate_prioritized_batches,
)
from app.utils.security import validate_https_url


class TestDeepLinks(unittest.TestCase):
    def test_theoretical_combinations_math(self) -> None:
        # 5 departure days x stay tolerance ±1 around 7 (6, 7, 8 = 3 stays) = 15 pairs
        pairs = compute_theoretical_date_pairs(
            date(2027, 4, 1), date(2027, 4, 5), target_stay_days=7, stay_tolerance_days=1
        )
        self.assertEqual(len(pairs), 15)
        self.assertEqual(pairs[0][2], 6)
        self.assertEqual(pairs[-1][2], 8)

    def test_prioritized_batches_honest_coverage(self) -> None:
        pax = PassengerComposition(adults=2, child_ages=(6, 9), infants_lap=1, infants_seat=0)
        theoretical, represented, batches = generate_prioritized_batches(
            origin="PRG",
            destinations=["IST", "BCN"],
            window_start=date(2027, 5, 1),
            window_end=date(2027, 5, 30),  # 30 days
            target_stay_days=7,
            stay_tolerance_days=2,  # 5 stay lengths -> 30 * 5 * 2 = 300 theoretical
            pax=pax,
            sources=("Google Flights", "Skyscanner", "KAYAK"),
            batch_size=5,
        )
        self.assertEqual(theoretical, 300)
        self.assertGreater(represented, 0)
        self.assertLess(represented, theoretical)
        self.assertGreater(len(batches), 0)
        self.assertEqual(batches[0].priority_tier, "ANCHOR")

        for batch in batches:
            self.assertLessEqual(len(batch.links), 5)
            for item in batch.links:
                self.assertIsNotNone(validate_https_url(item.url))
                self.assertTrue(item.url.startswith("https://"))
                self.assertEqual(item.covered_combinations, 1)
                self.assertEqual(item.omitted_combinations, theoretical - 1)
                self.assertTrue(item.unsupported_params)
                self.assertTrue(item.caveat)

    def test_source_specific_unsupported_params_disclosed(self) -> None:
        pax = PassengerComposition(adults=2, child_ages=(5,), infants_lap=1, infants_seat=1)
        g_url, g_sup, g_unsup, _ = build_source_link(
            "Google Flights", "PRG", "FCO", date(2027, 6, 1), date(2027, 6, 8), pax
        )
        self.assertIn("google.com/travel/flights", g_url)
        self.assertIn("departure_date", g_sup)
        self.assertTrue(any("child_ages" in u for u in g_unsup))

        s_url, s_sup, s_unsup, _ = build_source_link(
            "Skyscanner", "PRG", "FCO", date(2027, 6, 1), date(2027, 6, 8), pax
        )
        self.assertIn("childrenv2=5", s_url)
        self.assertIn("children_ages", s_sup)
        self.assertTrue(any("infants" in u for u in s_unsup))

        k_url, k_sup, _, _ = build_source_link(
            "KAYAK", "PRG", "FCO", date(2027, 6, 1), date(2027, 6, 8), pax
        )
        self.assertIn("children-5-1L-1S", k_url)
        self.assertIn("infants_lap", k_sup)
        self.assertIn("infants_seat", k_sup)


if __name__ == "__main__":
    unittest.main()
