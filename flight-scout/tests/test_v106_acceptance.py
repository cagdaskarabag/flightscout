"""Offline acceptance tests for Flight Scout v0.106 (Wave 1: Data & Decision Package).

Covers:
1. 3 parser/wording fixes from v0.105 live testing:
   - Google Flights glued carrier splitting (e.g. VuelingIberia -> Vueling Iberia)
   - Expedia top header chrome rejection ("Show less" + "Select your departure" + ...)
   - Singular/plural "for 1 passenger" vs "for 3 passengers" wording
2. F-01 Read-Only Data Explorer (query_explorer_offers + mode=ro + redaction + filters)
3. F-02 AI Decision Assistant (deterministic prompt, zero AI API, anti-hallucination rules)
4. Shareable single-file HTML export (XSS escaping, zero scripts, zero external assets)
5. Static UI & CSP sanity (v0.106 badge, Tab 5 Explorer, AI Prompt & HTML Export controls,
   zero inline style= or <script> tags)
"""

from __future__ import annotations

import importlib.util
import os
import re
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest import mock

from app.config import APP_VERSION, STATIC_DIR
from app.db import FlightScoutRepository
from app.models import (
    FlightOffer,
    PassengerComposition,
    PriceScope,
    QualityLevel,
    SearchPlan,
    VerificationStatus,
)
from app.services.export_report import (
    build_ai_decision_prompt,
    build_shareable_html_report,
)
from app.services.fx import FxService
from app.services.parsers import (
    _is_expedia_filter_block,
    _normalize_google_flights_glued_text,
    parse_smart_import,
)


