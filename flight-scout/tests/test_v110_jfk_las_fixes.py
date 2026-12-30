"""Regression tests for Flight Scout v0.110 stabilization (JFK -> LAS live findings).

Covers:
1. Price extraction ignores cross-line trailing digits ("1\\n0\\nCZK 6,045", "10\\nCZK 6,045")
   and overlapping suffix-currency tokens ("10 CZK 6,045"), and handles narrow NBSP (\\u202f).
2. Major US / North American domestic carriers (Delta, JetBlue, American Airlines, United,
   Alaska Airlines, Southwest, Spirit, Frontier, etc.) extract cleanly without false positives
   on phrases like "United States" or "United Kingdom".
3. AI Decision Prompt and Shareable HTML Report format actual durations (including leg split)
   and departure/return clock times instead of bare "BOTH_LEGS" / "OUTBOUND_ONLY" enums.
4. Print CSS hides expanded raw exclusion dumps and avoids multi-page card lockups.
"""

from __future__ import annotations

import unittest
from decimal import Decimal
from pathlib import Path

from app.config import APP_VERSION
from app.models import FlightOffer, PriceScope, QualityLevel, VerificationStatus
from app.services.export_report import build_ai_decision_prompt, build_shareable_html_report
from app.services.parsers import _parse_price, parse_smart_import
from app.services.ranking import isolate_and_rank_for_search
from app.utils.security import parse_decimal_safe

ROOT = Path(__file__).resolve().parent.parent


