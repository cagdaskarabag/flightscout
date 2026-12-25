from __future__ import annotations

import unittest
from pathlib import Path

from app.models import PriceScope, VerificationStatus
from app.services.parsers import parse_smart_import

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


class TestParsers(unittest.TestCase):
    def test_google_flights_text_multi_offer_and_reconciliation(self) -> None:
        raw = (FIXTURES_DIR / "google_flights_sample.txt").read_text(encoding="utf-8")
        offers, recon = parse_smart_import(
            raw_content=raw,
            input_format="text",
            source_hint="auto",
            capture_date="2026-12-25",
            import_batch_id="imp_test_1",
            origin_default="PRG",
            dest_default="IST",
            verification_status=VerificationStatus.UNVERIFIED_FIXTURE.value,
        )
        self.assertEqual(recon.source_detected, "Google Flights")
        self.assertEqual(recon.candidate_blocks_detected, 3)
        self.assertEqual(recon.parsed_offers_count, 2)
        self.assertEqual(len(recon.unparseable_blocks), 1)
        self.assertEqual(offers[0].price_scope, PriceScope.TOTAL_ITINERARY.value)
        self.assertEqual(offers[1].destination_actual, "SAW")
        self.assertTrue(offers[1].airport_mismatch)
        self.assertEqual(offers[1].price_scope, PriceScope.PER_PASSENGER.value)

    def test_html_xss_stripping_and_ambiguous_dollar(self) -> None:
        raw = (FIXTURES_DIR / "google_flights_sample.html").read_text(encoding="utf-8")
        offers, recon = parse_smart_import(
            raw_content=raw,
            input_format="html",
            source_hint="auto",
            capture_date="2026-12-25",
            import_batch_id="imp_test_2",
            origin_default="PRG",
        )
        self.assertGreaterEqual(recon.parsed_offers_count, 2)
        for o in offers:
            self.assertNotIn("<script>", o.raw_excerpt.lower())
            self.assertNotIn("alert('xss", o.raw_excerpt.lower())
        dollar_offer = [o for o in offers if o.destination_actual == "FCO"][0]
        self.assertIsNone(dollar_offer.currency_original)
        self.assertTrue(dollar_offer.needs_review)
        self.assertTrue(any("ambiguous" in u for u in dollar_offer.uncertain_fields))

    def test_skyscanner_text_sample(self) -> None:
        raw = (FIXTURES_DIR / "skyscanner_sample.txt").read_text(encoding="utf-8")
        offers, recon = parse_smart_import(
            raw_content=raw,
            input_format="text",
            source_hint="auto",
            capture_date="2026-12-25",
            import_batch_id="imp_test_3",
            origin_default="PRG",
            dest_default="BCN",
        )
        self.assertEqual(recon.source_detected, "Skyscanner")
        self.assertEqual(len(offers), 2)
        self.assertEqual(offers[0].price_scope, PriceScope.TOTAL_ITINERARY.value)
        self.assertEqual(offers[1].price_scope, PriceScope.PER_PASSENGER.value)

    def test_csv_import_sanitizes_unsafe_url(self) -> None:
        raw = (FIXTURES_DIR / "offers_sample.csv").read_text(encoding="utf-8")
        offers, recon = parse_smart_import(
            raw_content=raw,
            input_format="csv",
            source_hint="CSV",
            capture_date="2026-12-25",
            import_batch_id="imp_test_4",
            origin_default="PRG",
            dest_default="IST",
        )
        self.assertEqual(recon.candidate_blocks_detected, 2)
        self.assertEqual(recon.parsed_offers_count, 2)
        self.assertEqual(offers[0].source_url, "https://www.google.com/travel/flights")
        self.assertIsNone(offers[1].source_url)
        self.assertTrue(offers[1].airport_mismatch)

    def test_json_import_and_malformed_json(self) -> None:
        raw = (FIXTURES_DIR / "offers_sample.json").read_text(encoding="utf-8")
        offers, recon = parse_smart_import(
            raw_content=raw,
            input_format="json",
            source_hint="JSON",
            capture_date="2026-12-25",
            import_batch_id="imp_test_5",
            origin_default="PRG",
        )
        self.assertEqual(recon.parsed_offers_count, 2)
        self.assertEqual(offers[0].price_scope, PriceScope.TOTAL_ITINERARY.value)
        self.assertEqual(offers[1].price_scope, PriceScope.UNKNOWN.value)

        bad_offers, bad_recon = parse_smart_import(
            raw_content="{not valid json",
            input_format="json",
            source_hint="JSON",
            capture_date="2026-12-25",
            import_batch_id="imp_test_bad",
        )
        self.assertEqual(len(bad_offers), 0)
        self.assertEqual(len(bad_recon.unparseable_blocks), 1)
        self.assertTrue(any("Invalid JSON" in w for w in bad_recon.warnings))

    def test_empty_input_reports_zero(self) -> None:
        offers, recon = parse_smart_import(
            raw_content="   ",
            input_format="auto",
            source_hint=None,
            capture_date="2026-12-25",
            import_batch_id="imp_empty",
        )
        self.assertEqual(offers, [])
        self.assertEqual(recon.candidate_blocks_detected, 0)
        self.assertEqual(recon.parsed_offers_count, 0)


if __name__ == "__main__":
    unittest.main()