class TestV106ParserAndWordingFixes(unittest.TestCase):
    def test_google_flights_glued_airline_names_split_cleanly(self) -> None:
        self.assertEqual(
            _normalize_google_flights_glued_text("VuelingIberia"),
            "Vueling Iberia",
        )
        self.assertEqual(
            _normalize_google_flights_glued_text("LufthansaSwiss"),
            "Lufthansa Swiss",
        )
        # Ensure ordinary single airline name is untouched
        self.assertEqual(
            _normalize_google_flights_glued_text("Turkish Airlines"),
            "Turkish Airlines",
        )
        self.assertEqual(
            _normalize_google_flights_glued_text("Pegasus Airlines"),
            "Pegasus Airlines",
        )

    def test_google_flights_glued_card_parses_airline(self) -> None:
        raw = (
            "10:15 AM – 3:40 PM\n"
            "VuelingIberia\n"
            "4 hr 25 min\n"
            "MXP–IST\n"
            "1 stop\n"
            "CZK 4,210\n"
            "round trip\n"
        )
        offers, recon = parse_smart_import(
            raw_content=raw,
            input_format="text",
            source_hint="Google Flights",
            capture_date="2026-12-28",
            import_batch_id="bat_v106_glued",
            search_id="srch_v106",
            origin_default="MXP",
            dest_default="IST",
            dep_default="2027-02-15",
            ret_default="2027-02-19",
            passenger_signature="A1|C0[none]|IL0|IS0",
            verification_status=VerificationStatus.USER_ENTERED.value,
        )
        self.assertEqual(len(offers), 1, f"Expected 1 offer, got {len(offers)}: {recon.warnings}")
        self.assertNotEqual(offers[0].outbound_airline, "Unknown")
        self.assertIn("Vueling", offers[0].outbound_airline)

    def test_expedia_top_header_chrome_rejected(self) -> None:
        header = (
            "$277\n$439\n$695\nShow less\n"
            "Select your departure to Istanbul\n"
            "Flexible dates: Wed, Feb 17 - Fri, Feb 19\n"
            "Sort by: Recommended\n"
            "How our sort order works\n"
        )
        self.assertTrue(_is_expedia_filter_block(header))

        # A real flight card containing price/airline/times must NOT be rejected
        real_card = (
            "Turkish Airlines\n"
            "7:10am - 12:15pm\n"
            "3h 05m (Nonstop)\n"
            "MXP - IST\n"
            "$277 roundtrip per traveler\n"
        )
        self.assertFalse(_is_expedia_filter_block(real_card))

        # Full parse of header-only snippet should yield 0 offers
        offers, _ = parse_smart_import(
            raw_content=header,
            input_format="text",
            source_hint="Expedia",
            capture_date="2026-12-28",
            import_batch_id="bat_v106_exp",
            search_id="srch_v106",
            origin_default="MXP",
            dest_default="IST",
            dep_default="2027-02-17",
            ret_default="2027-02-19",
            passenger_signature="A1|C0[none]|IL0|IS0",
            verification_status=VerificationStatus.USER_ENTERED.value,
        )
        self.assertEqual(len(offers), 0)

    def test_google_flights_singular_vs_plural_passenger_wording(self) -> None:
        raw_one = (
            "Prices include required taxes + fees for 1 adult.\n\n"
            "6:00 AM – 10:30 AM\n"
            "Turkish Airlines\n"
            "3 hr 30 min\n"
            "MXP–IST\n"
            "Nonstop\n"
            "CZK 4,500\n"
            "round trip\n"
        )
        offers_one, _ = parse_smart_import(
            raw_content=raw_one,
            input_format="text",
            source_hint="Google Flights",
            capture_date="2026-12-28",
            import_batch_id="bat_v106_one",
            search_id="srch_v106",
            origin_default="MXP",
            dest_default="IST",
            dep_default="2027-02-15",
            ret_default="2027-02-19",
            passenger_signature="A1|C0[none]|IL0|IS0",
            verification_status=VerificationStatus.USER_ENTERED.value,
        )
        self.assertEqual(len(offers_one), 1)
        joined_one = " ".join(offers_one[0].uncertain_fields)
        self.assertNotIn("for 1 passengers", joined_one)
        self.assertIn("for 1 passenger", joined_one)

        raw_three = (
            "Prices include required taxes + fees for 3 passengers.\n\n"
            "6:00 AM – 10:30 AM\n"
            "Turkish Airlines\n"
            "3 hr 30 min\n"
            "MXP–IST\n"
            "Nonstop\n"
            "CZK 13,500\n"
            "round trip\n"
        )
        offers_three, _ = parse_smart_import(
            raw_content=raw_three,
            input_format="text",
            source_hint="Google Flights",
            capture_date="2026-12-28",
            import_batch_id="bat_v106_three",
            search_id="srch_v106",
            origin_default="MXP",
            dest_default="IST",
            dep_default="2027-02-15",
            ret_default="2027-02-19",
            passenger_signature="A2|C1[6]|IL0|IS0",
            verification_status=VerificationStatus.USER_ENTERED.value,
        )
        self.assertEqual(len(offers_three), 1)
        joined_three = " ".join(offers_three[0].uncertain_fields)
        self.assertIn("for 3 passengers", joined_three)


