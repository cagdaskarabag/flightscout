from __future__ import annotations

import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from app.db import FlightScoutRepository
from app.models import (
    FlightOffer,
    PriceScope,
    QualityLevel,
    VerificationStatus,
)
from app.services.airports import resolve_airport_input, search_airports
from app.services.auto_runner import AutoRunLinkTask, AutoRunner
from app.services.ranking import (
    _duration_status,
    _extract_display_leg_times,
    _find_historical_comparison,
    rank_offers,
)


def _offer(
    offer_id: str,
    *,
    search_id: str = "s1",
    import_batch_id: str = "b1",
    autorun_run_id: str | None = None,
    source_name: str = "Google Flights",
    capture_date: str = "2026-12-27",
    imported_at: str = "2026-12-27T10:00:00Z",
    origin_actual: str = "SAW",
    destination_actual: str = "ADB",
    airport_mismatch: bool = False,
    departure_date: str = "2027-02-09",
    return_date: str = "2027-02-13",
    outbound_airline: str = "Pegasus",
    return_airline: str = "Pegasus",
    outbound_flight_numbers: list[str] | None = None,
    return_flight_numbers: list[str] | None = None,
    outbound_duration_min: int | None = 75,
    return_duration_min: int | None = 75,
    total_journey_duration_min: int | None = 150,
    layover_included: str = "YES",
    outbound_stops: int | None = 0,
    return_stops: int | None = 0,
    passenger_signature: str = "A3|C0[none]|IL0|IS0",
    price_original: Decimal | None = Decimal("3721"),
    currency_original: str | None = "CZK",
    price_czk: Decimal | None = Decimal("3721"),
    price_scope: str = PriceScope.TOTAL_ITINERARY.value,
    quality_level: str = QualityLevel.VERIFIED.value,
    raw_excerpt: str = "08:00 - 09:15 SAW-ADB 1h 15m\n18:00 - 19:15 ADB-SAW 1h 15m",
) -> FlightOffer:
    return FlightOffer(
        offer_id=offer_id,
        search_id=search_id,
        import_batch_id=import_batch_id,
        autorun_run_id=autorun_run_id,
        source_name=source_name,
        capture_date=capture_date,
        input_format="text",
        verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
        origin_requested=origin_actual,
        destination_requested=destination_actual,
        origin_actual=origin_actual,
        destination_actual=destination_actual,
        airport_mismatch=airport_mismatch,
        departure_date=departure_date,
        return_date=return_date,
        outbound_airline=outbound_airline,
        return_airline=return_airline,
        outbound_flight_numbers=outbound_flight_numbers or [],
        return_flight_numbers=return_flight_numbers or [],
        outbound_duration_min=outbound_duration_min,
        return_duration_min=return_duration_min,
        total_journey_duration_min=total_journey_duration_min,
        layover_included=layover_included,
        outbound_stops=outbound_stops,
        return_stops=return_stops,
        passenger_signature=passenger_signature,
        price_original=price_original,
        currency_original=currency_original,
        price_czk=price_czk,
        price_scope=price_scope,
        quality_level=quality_level,
        raw_excerpt=raw_excerpt,
        imported_at=imported_at,
    )


