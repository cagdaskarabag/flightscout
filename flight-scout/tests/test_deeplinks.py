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
            sources=("Google Flights", "Skyscanner", "KAYAK", "Kiwi", "Expedia"),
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

        kw_url, kw_sup, kw_unsup, _ = build_source_link(
            "Kiwi", "PRG", "FCO", date(2027, 6, 1), date(2027, 6, 8), pax
        )
        self.assertTrue(kw_url.startswith("https://www.kiwi.com/deep?"))
        self.assertIn("from=PRG", kw_url)
        self.assertIn("to=FCO", kw_url)
        self.assertIn("departure=2027-06-01", kw_url)
        self.assertIn("return=2027-06-08", kw_url)
        self.assertIn("adults=2", kw_url)
        self.assertIn("children=1", kw_url)
        self.assertIn("infants=2", kw_url)
        self.assertIn("currency=CZK", kw_url)
        self.assertIn("children_count", kw_sup)
        self.assertTrue(any("exact_child_ages" in u for u in kw_unsup))

        ex_url, ex_sup, ex_unsup, _ = build_source_link(
            "Expedia", "PRG", "FCO", date(2027, 6, 1), date(2027, 6, 8), pax
        )
        self.assertIn("expedia.com/Flights-Search", ex_url)
        self.assertIn("children_ages", ex_sup)
        self.assertTrue(any("infants" in u for u in ex_unsup))

    def test_prg_ist_test_search_script_defaults_and_batches(self) -> None:
        import run_prg_ist_test_search

        args = run_prg_ist_test_search.parse_args([])
        self.assertFalse(args.pause_on_captcha)
        self.assertFalse(run_prg_ist_test_search.should_stop_on_captcha(args))
        pause_args = run_prg_ist_test_search.parse_args(["--pause-on-captcha"])
        self.assertTrue(run_prg_ist_test_search.should_stop_on_captcha(pause_args))
        override_args = run_prg_ist_test_search.parse_args(["--pause-on-captcha", "--continue-on-captcha"])
        self.assertFalse(run_prg_ist_test_search.should_stop_on_captcha(override_args))

        payload = run_prg_ist_test_search.build_search_payload(args)
        self.assertEqual(payload["origin"], "PRG")
        self.assertEqual(payload["destinations"], ["IST"])
        self.assertEqual(payload["window_start"], "2027-02-09")
        self.assertEqual(payload["window_end"], "2027-02-11")
        self.assertEqual(payload["target_stay_days"], 2)
        self.assertEqual(payload["stay_tolerance_days"], 1)
        self.assertEqual(payload["adults"], 2)
        self.assertEqual(len(payload["sources"]), 5)

        pax = PassengerComposition(adults=payload["adults"])
        theo, rep, batches = generate_prioritized_batches(
            origin=payload["origin"],
            destinations=payload["destinations"],
            window_start=date.fromisoformat(payload["window_start"]),
            window_end=date.fromisoformat(payload["window_end"]),
            target_stay_days=payload["target_stay_days"],
            stay_tolerance_days=payload["stay_tolerance_days"],
            pax=pax,
            sources=payload["sources"],
        )
        self.assertEqual(theo, 9)
        self.assertEqual(rep, 5)
        self.assertEqual(len(batches), 5)
        total_links = sum(len(b.links) for b in batches)
        self.assertEqual(total_links, 25)


if __name__ == "__main__":
    unittest.main()
