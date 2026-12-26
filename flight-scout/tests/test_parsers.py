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

    def test_real_google_flights_full_page_paste(self) -> None:
        raw = (FIXTURES_DIR / "real_google_flights_prg_ist_2026_12_25.txt").read_text(encoding="utf-8")
        offers, recon = parse_smart_import(
            raw_content=raw,
            input_format="text",
            source_hint="auto",
            capture_date="2026-12-25",
            import_batch_id="imp_real_gf",
            origin_default="PRG",
            dest_default="IST",
            verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
        )
        self.assertEqual(recon.source_detected, "Google Flights")
        self.assertEqual(recon.candidate_blocks_detected, 10)
        self.assertEqual(recon.parsed_offers_count, 10)
        self.assertEqual(len(recon.unparseable_blocks), 0)

        # Row 1: KLMOperated by German Airways, 6 hr, 1 stop (1 hr AMS must NOT become return duration!)
        klm = offers[0]
        self.assertEqual(klm.outbound_airline, "KLM")
        self.assertEqual(klm.operating_airline, "German Airways")
        self.assertEqual(klm.outbound_duration_min, 360)
        self.assertIsNone(klm.return_duration_min)
        self.assertIsNone(klm.total_journey_duration_min)
        self.assertEqual(klm.layover_included, "YES")
        self.assertEqual(klm.outbound_stops, 1)
        self.assertEqual(str(klm.price_original), "18532")
        self.assertEqual(klm.currency_original, "CZK")
        self.assertEqual(klm.price_scope, PriceScope.TOTAL_ITINERARY.value)
        self.assertEqual(klm.departure_date, "2027-01-06")
        self.assertEqual(klm.return_date, "2027-01-10")
        self.assertEqual(klm.origin_actual, "PRG")
        self.assertEqual(klm.destination_actual, "IST")

        # Row 3: Turkish Airlines nonstop, CZK 32,742
        tk = offers[2]
        self.assertEqual(tk.outbound_airline, "Turkish Airlines")
        self.assertEqual(tk.outbound_stops, 0)
        self.assertEqual(tk.outbound_duration_min, 165)
        self.assertEqual(str(tk.price_original), "32742")

        # Row 7: Air Serbia, 4 hr 40 min, 50 min BEG
        serbia = offers[6]
        self.assertEqual(serbia.outbound_airline, "Air Serbia")
        self.assertEqual(serbia.outbound_duration_min, 280)
        self.assertIsNone(serbia.return_duration_min)

        # Row 10: Austrian, Turkish Airlines (both outbound carriers!)
        multi = offers[9]
        self.assertEqual(multi.outbound_airline, "Austrian, Turkish Airlines")
        self.assertEqual(multi.return_airline, "Unknown")
        self.assertEqual(str(multi.price_original), "205111")

    def test_real_skyscanner_cz_full_page_paste(self) -> None:
        raw = (FIXTURES_DIR / "real_skyscanner_cz_prg_ist_2026_12_25.txt").read_text(encoding="utf-8")
        offers, recon = parse_smart_import(
            raw_content=raw,
            input_format="text",
            source_hint="auto",
            capture_date="2026-12-25",
            import_batch_id="imp_real_sky_cz",
            origin_default="PRG",
            dest_default="IST",
            verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
        )
        self.assertEqual(recon.source_detected, "Skyscanner")
        self.assertEqual(recon.candidate_blocks_detected, 11)
        self.assertEqual(recon.parsed_offers_count, 11)
        self.assertEqual(len(recon.unparseable_blocks), 0)

        # Option 1: Turkish Airlines nonstop round trip, Celkem 27 143 Kč, 165 + 160 = 325 min
        o1 = offers[0]
        self.assertEqual(o1.origin_actual, "PRG")
        self.assertEqual(o1.destination_actual, "IST")
        self.assertEqual(o1.departure_date, "2027-01-06")
        self.assertEqual(o1.return_date, "2027-01-10")
        self.assertEqual(o1.outbound_airline, "Turkish Airlines")
        self.assertEqual(o1.return_airline, "Turkish Airlines")
        self.assertEqual(o1.outbound_stops, 0)
        self.assertEqual(o1.return_stops, 0)
        self.assertEqual(o1.outbound_duration_min, 165)
        self.assertEqual(o1.return_duration_min, 160)
        self.assertEqual(o1.total_journey_duration_min, 325)
        self.assertEqual(str(o1.price_original), "27143")
        self.assertEqual(o1.currency_original, "CZK")
        self.assertEqual(o1.price_scope, PriceScope.TOTAL_ITINERARY.value)
        self.assertFalse(o1.needs_review)

        # Option 2: KLM • Se společností German Airways, Celkem 18 532 Kč, 360 + 380 = 740 min
        o2 = offers[1]
        self.assertEqual(o2.operating_airline, "German Airways")
        self.assertEqual(o2.outbound_stops, 1)
        self.assertEqual(o2.return_stops, 1)
        self.assertEqual(o2.outbound_duration_min, 360)
        self.assertEqual(o2.return_duration_min, 380)
        self.assertEqual(o2.total_journey_duration_min, 740)
        self.assertEqual(str(o2.price_original), "18532")

        # Option 10: Mixed Air France outbound + KLM return
        o10 = offers[9]
        self.assertEqual(o10.outbound_airline, "Air France")
        self.assertEqual(o10.return_airline, "KLM")
        self.assertEqual(str(o10.price_original), "20784")

        # Ensure hotel/car prices never leaked in
        prices = [str(o.price_original) for o in offers]
        for junk in ("2538", "9163", "1944", "299", "326", "413"):
            self.assertNotIn(junk, prices)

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

    def test_kiwi_and_expedia_source_detection(self) -> None:
        kw_offers, kw_recon = parse_smart_import(
            raw_content="Kiwi.com\nTurkish Airlines PRG-IST 2h 45m Direct EUR 189 total",
            input_format="text",
            source_hint="auto",
            capture_date="2026-12-25",
            import_batch_id="imp_kw",
        )
        self.assertEqual(kw_recon.source_detected, "Kiwi")
        self.assertEqual(len(kw_offers), 1)

        ex_offers, ex_recon = parse_smart_import(
            raw_content="Expedia\nLufthansa PRG-IST 3h 10m Nonstop USD 240 total",
            input_format="text",
            source_hint="auto",
            capture_date="2026-12-25",
            import_batch_id="imp_ex",
        )
        self.assertEqual(ex_recon.source_detected, "Expedia")
        self.assertEqual(len(ex_offers), 1)

        # Ensure Google Flights text mentioning Kiwi/Expedia stays classified as Google Flights
        _, gf_recon = parse_smart_import(
            raw_content="8:55 AM - 12:30 PM Turkish Airlines 2 hr 35 min Nonstop 210 kg CO2e CZK 8,500 round trip\nBook with Kiwi.com or Expedia",
            input_format="text",
            source_hint="auto",
            capture_date="2026-12-25",
            import_batch_id="imp_gf_ota",
        )
        self.assertEqual(gf_recon.source_detected, "Google Flights")

    def test_google_flights_live_innertext_single_newlines(self) -> None:
        live_dom_text = "\n".join([
            "Round trip",
            "2",
            "Economy",
            "Prague PRG",
            "Istanbul IST",
            "Thu, Feb 11",
            "Sat, Feb 13",
            "Best",
            "Cheapest from CZK 7,276",
            "Top departing flights",
            "Ranked based on price and convenience",
            "9:30 AM – 2:20 PM",
            "Turkish Airlines",
            "2 hr 50 min",
            "PRG–IST",
            "Nonstop",
            "283 kg CO2e",
            "Avg emissions",
            "CZK 7,276",
            "round trip",
            "Prices are currently typical",
            "Track prices",
            "Feb 11 – 13, 2027",
            "Other departing flights",
            "7:05 AM – 6:10 PM",
            "Lufthansa",
            "9 hr 5 min",
            "1 stop",
            "4 hr 45 min FRA",
            "449 kg CO2e",
            "CZK 9,458",
            "round trip",
            "8:30 AM – 4:40 AM+1",
            "Air Serbia",
            "6 hr 10 min",
            "1 stop",
            "2 hr 20 min BEG",
            "400 kg CO2e",
            "CZK 10,533",
            "round trip",
        ])
        offers, recon = parse_smart_import(
            raw_content=live_dom_text,
            input_format="text",
            source_hint="Google Flights",
            capture_date="2026-12-25",
            import_batch_id="imp_live_gf_dom",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-11",
            ret_default="2027-02-13",
            verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
        )
        self.assertEqual(recon.source_detected, "Google Flights")
        self.assertEqual(recon.parsed_offers_count, 3)
        self.assertEqual(len(recon.unparseable_blocks), 0)
        self.assertEqual(offers[0].outbound_airline, "Turkish Airlines")
        self.assertEqual(str(offers[0].price_original), "7276")
        self.assertEqual(offers[1].outbound_airline, "Lufthansa")
        self.assertEqual(str(offers[1].price_original), "9458")
        self.assertEqual(offers[2].outbound_airline, "Air Serbia")
        self.assertEqual(str(offers[2].price_original), "10533")

    def test_google_flights_multiline_times_and_czech_nonstop(self) -> None:
        raw = "\n".join([
            "Top departing flights",
            "9:30 AM",
            "–",
            "2:20 PM",
            "Turkish Airlines",
            "2 hr 50 min",
            "PRG–IST",
            "Nonstop",
            "283 kg CO2e",
            "CZK 7,276",
            "round trip",
            "11:15",
            "–",
            "15:05",
            "Smartwings\t2 hod 50 min\tBez mezipřistání\t195 kg CO2e\t8 990 Kč\tzpáteční",
        ])
        offers, recon = parse_smart_import(
            raw_content=raw,
            input_format="text",
            source_hint="Google Flights",
            capture_date="2026-12-26",
            import_batch_id="imp_gf_3line",
            origin_default="PRG",
            dest_default="IST",
        )
        self.assertEqual(recon.parsed_offers_count, 2)
        self.assertEqual(offers[0].outbound_airline, "Turkish Airlines")
        self.assertEqual(offers[0].outbound_stops, 0)
        self.assertEqual(offers[1].outbound_airline, "Smartwings")
        self.assertEqual(offers[1].outbound_stops, 0)
        self.assertEqual(str(offers[1].price_original), "8990")


if __name__ == "__main__":
    unittest.main()
