"""Regression tests for v0.109 AI Prompt / HTML Export UI hardening and cache-busting."""

from __future__ import annotations

import unittest
from pathlib import Path

from app.models import FlightOffer, PriceScope, QualityLevel, VerificationStatus
from app.services.export_report import build_ai_decision_prompt, build_shareable_html_report
from app.services.ranking import isolate_and_rank_for_search

ROOT = Path(__file__).resolve().parent.parent


class TestV109ExportUI(unittest.TestCase):
    def test_no_store_headers_and_asset_cache_busting(self) -> None:
        main_src = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn('response.headers["Cache-Control"] = "no-store"', main_src)
        self.assertIn('request.url.path.startswith("/static/")', main_src)

        from app.config import APP_VERSION
        index_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'/static/css/styles.css?v={APP_VERSION}', index_html)
        self.assertIn(f'/static/js/app.js?v={APP_VERSION}', index_html)
        self.assertIn('id="exportHtmlStatus"', index_html)

    def test_export_and_prompt_inline_feedback_and_clipboard_fallback(self) -> None:
        app_js = (ROOT / "static" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn('setInlineStatus(statusEl, `Could not generate AI prompt: ${err.message}`, "error")', app_js)
        self.assertIn('setInlineStatus(statusEl, `Export failed: ${err.message}`, "error")', app_js)
        self.assertIn('document.execCommand("copy")', app_js)
        self.assertIn("URL.revokeObjectURL(url), 5000", app_js)

    def test_export_and_prompt_builders_handle_real_shaped_rankings(self) -> None:
        search = {
            "search_id": "s1",
            "origin": "PRG",
            "destinations": ["IST"],
            "window_start": "2027-02-09",
            "window_end": "2027-02-13",
            "target_stay_days": 2,
            "stay_tolerance_days": 1,
            "adults": 2,
            "child_ages": [],
            "infants_lap": 0,
            "infants_seat": 0,
            "passenger_signature": "A2|C0[none]|IL0|IS0",
            "created_at": "2026-12-29T20:00:00+00:00",
        }
        offers = [
            FlightOffer(
                offer_id="o1",
                search_id="s1",
                import_batch_id="b1",
                input_format="text",
                source_name="KAYAK",
                capture_date="2026-12-29",
                origin_requested="PRG",
                destination_requested="IST",
                origin_actual="PRG",
                destination_actual="IST",
                departure_date="2027-02-10",
                return_date="2027-02-11",
                passenger_signature="A2|C0[none]|IL0|IS0",
                price_original="316",
                currency_original="USD",
                price_czk="7274.00",
                price_scope=PriceScope.TOTAL_ITINERARY,
                outbound_stops=0,
                return_stops=0,
                outbound_duration_min=165,
                return_duration_min=155,
                total_journey_duration_min=320,
                outbound_airline="Turkish Airlines",
                return_airline="Turkish Airlines",
                verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED,
                quality_level=QualityLevel.VERIFIED,
                source_url="https://www.kayak.com/flights/PRG-IST/2027-02-10/2027-02-11/2adults",
            ),
            FlightOffer(
                offer_id="o2",
                search_id="s1",
                import_batch_id="b1",
                input_format="text",
                source_name="Expedia",
                capture_date="2026-12-29",
                origin_requested="PRG",
                destination_requested="IST",
                origin_actual="PRG",
                destination_actual="SAW",
                departure_date="2027-02-10",
                return_date="2027-02-11",
                passenger_signature="A2|C0[none]|IL0|IS0",
                price_original="164",
                currency_original="USD",
                price_czk="3775.00",
                price_scope=PriceScope.PER_PASSENGER,
                outbound_stops=0,
                return_stops=0,
                outbound_duration_min=165,
                return_duration_min=None,
                outbound_airline="Pegasus Airlines",
                verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED,
                quality_level=QualityLevel.PARTIALLY_VERIFIED,
                source_url="https://www.expedia.com/Flights-Search?leg1=1",
                airport_mismatch=True,
                airport_mismatch_reason="Destination mismatch: requested IST, got SAW",
            ),
        ]
        ranking = isolate_and_rank_for_search([search], offers, search_id="s1", value_per_hour_czk=400.0)
        fx = [{"currency": "USD", "czk_per_unit": "23.019", "source": "CNB", "rate_date": "2026-12-29"}]
        prompt = build_ai_decision_prompt(ranking, fx, user_preferences="Direct flights preferred")
        doc = build_shareable_html_report(ranking, fx, user_note="Family test note")

        self.assertIn("STRICT ANTI-HALLUCINATION RULES", prompt)
        self.assertIn("7274.00 CZK", prompt)
        self.assertIn("Direct flights preferred", prompt)
        self.assertIn("Flight Scout — Shareable Flight Comparison", doc)
        self.assertIn("Family test note", doc)
        self.assertIn("SAW", doc)


if __name__ == "__main__":
    unittest.main()
