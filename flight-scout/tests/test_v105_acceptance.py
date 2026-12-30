"""Regression & acceptance tests for Flight Scout v0.105 stabilization.

Directly covers real-world capture defects surfaced by the v0.104 Linux Mint
spot_check.py and ATH -> FCO runs:
1. KAYAK '25% complete. Loading' / header chrome & paid placement rejection + readiness wait
2. Expedia sidebar filter panel ('$668 Travel and baggage ...') & 'Airline (count)' rejection
3. Skyscanner Czech 'Celková cena 5 856 Kč' recognized as TOTAL_ITINERARY
4. Kiwi 'Guarantee available +1,019 Kč' & 'Self-transfer Verified by ...' rejection
5. Google Flights singular 'for 1 adult' same-page header matching (still blocking pax mismatch)
6. Auto-Run __CLOSED__ message clarifies saved links & Auto-Run All Pending Links recovery
7. Smart Import KI-006 date-pair CSS class present without inline styles
"""

from __future__ import annotations

import pathlib
import unittest

from app.models import PriceScope
from app.services.auto_runner import has_partial_results, is_results_page_ready
from app.services.parsers import parse_smart_import


class TestV105Acceptance(unittest.TestCase):
    def test_kayak_loading_header_and_paid_placement_rejected(self) -> None:
        raw_loading_header = (
            "Edit search form Go to flights filters Go to flights results section "
            "Ask AI Round-trip Prague Las Vegas Sat 2/13 – Sat 2/20 5 USD 25% complete. Loading "
            "Track prices Smart Filters Emirates 14h 20m KLM 40h 27m $205"
        )
        offers, _ = parse_smart_import(
            raw_content=raw_loading_header,
            source_hint="KAYAK",
            input_format="text",
            capture_date="2026-12-28",
            import_batch_id="bat_v105_kayak_load",
            origin_default="PRG",
            dest_default="LAS",
            dep_default="2027-02-13",
            ret_default="2027-02-20",
            passenger_signature="A2|C1[6]|IL1|IS1",
        )
        self.assertEqual(offers, [], "KAYAK loading/header chrome must never save as an offer")

        raw_paid_placement = (
            "Basic Book your flight to unlock more savings "
            "Members can save up to 30% when they add a hotel to their flight. "
            "This is a paid placement from Expedia . KLM 1h 00m 4h 00m $271"
        )
        ad_offers, _ = parse_smart_import(
            raw_content=raw_paid_placement,
            source_hint="KAYAK",
            input_format="text",
            capture_date="2026-12-28",
            import_batch_id="bat_v105_kayak_ad",
            origin_default="PRG",
            dest_default="LHR",
            dep_default="2027-02-02",
            ret_default="2027-02-05",
            passenger_signature="A2|C0[none]|IL0|IS0",
        )
        self.assertEqual(ad_offers, [], "KAYAK paid placement ads must be rejected")

        # Auto-runner readiness & partial guards must wait while KAYAK is still <100% loading
        kayak_loading_page = (
            "Round-trip Prague Las Vegas 25% complete. Loading "
            "Emirates 14h 20m nonstop $205 KLM 40h 27m 1 stop $245"
        )
        self.assertFalse(is_results_page_ready("KAYAK", kayak_loading_page))
        self.assertFalse(has_partial_results("KAYAK", kayak_loading_page))

        kayak_ready_page = (
            "Round-trip Prague Las Vegas 100% complete "
            "Emirates 14h 20m nonstop $1,205 KLM 16h 10m 1 stop $1,345"
        )
        self.assertTrue(is_results_page_ready("KAYAK", kayak_ready_page))

    def test_expedia_filter_sidebar_and_airline_count_rejected(self) -> None:
        sidebar_and_counts = (
            "$668 Travel and baggage Seat choice included $285 Carry-on bag included $159 "
            "Refundable fare $309 Changes included $250 Total travel time Under 28h "
            "Departure time in Prague Morning (5:00am - 11:59am) Afternoon (12:00pm - 5:59pm)\n\n"
            "Air Serbia (1)\n\n"
            "Turkish Airlines (41)"
        )
        offers, _ = parse_smart_import(
            raw_content=sidebar_and_counts,
            source_hint="Expedia",
            input_format="text",
            capture_date="2026-12-28",
            import_batch_id="bat_v105_expedia_noise",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-09",
            ret_default="2027-02-11",
            passenger_signature="A2|C0[none]|IL0|IS0",
        )
        self.assertEqual(offers, [], "Expedia sidebar filters and 'Airline (N)' counts must be rejected")

    def test_skyscanner_cz_celkova_cena_recognized_as_total_itinerary(self) -> None:
        raw_sky = (
            "Datum odletu\n1. dubna 2027\nDatum zpátečního letu\n3. dubna 2027\n"
            "AJet\nMožnost letu 1: Celková cena 5\u00a0856 Kč. "
            "Odchozí let společnosti AJet. Odlet z destinace Praha v 10:35, přílet do destinace İzmir v 18:00. "
            "Nepřímý let trvající 6 hod. 25 min. s mezipřistáním v destinaci Istanbul Sabiha Gokcen.\n"
            "Přílet letadla společnosti AJet. Odlet z destinace İzmir v 8:15, přílet do destinace Praha v 12:20. "
            "Nepřímý let trvající 6 hod. 05 min. s mezipřistáním v destinaci Istanbul Sabiha Gokcen.\n"
        )
        offers, _ = parse_smart_import(
            raw_content=raw_sky,
            source_hint="Skyscanner",
            input_format="text",
            capture_date="2026-12-28",
            import_batch_id="bat_v105_sky_cz",
            origin_default="PRG",
            dest_default="ADB",
            dep_default="2027-04-01",
            ret_default="2027-04-03",
            passenger_signature="A1|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].price_scope, PriceScope.TOTAL_ITINERARY.value)
        self.assertEqual(str(offers[0].price_original), "5856")
        self.assertEqual(offers[0].currency_original, "CZK")
        self.assertEqual(offers[0].outbound_duration_min, 385)
        self.assertEqual(offers[0].return_duration_min, 365)

    def test_kiwi_guarantee_and_self_transfer_badges_rejected(self) -> None:
        kiwi_noise = "Guarantee available +1,019\u00a0Kč\n\nSelf-transfer Verified by Ryanair"
        offers, _ = parse_smart_import(
            raw_content=kiwi_noise,
            source_hint="Kiwi",
            input_format="text",
            capture_date="2026-12-28",
            import_batch_id="bat_v105_kiwi_noise",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-09",
            ret_default="2027-02-11",
            passenger_signature="A2|C0[none]|IL0|IS0",
        )
        self.assertEqual(offers, [], "Kiwi guarantee add-ons and self-transfer badges must be rejected")

    def test_google_flights_singular_adult_header_matches_a1_and_blocks_mismatch(self) -> None:
        gf_page = (
            "Prices include required taxes + fees for 1 adult.\n"
            "Departing flights\n"
            "7:55 PM – 9:00 PM\nAegean\n2 hr 5 min\nATH–FCO\nNonstop\nCZK 3,721\nround trip\n"
        )
        offers_a1, _ = parse_smart_import(
            raw_content=gf_page,
            source_hint="Google Flights",
            input_format="text",
            capture_date="2026-12-28",
            import_batch_id="bat_v105_gf_a1",
            origin_default="ATH",
            dest_default="FCO",
            dep_default="2027-02-11",
            ret_default="2027-02-13",
            passenger_signature="A1|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers_a1), 1)
        self.assertEqual(offers_a1[0].price_scope, PriceScope.TOTAL_ITINERARY.value)

        offers_a2, _ = parse_smart_import(
            raw_content=gf_page,
            source_hint="Google Flights",
            input_format="text",
            capture_date="2026-12-28",
            import_batch_id="bat_v105_gf_a2",
            origin_default="ATH",
            dest_default="FCO",
            dep_default="2027-02-11",
            ret_default="2027-02-13",
            passenger_signature="A2|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers_a2), 1)
        self.assertEqual(offers_a2[0].price_scope, PriceScope.UNKNOWN.value)

    def test_closed_browser_recovery_message_and_ki006_date_pair_css(self) -> None:
        root = pathlib.Path(__file__).resolve().parent.parent
        auto_runner_src = (root / "app" / "services" / "auto_runner.py").read_text(encoding="utf-8")
        self.assertIn("Auto-Run All Pending Links", auto_runner_src)
        self.assertNotIn("Chrome tab/window closed unexpectedly", auto_runner_src)

        index_html = (root / "static" / "index.html").read_text(encoding="utf-8")
        styles_css = (root / "static" / "css" / "styles.css").read_text(encoding="utf-8")
        self.assertIn('class="date-pair-field"', index_html)
        self.assertIn(".date-pair-field", styles_css)
        self.assertRegex(index_html, r"v0\.1(?:0[5-9]|[1-9][0-9])")


if __name__ == "__main__":
    unittest.main()