class TestV103Acceptance(unittest.TestCase):
    def test_p0_autorun_run_id_generated_and_attached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, txt: {"reconciliation": {"parsed_offers_count": 0, "needs_review_count": 0}},
                mark_researched_callback=lambda link_id: None,
            )
            task = AutoRunLinkTask(
                link_id="lnk1",
                search_id="s1",
                source="Google Flights",
                origin="SAW",
                destination="ADB",
                departure_date="2027-02-09",
                return_date="2027-02-13",
                passenger_signature="A3|C0[none]|IL0|IS0",
                url="https://www.google.com/travel/flights",
            )
            # Replace background thread launch so test stays purely offline/deterministic
            import unittest.mock as mock

            with (
                mock.patch("app.services.auto_runner.is_playwright_available", return_value=True),
                mock.patch("app.services.auto_runner.threading.Thread") as thread_cls,
            ):
                thread_cls.return_value.start.return_value = None
                st = runner.start([task], search_id="s1")

            run_id = st.get("run_id")
            self.assertIsNotNone(run_id)
            assert run_id is not None
            self.assertTrue(run_id.startswith("run_"))
            self.assertEqual(len(run_id), 16)
            self.assertEqual(task.run_id, run_id)

    def test_p0_sqlite_v102_to_v103_migration_adds_autorun_run_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "v102.db"
            conn = sqlite3.connect(str(db_p))
            conn.executescript(
                """
                CREATE TABLE searches (search_id TEXT PRIMARY KEY, origin TEXT, destinations_json TEXT, window_start TEXT, window_end TEXT, target_stay_days INT, stay_tolerance_days INT, passengers_json TEXT, value_per_hour_czk REAL, theoretical_combinations INT, link_represented_combinations INT, manual_researched_combinations INT, notes TEXT, created_at TEXT);
                CREATE TABLE deep_link_batches (batch_id TEXT PRIMARY KEY, search_id TEXT, batch_index INT, priority_tier TEXT, label TEXT, description TEXT, covered_combinations INT);
                CREATE TABLE deep_link_items (link_id TEXT PRIMARY KEY, batch_id TEXT, search_id TEXT, source TEXT, destination TEXT, departure_date TEXT, return_date TEXT, stay_days INT, priority_tier TEXT, url TEXT, supported_params_json TEXT, unsupported_params_json TEXT, covered_combinations INT, omitted_combinations INT, caveat TEXT, opened_or_researched INT);
                CREATE TABLE fx_rates (currency TEXT PRIMARY KEY, czk_per_unit TEXT, rate_date TEXT, source TEXT, fetched_at TEXT);
                CREATE TABLE import_batches (import_batch_id TEXT PRIMARY KEY, search_id TEXT, source_name TEXT, capture_date TEXT, input_format TEXT, verification_status TEXT, candidate_blocks_detected INT, parsed_offers_count INT, needs_review_count INT, unparseable_blocks_json TEXT, warnings_json TEXT, created_at TEXT);
                CREATE TABLE offers (offer_id TEXT PRIMARY KEY, search_id TEXT, import_batch_id TEXT, source_name TEXT, capture_date TEXT, input_format TEXT, verification_status TEXT, origin_requested TEXT, destination_requested TEXT, origin_actual TEXT, destination_actual TEXT, airport_mismatch INT, airport_mismatch_reason TEXT, departure_date TEXT, return_date TEXT, outbound_airline TEXT, return_airline TEXT, operating_airline TEXT, outbound_flight_numbers_json TEXT, return_flight_numbers_json TEXT, outbound_duration_min INT, return_duration_min INT, total_journey_duration_min INT, layover_included TEXT, outbound_stops INT, return_stops INT, baggage_info TEXT, fare_conditions TEXT, passenger_signature TEXT, price_original TEXT, currency_original TEXT, price_scope TEXT, price_czk TEXT, fx_source TEXT, fx_rate_date TEXT, fx_rate_used TEXT, fx_fetched_at TEXT, freshness TEXT, source_url TEXT, source_url_type TEXT, quality_level TEXT, quality_reasons_json TEXT, uncertain_fields_json TEXT, needs_review INT, raw_excerpt TEXT, imported_at TEXT);
                CREATE TABLE offer_matches (match_id TEXT PRIMARY KEY, import_batch_id TEXT, new_offer_id TEXT, previous_offer_id TEXT, match_type TEXT, previous_price_czk TEXT, new_price_czk TEXT, price_delta_czk TEXT, previous_duration_min INT, new_duration_min INT, duration_delta_min INT, previous_captured_at TEXT, reasons_json TEXT, recorded_at TEXT);
                CREATE TABLE source_verifications (verification_id TEXT PRIMARY KEY, source_name TEXT, capture_date TEXT, input_format TEXT, parsed_count INT, unresolved_fields_json TEXT, verification_status TEXT, notes TEXT, recorded_at TEXT);
                INSERT INTO import_batches VALUES ('imp_old','s1','Google Flights','2026-12-26','text','REAL_CAPTURE_VERIFIED',1,1,0,'[]','[]','2026-12-26T23:55:00Z');
                INSERT INTO offers VALUES ('o_old','s1','imp_old','Google Flights','2026-12-26','text','REAL_CAPTURE_VERIFIED','SAW','ADB','SAW','ADB',0,NULL,'2027-02-09','2027-02-13','Pegasus','Pegasus',NULL,'[]','[]',75,75,150,'YES',0,0,'UNKNOWN','Unknown','A3|C0[none]|IL0|IS0','3721','CZK','TOTAL_ITINERARY','3721','IDENTITY','2026-12-26','1','2026-12-26T23:55:00Z','HISTORICAL','https://www.google.com','SEARCH_URL','VERIFIED','[]','[]',0,'excerpt','2026-12-26T23:55:00Z');
                """
            )
            conn.commit()
            conn.close()

            repo = FlightScoutRepository(db_p)
            got = repo.get_offer("o_old")
            self.assertIsNotNone(got)
            assert got is not None
            self.assertIsNone(got.autorun_run_id)

            new_offer = _offer("o_new", import_batch_id="imp_new", autorun_run_id="run_abcdef123456")
            repo.save_import_batch(
                "imp_new", "s1", "Google Flights", "2026-12-27", "text",
                new_offer.verification_status, 1, 1, 0, [], [], [new_offer], [],
                autorun_run_id="run_abcdef123456",
            )
            got_new = repo.get_offer("o_new")
            self.assertIsNotNone(got_new)
            assert got_new is not None
            self.assertEqual(got_new.autorun_run_id, "run_abcdef123456")
            batches = repo.list_import_batches(limit=10)
            by_id = {b["import_batch_id"]: b for b in batches}
            self.assertEqual(by_id["imp_new"]["autorun_run_id"], "run_abcdef123456")

            check_conn = sqlite3.connect(str(db_p))
            try:
                indexes = {
                    row[1]
                    for row in check_conn.execute("PRAGMA index_list(offers);").fetchall()
                }
                self.assertIn("idx_offers_autorun", indexes)
            finally:
                check_conn.close()

    def test_p0_strict_historical_price_comparison_guards(self) -> None:
        labels = {"s1": "SAW → ADB", "s2": "SAW → ADB"}

        # Baseline valid older snapshot from a separate session
        prev_good = _offer(
            "prev_good",
            search_id="s1",
            import_batch_id="b_old",
            autorun_run_id="run_111111111111",
            capture_date="2026-12-20",
            imported_at="2026-12-20T10:00:00Z",
            price_original=Decimal("4200"),
            price_czk=Decimal("4200"),
            outbound_flight_numbers=["PC2010"],
            return_flight_numbers=["PC2011"],
        )
        curr_good = _offer(
            "curr_good",
            search_id="s2",
            import_batch_id="b_new",
            autorun_run_id="run_222222222222",
            capture_date="2026-12-27",
            imported_at="2026-12-27T10:00:00Z",
            price_original=Decimal("3721"),
            price_czk=Decimal("3721"),
            outbound_flight_numbers=["PC2010"],
            return_flight_numbers=["PC2011"],
        )
        ok_res = _find_historical_comparison(curr_good, [prev_good, curr_good], labels)
        self.assertTrue(ok_res["has_history"])
        self.assertEqual(ok_res["delta_czk"], -479.0)

        # Same Auto-Run run_id across midnight -> blocked
        prev_same_run = _offer(
            "prev_same_run",
            search_id="s1",
            import_batch_id="b_run_1",
            autorun_run_id="run_same00000000",
            capture_date="2026-12-26",
            imported_at="2026-12-26T23:55:00Z",
            price_original=Decimal("5000"),
            price_czk=Decimal("5000"),
        )
        curr_same_run = _offer(
            "curr_same_run",
            search_id="s1",
            import_batch_id="b_run_2",
            autorun_run_id="run_same00000000",
            capture_date="2026-12-27",
            imported_at="2026-12-27T00:05:00Z",
            price_original=Decimal("3721"),
            price_czk=Decimal("3721"),
        )
        blocked_same_run = _find_historical_comparison(curr_same_run, [prev_same_run, curr_same_run], labels)
        self.assertFalse(blocked_same_run["has_history"])
        self.assertEqual(blocked_same_run["note"], "No comparable price history")

        # Legacy missing autorun_run_id, same search_id, midnight crossing within 6h -> blocked
        prev_legacy_mid = _offer(
            "prev_legacy_mid",
            search_id="s1",
            import_batch_id="b_leg_1",
            autorun_run_id=None,
            capture_date="2026-12-26",
            imported_at="2026-12-26T23:50:00Z",
            price_original=Decimal("5000"),
            price_czk=Decimal("5000"),
        )
        curr_legacy_mid = _offer(
            "curr_legacy_mid",
            search_id="s1",
            import_batch_id="b_leg_2",
            autorun_run_id=None,
            capture_date="2026-12-27",
            imported_at="2026-12-27T00:20:00Z",
            price_original=Decimal("3721"),
            price_czk=Decimal("3721"),
        )
        self.assertFalse(_find_historical_comparison(curr_legacy_mid, [prev_legacy_mid, curr_legacy_mid], labels)["has_history"])

        # Cross-provider, airport_mismatch, stops conflict, int vs None, airline, flight no, leg times, duration > 60m, scope mismatch
        incompatible_cases = [
            ("cross_provider", _offer("p1", import_batch_id="bx", autorun_run_id="run_x", source_name="Skyscanner", imported_at="2026-12-20T10:00:00Z")),
            ("airport_mismatch", _offer("p2", import_batch_id="bx", autorun_run_id="run_x", airport_mismatch=True, imported_at="2026-12-20T10:00:00Z")),
            ("stops_conflict", _offer("p3", import_batch_id="bx", autorun_run_id="run_x", return_stops=1, imported_at="2026-12-20T10:00:00Z")),
            ("stops_int_vs_none", _offer("p4", import_batch_id="bx", autorun_run_id="run_x", return_stops=None, imported_at="2026-12-20T10:00:00Z")),
            ("airline_conflict", _offer("p5", import_batch_id="bx", autorun_run_id="run_x", outbound_airline="AJet", imported_at="2026-12-20T10:00:00Z")),
            ("flight_no_conflict", _offer("p6", import_batch_id="bx", autorun_run_id="run_x", outbound_flight_numbers=["PC9999"], return_flight_numbers=["PC2011"], imported_at="2026-12-20T10:00:00Z")),
            ("leg_time_conflict", _offer("p7", import_batch_id="bx", autorun_run_id="run_x", raw_excerpt="13:00 - 14:15 SAW-ADB 1h 15m\n22:00 - 23:15 ADB-SAW 1h 15m", imported_at="2026-12-20T10:00:00Z")),
            ("duration_over_60m", _offer("p8", import_batch_id="bx", autorun_run_id="run_x", total_journey_duration_min=260, imported_at="2026-12-20T10:00:00Z")),
            ("scope_mismatch", _offer("p9", import_batch_id="bx", autorun_run_id="run_x", price_scope=PriceScope.PER_PASSENGER.value, imported_at="2026-12-20T10:00:00Z")),
            ("unknown_scope", _offer("p10", import_batch_id="bx", autorun_run_id="run_x", price_scope=PriceScope.UNKNOWN.value, imported_at="2026-12-20T10:00:00Z")),
            ("unknown_currency", _offer("p11", import_batch_id="bx", autorun_run_id="run_x", currency_original="UNKNOWN", imported_at="2026-12-20T10:00:00Z")),
        ]
        for label, bad_prev in incompatible_cases:
            with self.subTest(case=label):
                res = _find_historical_comparison(curr_good, [bad_prev, curr_good], labels)
                self.assertFalse(res["has_history"], f"Expected no history for {label}")
                self.assertEqual(res["note"], "No comparable price history")

    def test_p1_fastest_eligibility_zero_when_only_per_pax_has_both_legs(self) -> None:
        total_no_dur = _offer(
            "t_nodur",
            price_scope=PriceScope.TOTAL_ITINERARY.value,
            outbound_duration_min=None,
            return_duration_min=None,
            total_journey_duration_min=None,
        )
        per_pax_both_legs = _offer(
            "pp_both",
            source_name="Expedia",
            price_scope=PriceScope.PER_PASSENGER.value,
            price_original=Decimal("78"),
            currency_original="USD",
            price_czk=Decimal("1787"),
            outbound_duration_min=65,
            return_duration_min=65,
            total_journey_duration_min=130,
        )
        unknown_both_legs = _offer(
            "unk_both",
            source_name="KAYAK",
            price_scope=PriceScope.UNKNOWN.value,
            price_czk=Decimal("2000"),
            outbound_duration_min=60,
            return_duration_min=60,
            total_journey_duration_min=120,
        )
        unverified_total = _offer(
            "unv_tot",
            source_name="Skyscanner",
            price_scope=PriceScope.TOTAL_ITINERARY.value,
            currency_original="UNKNOWN",
            quality_level=QualityLevel.UNVERIFIED.value,
            outbound_duration_min=60,
            return_duration_min=60,
            total_journey_duration_min=120,
        )
        single_leg_total = _offer(
            "one_leg",
            source_name="Kiwi",
            price_scope=PriceScope.TOTAL_ITINERARY.value,
            outbound_duration_min=75,
            return_duration_min=None,
            total_journey_duration_min=75,
        )

        ranked = rank_offers(
            [total_no_dur, per_pax_both_legs, unknown_both_legs, unverified_total, single_leg_total],
            value_per_hour_czk=400.0,
        )
        self.assertEqual(ranked["summary_counts"]["fastest_eligible"], 0)
        self.assertEqual(ranked["summary_counts"]["balance_eligible"], 0)
        self.assertEqual(ranked["summary_counts"]["per_passenger_separate"], 1)
        self.assertEqual(ranked["per_passenger_separate"][0]["offer_id"], "pp_both")

    def test_p1_duration_status_and_non_fabricated_leg_times(self) -> None:
        both = _offer("d1", outbound_duration_min=75, return_duration_min=80, total_journey_duration_min=155)
        out_only = _offer("d2", outbound_duration_min=75, return_duration_min=None, total_journey_duration_min=75)
        ret_only = _offer("d3", outbound_duration_min=None, return_duration_min=80, total_journey_duration_min=80)
        unavail = _offer("d4", outbound_duration_min=None, return_duration_min=None, total_journey_duration_min=None)

        self.assertEqual(_duration_status(both), "BOTH_LEGS")
        self.assertEqual(_duration_status(out_only), "OUTBOUND_ONLY")
        self.assertEqual(_duration_status(ret_only), "RETURN_ONLY")
        self.assertEqual(_duration_status(unavail), "UNAVAILABLE")

        # Single time token with no verified return leg context -> never assigned to return
        single_time_offer = _offer(
            "t1",
            outbound_duration_min=75,
            return_duration_min=None,
            total_journey_duration_min=75,
            return_stops=None,
            return_airline="Unknown",
            raw_excerpt="08:00 - 09:15 SAW-ADB 1h 15m",
        )
        out_t, ret_t = _extract_display_leg_times(single_time_offer)
        self.assertEqual(out_t, "08:00-09:15")
        self.assertIsNone(ret_t)

        # Single time token when ONLY return context exists -> must NOT fabricate Return time
        ambig_ret_only = _offer(
            "t2",
            outbound_duration_min=None,
            return_duration_min=75,
            total_journey_duration_min=75,
            outbound_stops=None,
            outbound_airline="Unknown",
            return_stops=0,
            return_airline="Pegasus",
            raw_excerpt="08:00 - 09:15",
        )
        out_t2, ret_t2 = _extract_display_leg_times(ambig_ret_only)
        self.assertIsNone(out_t2)
        self.assertIsNone(ret_t2)

        # Verified 2-leg offer with 2 time tokens -> populates both
        out_t3, ret_t3 = _extract_display_leg_times(both)
        self.assertEqual(out_t3, "08:00-09:15")
        self.assertEqual(ret_t3, "18:00-19:15")

    def test_p2_cov_and_ada_airport_guidance(self) -> None:
        results = search_airports("Adana", limit=5)
        iatas = [r["iata"] for r in results]
        self.assertIn("COV", iatas)
        self.assertIn("ADA", iatas)
        self.assertLess(iatas.index("COV"), iatas.index("ADA"))
        # Explicit IATA codes are preserved, never silently rewritten
        self.assertEqual(resolve_airport_input("ADA"), "ADA")
        self.assertEqual(resolve_airport_input("COV"), "COV")

    def test_p2_ui_alert_toggle_guidance_and_strict_csp(self) -> None:
        root = Path(__file__).resolve().parent.parent
        index_html = (root / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (root / "static" / "js" / "app.js").read_text(encoding="utf-8")
        main_py = (root / "app" / "main.py").read_text(encoding="utf-8")

        self.assertIn('id="airportGuidanceNote"', index_html)
        self.assertRegex(index_html, r"v0\.1(?:0[3-9]|[1-9][0-9])")
        self.assertNotIn("style=", index_html)
        self.assertNotIn(".style.", app_js)
        self.assertIn("flight_scout_desktop_alerts_enabled", app_js)
        self.assertIn("style-src 'self'", main_py)

        # Ensure startAutoRun does NOT silently trigger requestDesktopPermission(false)
        start_idx = app_js.index("async function startAutoRun")
        start_body = app_js[start_idx : start_idx + 1200]
        self.assertNotIn("requestDesktopPermission(false)", start_body)


if __name__ == "__main__":
    unittest.main()