class TestV110JfkLasFixes(unittest.TestCase):
    def test_price_extraction_blocks_cross_line_and_overlap_bogus_10_czk(self) -> None:
        cases = [
            "7:40 PM – 10:49 PM\nJetBlue\n6 hr 9 min\nJFK–LAS\nNonstop\n245 kg CO2e\nAvg emissions\n10\nCZK 6,045\nround trip",
            "7:40 PM – 10:49 PM\nDelta\n6 hr 0 min\nJFK–LAS\nNonstop\n1\n0\nCZK 6,045\nround trip",
            "7:40 PM – 10:49 PM\nDelta\n6 hr 0 min\nJFK–LAS\nNonstop\n2027-02-10\nCZK 6,045\nround trip",
            "7:40 PM – 10:49 PM\nDelta\n6 hr 0 min\nJFK–LAS\nNonstop\n10 CZK 6,045\nround trip",
            "7:40 PM – 10:49 PM\nDelta\n6 hr 0 min\nJFK–LAS\nNonstop\nCZK 10\u202f306\nround trip",
        ]
        expected = [
            Decimal("6045"),
            Decimal("6045"),
            Decimal("6045"),
            Decimal("6045"),
            Decimal("10306"),
        ]
        for raw, exp in zip(cases, expected):
            amt, cur, _, _ = _parse_price(raw, source_name="Google Flights")
            self.assertEqual(amt, exp, msg=f"Failed on: {raw!r}")
            self.assertEqual(cur, "CZK")

        self.assertEqual(parse_decimal_safe("10\u202f306"), Decimal("10306"))

    def test_us_domestic_airlines_extracted_without_country_false_positives(self) -> None:
        gf_text = (
            "Prices include required taxes + fees for 1 adult.\n"
            "Departing flights\n"
            "7:40 PM – 10:49 PM\nJetBlue\n6 hr 9 min\nJFK–LAS\nNonstop\n10\nCZK 6,045\nround trip\n\n"
            "9:15 AM – 12:10 PM\nDelta\n5 hr 55 min\nJFK–LAS\nNonstop\nCZK 6,154\nround trip\n\n"
            "11:00 AM – 2:05 PM\nAmerican Airlines\n6 hr 5 min\nJFK–LAS\nNonstop\nCZK 6,221\nround trip\n\n"
            "1:20 PM – 4:30 PM\nUnited\n6 hr 10 min\nJFK–LAS\nNonstop\nUnited States domestic fare\nCZK 7,353\nround trip\n\n"
            "4:10 PM – 7:20 PM\nAlaska Airlines\n6 hr 10 min\nJFK–LAS\n1 stop\nCZK 7,769\nround trip\n\n"
            "6:00 AM – 9:15 AM\nSouthwest\n6 hr 15 min\nJFK–LAS\n1 stop\nCZK 8,115\nround trip\n\n"
            "8:00 AM – 11:20 AM\nSpirit\n6 hr 20 min\nJFK–LAS\nNonstop\nCZK 5,800\nround trip\n\n"
            "10:00 AM – 1:25 PM\nFrontier\n6 hr 25 min\nJFK–LAS\nNonstop\nCZK 5,900\nround trip\n"
        )
        offers, _ = parse_smart_import(
            raw_content=gf_text,
            input_format="text",
            source_hint="Google Flights",
            capture_date="2026-12-29",
            import_batch_id="bat_v110_us",
            origin_default="JFK",
            dest_default="LAS",
            dep_default="2027-02-15",
            ret_default="2027-02-17",
            passenger_signature="A1|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers), 8)
        got_airlines = [o.outbound_airline for o in offers]
        self.assertEqual(
            got_airlines,
            [
                "JetBlue",
                "Delta",
                "American Airlines",
                "United",
                "Alaska Airlines",
                "Southwest",
                "Spirit",
                "Frontier",
            ],
        )
        # Ensure first JetBlue card picked real price 6045, NOT 10
        self.assertEqual(offers[0].price_original, Decimal("6045"))
        self.assertEqual(offers[0].currency_original, "CZK")

        # "United States" / "United Kingdom" alone must NOT match as airline "United"
        non_airline, _ = parse_smart_import(
            raw_content="7:40 PM – 10:49 PM\n6 hr 9 min\nJFK–LAS\nNonstop\nUnited States · United Kingdom\nCZK 6,045\nround trip",
            input_format="text",
            source_hint="Google Flights",
            capture_date="2026-12-29",
            import_batch_id="bat_v110_no_fp",
            origin_default="JFK",
            dest_default="LAS",
            dep_default="2027-02-15",
            ret_default="2027-02-17",
            passenger_signature="A1|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(non_airline), 1)
        self.assertEqual(non_airline[0].outbound_airline, "Unknown")

    def test_exports_show_actual_durations_and_leg_times(self) -> None:
        search = {
            "search_id": "s_jfk",
            "origin": "JFK",
            "destinations": ["LAS"],
            "window_start": "2027-02-12",
            "window_end": "2027-02-15",
            "target_stay_days": 2,
            "stay_tolerance_days": 1,
            "adults": 1,
            "child_ages": [],
            "infants_lap": 0,
            "infants_seat": 0,
            "passenger_signature": "A1|C0[none]|IL0|IS0",
            "created_at": "2026-12-29T22:00:00+00:00",
        }
        both_leg = FlightOffer(
            offer_id="o_both",
            search_id="s_jfk",
            import_batch_id="b_v110",
            input_format="text",
            source_name="KAYAK",
            capture_date="2026-12-29",
            origin_requested="JFK",
            destination_requested="LAS",
            origin_actual="JFK",
            destination_actual="LAS",
            departure_date="2027-02-15",
            return_date="2027-02-17",
            passenger_signature="A1|C0[none]|IL0|IS0",
            price_original=Decimal("255"),
            currency_original="USD",
            price_czk=Decimal("5869.84"),
            fx_source="CNB",
            fx_rate_date="2026-12-29",
            price_scope=PriceScope.TOTAL_ITINERARY.value,
            outbound_stops=0,
            return_stops=0,
            outbound_duration_min=360,
            return_duration_min=282,
            total_journey_duration_min=642,
            layover_included="YES",
            outbound_airline="JetBlue",
            return_airline="JetBlue",
            verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
            quality_level=QualityLevel.VERIFIED.value,
            raw_excerpt="7:40 PM - 10:49 PM\nJetBlue\n6h 00m\n11:30 PM - 7:15 AM+1\n4h 42m\n$255",
            source_url="https://www.kayak.com/flights/JFK-LAS/2027-02-15/2027-02-17/1adults",
        )
        out_only = FlightOffer(
            offer_id="o_out",
            search_id="s_jfk",
            import_batch_id="b_v110",
            input_format="text",
            source_name="Google Flights",
            capture_date="2026-12-29",
            origin_requested="JFK",
            destination_requested="LAS",
            origin_actual="JFK",
            destination_actual="LAS",
            departure_date="2027-02-15",
            return_date="2027-02-17",
            passenger_signature="A1|C0[none]|IL0|IS0",
            price_original=Decimal("6045"),
            currency_original="CZK",
            price_czk=Decimal("6045.00"),
            fx_source="IDENTITY",
            fx_rate_date="2026-12-29",
            price_scope=PriceScope.TOTAL_ITINERARY.value,
            outbound_stops=0,
            return_stops=None,
            outbound_duration_min=369,
            return_duration_min=None,
            total_journey_duration_min=None,
            outbound_airline="Delta",
            return_airline="Unknown",
            verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
            quality_level=QualityLevel.PARTIALLY_VERIFIED.value,
            raw_excerpt="9:15 AM - 12:10 PM\nDelta\n6 hr 9 min\nCZK 6,045",
            source_url="https://www.google.com/travel/flights?q=JFK+LAS",
        )
        ranking = isolate_and_rank_for_search([search], [both_leg, out_only], search_id="s_jfk", value_per_hour_czk=700.0)
        fx = [{"currency": "USD", "czk_per_unit": "23.019000", "source": "CNB", "rate_date": "2026-12-29"}]
        prompt = build_ai_decision_prompt(ranking, fx)
        doc = build_shareable_html_report(ranking, fx)

        self.assertIn(f"v{APP_VERSION}", prompt)
        self.assertIn("10h 42m (6h 00m + 4h 42m, BOTH_LEGS)", prompt)
        self.assertIn("6h 09m (Outbound only)", prompt)
        self.assertIn("Times: Out 7:40 PM-10:49 PM / Ret 11:30 PM-7:15 AM+1", prompt)
        self.assertIn("Times: Out 9:15 AM-12:10 PM", prompt)

        self.assertIn("10h 42m (6h 00m + 4h 42m, BOTH_LEGS)", doc)
        self.assertIn("6h 09m (Outbound only)", doc)
        self.assertIn("Out 7:40 PM-10:49 PM / Ret 11:30 PM-7:15 AM+1", doc)

    def test_print_css_hides_raw_exclusion_dump(self) -> None:
        styles_css = (ROOT / "static" / "css" / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".exclusions-details,\n  .exclusions-raw-list {\n    display: none !important;", styles_css)
        self.assertIn("break-inside: auto;", styles_css)


if __name__ == "__main__":
    unittest.main()