class TestV106DataExplorerReadOnly(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.repo = FlightScoutRepository(self.db_path)
        self.fx = FxService(self.repo)
        self.search_a = SearchPlan(
            search_id="srch_a",
            origin="PRG",
            destinations=["IST"],
            window_start="2027-02-10",
            window_end="2027-02-15",
            target_stay_days=3,
            stay_tolerance_days=1,
            passengers=PassengerComposition(adults=2, child_ages=[6], infants_lap=0, infants_seat=0),
            value_per_hour_czk=400.0,
            created_at="2026-12-28T10:00:00+00:00",
        )
        self.search_b = SearchPlan(
            search_id="srch_b",
            origin="MXP",
            destinations=["IST"],
            window_start="2027-02-15",
            window_end="2027-02-19",
            target_stay_days=2,
            stay_tolerance_days=1,
            passengers=PassengerComposition(adults=1, child_ages=[], infants_lap=0, infants_seat=0),
            value_per_hour_czk=500.0,
            created_at="2026-12-28T11:00:00+00:00",
        )
        self.repo.save_search_with_batches(self.search_a, [])
        self.repo.save_search_with_batches(self.search_b, [])

        offers = [
            FlightOffer(
                offer_id="off_1",
                search_id="srch_a",
                import_batch_id="bat_test",
                source_name="Google Flights",
                capture_date="2026-12-28",
                input_format="text",
                verification_status=VerificationStatus.USER_ENTERED.value,
                origin_requested="PRG",
                destination_requested="IST",
                origin_actual="PRG",
                destination_actual="IST",
                departure_date="2027-02-10",
                return_date="2027-02-13",
                outbound_airline="Turkish Airlines",
                return_airline="Turkish Airlines",
                outbound_duration_min=165,
                return_duration_min=170,
                layover_included="YES",
                total_journey_duration_min=335,
                outbound_stops=0,
                return_stops=0,
                passenger_signature="A2|C1[6]|IL0|IS0",
                price_original=Decimal("9500"),
                currency_original="CZK",
                price_scope=PriceScope.TOTAL_ITINERARY.value,
                price_czk=Decimal("9500"),
                needs_review=False,
                quality_level=QualityLevel.VERIFIED.value,
                raw_excerpt="Bearer super-secret-token-123 PRG IST 9500 CZK",
            ),
            FlightOffer(
                offer_id="off_2",
                search_id="srch_b",
                import_batch_id="bat_test",
                source_name="Expedia",
                capture_date="2026-12-28",
                input_format="text",
                verification_status=VerificationStatus.USER_ENTERED.value,
                origin_requested="MXP",
                destination_requested="IST",
                origin_actual="MXP",
                destination_actual="SAW",
                airport_mismatch=True,
                airport_mismatch_reason="Requested IST, offer uses SAW",
                departure_date="2027-02-15",
                return_date="2027-02-17",
                outbound_airline="Pegasus",
                return_airline="Pegasus",
                outbound_duration_min=180,
                return_duration_min=None,
                layover_included="UNKNOWN",
                total_journey_duration_min=None,
                outbound_stops=0,
                return_stops=None,
                passenger_signature="A1|C0[none]|IL0|IS0",
                price_original=Decimal("220"),
                currency_original="EUR",
                price_scope=PriceScope.PER_PASSENGER.value,
                price_czk=Decimal("5500"),
                needs_review=True,
                quality_level=QualityLevel.UNVERIFIED.value,
                raw_excerpt="user@example.com api_key=abc12345 MXP SAW Pegasus",
            ),
        ]
        self.repo.save_import_batch(
            import_batch_id="bat_test",
            search_id="srch_a",
            source_name="Google Flights",
            capture_date="2026-12-28",
            input_format="text",
            verification_status=VerificationStatus.USER_ENTERED.value,
            candidate_blocks_detected=2,
            parsed_offers_count=2,
            needs_review_count=1,
            unparseable_blocks=[],
            warnings=[],
            offers=offers,
            matches=[],
            record_source_verification=False,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_explorer_is_read_only_and_redacts_secrets(self) -> None:
        stat_before = os.stat(self.db_path)
        res = self.repo.query_explorer_offers(limit=50, offset=0)
        stat_after = os.stat(self.db_path)

        self.assertTrue(res["read_only"])
        self.assertEqual(res["total_matching"], 2)
        self.assertEqual(res["summary"]["needs_review_count"], 1)
        self.assertEqual(stat_before.st_mtime_ns, stat_after.st_mtime_ns)
        self.assertEqual(stat_before.st_size, stat_after.st_size)

        excerpts = "\n".join(item["raw_excerpt"] for item in res["items"])
        self.assertNotIn("super-secret-token-123", excerpts)
        self.assertNotIn("abc12345", excerpts)
        self.assertNotIn("user@example.com", excerpts)

    def test_explorer_filters_and_pagination(self) -> None:
        by_search = self.repo.query_explorer_offers(search_id="srch_a")
        self.assertEqual(by_search["total_matching"], 1)
        self.assertEqual(by_search["items"][0]["offer_id"], "off_1")

        by_pax = self.repo.query_explorer_offers(pax_signature="A1|C0[none]|IL0|IS0")
        self.assertEqual(by_pax["total_matching"], 1)
        self.assertEqual(by_pax["items"][0]["offer_id"], "off_2")

        by_scope = self.repo.query_explorer_offers(price_scope="PER_PASSENGER")
        self.assertEqual(by_scope["total_matching"], 1)
        self.assertEqual(by_scope["items"][0]["offer_id"], "off_2")

        by_budget = self.repo.query_explorer_offers(min_czk=6000, max_czk=12000)
        self.assertEqual(by_budget["total_matching"], 1)
        self.assertEqual(by_budget["items"][0]["offer_id"], "off_1")

        by_review = self.repo.query_explorer_offers(needs_review=True)
        self.assertEqual(by_review["total_matching"], 1)
        self.assertEqual(by_review["items"][0]["offer_id"], "off_2")

        by_q = self.repo.query_explorer_offers(q="Pegasus")
        self.assertEqual(by_q["total_matching"], 1)
        self.assertEqual(by_q["items"][0]["offer_id"], "off_2")

        paged = self.repo.query_explorer_offers(limit=1, offset=1)
        self.assertEqual(paged["total_matching"], 2)
        self.assertEqual(len(paged["items"]), 1)
        self.assertEqual(paged["limit"], 1)
        self.assertEqual(paged["offset"], 1)


class TestV106PromptAndHtmlExport(unittest.TestCase):
    def _sample_ranking(self) -> dict:
        row = {
            "offer_id": "off_x",
            "origin_requested": "PRG",
            "destination_requested": "IST",
            "origin_actual": "PRG",
            "destination_actual": "SAW",
            "airport_mismatch": True,
            "airport_mismatch_reason": "Requested IST, actual SAW",
            "departure_date": "2027-02-10",
            "return_date": "2027-02-13",
            "outbound_airline": "Pegasus<script>alert(1)</script>",
            "return_airline": "Pegasus",
            "outbound_stops": 0,
            "return_stops": 0,
            "price_original": "9800",
            "currency_original": "CZK",
            "price_czk": "9800.00",
            "price_scope": "TOTAL_ITINERARY",
            "fx_source": "CNB",
            "fx_rate_date": "2026-12-23",
            "duration_status": "Total journey: 6h 10m",
            "baggage_info": "UNKNOWN",
            "quality_level": "PARTIALLY_VERIFIED",
            "source_name": "Google Flights",
            "capture_date": "2026-12-28",
            "source_url": "https://www.google.com/travel/flights?q=PRG+IST",
            "balance_score_czk": 12266.67,
            "passenger_signature": "A2|C0[none]|IL0|IS0",
        }
        return {
            "filter_meta": {
                "search_label": "PRG → IST (2027-02-10 – 2027-02-15)",
                "destination_filter": "IST",
                "route_filter": "All",
                "source_filter": "All sources",
                "expected_pax_signature": "A2|C0[none]|IL0|IS0",
            },
            "value_per_hour_czk": 400,
            "summary_counts": {
                "total_offers": 3,
                "cheapest_eligible": 1,
                "fastest_eligible": 1,
                "balance_eligible": 1,
                "per_passenger_separate": 1,
                "needs_review": 1,
            },
            "dedup_summary": {"duplicates_collapsed": 1},
            "cheapest": [row],
            "fastest": [row],
            "best_balance": [row],
            "per_passenger_separate": [
                {
                    **row,
                    "offer_id": "off_pp",
                    "price_original": "250",
                    "currency_original": "EUR",
                    "price_scope": "PER_PASSENGER",
                    "price_czk": None,
                }
            ],
            "exclusions_summary": [
                {
                    "source_name": "Expedia",
                    "route": "PRG -> IST",
                    "price_scope": "UNKNOWN",
                    "reason": "UNKNOWN price_scope excluded",
                    "count": 1,
                }
            ],
        }

    def test_ai_prompt_includes_honest_data_and_rules(self) -> None:
        fx = [{"currency": "EUR", "czk_per_unit": "25.10", "source": "CNB", "rate_date": "2026-12-23"}]
        prompt = build_ai_decision_prompt(
            self._sample_ranking(),
            fx,
            user_preferences="Avoid very early departures with kids.",
        )
        self.assertIn(f"v{APP_VERSION}", prompt)
        self.assertIn("STRICT ANTI-HALLUCINATION RULES", prompt)
        self.assertIn("400 CZK/hour", prompt)
        self.assertIn("EUR: 25.10 CZK", prompt)
        self.assertIn("AIRPORT MISMATCH", prompt)
        self.assertIn("DO NOT MULTIPLY", prompt)
        self.assertIn("Avoid very early departures with kids.", prompt)
        self.assertIn("UNKNOWN", prompt)
        self.assertIn("9800.00 CZK", prompt)

    def test_html_export_escapes_xss_and_is_self_contained(self) -> None:
        fx = [{"currency": "EUR", "czk_per_unit": "25.10", "source": "CNB", "rate_date": "2026-12-23"}]
        doc = build_shareable_html_report(
            self._sample_ranking(),
            fx,
            user_note="Family check <img src=x onerror=alert(2)>",
        )
        self.assertIn("<!doctype html>", doc.lower())
        self.assertNotIn("<script>", doc.lower())
        self.assertNotIn("<script ", doc.lower())
        self.assertNotIn("<img src=x", doc.lower())
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", doc)
        self.assertIn("&lt;img src=x onerror=alert(2)&gt;", doc)
        self.assertIn("AIRPORT MISMATCH", doc)
        self.assertIn("9800.00 CZK", doc)
        # Ensure no external stylesheet/script asset URLs
        self.assertIsNone(re.search(r"<(script|link|img)[^>]+(src|href)=[\"']https?://", doc, re.IGNORECASE))


class TestV106UiAndCspSanity(unittest.TestCase):
    def test_static_files_have_v106_wave1_controls_and_strict_csp(self) -> None:
        index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        app_js = (STATIC_DIR / "js" / "app.js").read_text(encoding="utf-8")
        styles_css = (STATIC_DIR / "css" / "styles.css").read_text(encoding="utf-8")

        self.assertRegex(APP_VERSION, r"^0\.1(?:0[6-9]|[1-9][0-9])$")
        self.assertRegex(index_html, r"v0\.1(?:0[6-9]|[1-9][0-9])")
        self.assertIn('data-tab="explorer"', index_html)
        self.assertIn('id="tab-explorer"', index_html)
        self.assertIn('id="generateAiPromptBtn"', index_html)
        self.assertIn('id="copyAiPromptBtn"', index_html)
        self.assertIn('id="exportHtmlReportBtn"', index_html)
        self.assertNotIn("style=", index_html.lower())
        self.assertNotIn("<script>", index_html.lower())

        self.assertIn("loadExplorer", app_js)
        self.assertIn("generateAiPrompt", app_js)
        self.assertIn("exportShareableHtml", app_js)
        self.assertIn(".explorer-filter-grid", styles_css)
        self.assertIn(".inspector-grid", styles_css)
        self.assertIn(".prompt-preview", styles_css)

    def test_main_registers_explorer_prompt_and_export_routes(self) -> None:
        main_src = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn('@app.get("/api/rankings/ai-prompt")', main_src)
        self.assertIn('@app.get("/api/rankings/export")', main_src)
        self.assertIn('@app.get("/api/explorer")', main_src)
        self.assertIn("X-Content-Type-Options", main_src)
        self.assertIn("Content-Disposition", main_src)

        if not importlib.util.find_spec("fastapi"):
            return

        from app import main as app_main

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_repo = FlightScoutRepository(Path(tmpdir) / "route_test.db")
            with mock.patch.object(app_main, "repo", tmp_repo):
                with self.assertRaises(app_main.HTTPException) as ctx:
                    app_main.get_explorer(min_czk=5000, max_czk=1000)
                self.assertEqual(ctx.exception.status_code, 400)

                exp = app_main.get_explorer(limit=10)
                self.assertTrue(exp["read_only"])
                self.assertIn("summary", exp)
                self.assertIn("filter_options", exp)
                self.assertIn("items", exp)

                prompt_resp = app_main.get_rankings_ai_prompt()
                self.assertIn("STRICT ANTI-HALLUCINATION RULES", prompt_resp["prompt"])

                html_resp = app_main.export_rankings_html(note="<script>alert(9)</script>")
                self.assertEqual(html_resp.status_code, 200)
                self.assertIn("attachment", html_resp.headers.get("content-disposition", ""))
                self.assertEqual(html_resp.headers.get("x-content-type-options"), "nosniff")
                body = html_resp.body.decode("utf-8")
                self.assertNotIn("<script>", body.lower())
                self.assertIn("&lt;script&gt;alert(9)&lt;/script&gt;", body)


if __name__ == "__main__":
    unittest.main()
