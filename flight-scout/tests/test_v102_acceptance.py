from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest import mock

import run_prg_ist_test_search as cli_runner
from app.db import FlightScoutRepository
from app.diagnostics import DiagnosticsRunner, redact_sensitive
from app.models import (
    DeepLinkBatch,
    DeepLinkItem,
    FlightOffer,
    PassengerComposition,
    PriceScope,
    QualityLevel,
    SearchPlan,
    SourceUrlType,
    VerificationStatus,
)
from app.services.auto_runner import AutoRunLinkTask, AutoRunner
from app.services.parsers import classify_offer_quality, parse_smart_import
from app.services.ranking import isolate_and_rank_for_search, rank_offers

try:
    import app.main as main_module
except ModuleNotFoundError:  # FastAPI optional in stdlib test runners
    main_module = None


def _make_search(
    search_id: str,
    dests: tuple[str, ...],
    w_start: str,
    w_end: str,
    pax: PassengerComposition,
    created_at: str,
) -> SearchPlan:
    return SearchPlan(
        search_id=search_id,
        origin="PRG",
        destinations=list(dests),
        window_start=w_start,
        window_end=w_end,
        target_stay_days=2,
        stay_tolerance_days=1,
        passengers=pax,
        value_per_hour_czk=400.0,
        created_at=created_at,
        theoretical_combinations=3,
        link_represented_combinations=1,
        manual_researched_combinations=0,
    )


def _make_batch(search_id: str, batch_id: str, dest: str, dep: str, ret: str) -> DeepLinkBatch:
    return DeepLinkBatch(
        batch_id=batch_id,
        batch_index=1,
        priority_tier="ANCHOR",
        label="Anchor",
        description="Test anchor",
        covered_combinations=1,
        links=[
            DeepLinkItem(
                link_id=f"lnk_{batch_id}",
                source="Google Flights",
                destination=dest,
                departure_date=dep,
                return_date=ret,
                stay_days=2,
                priority_tier="ANCHOR",
                url="https://www.google.com/travel/flights",
                supported_params=["origin", "destination"],
                unsupported_params=[],
                covered_combinations=1,
                omitted_combinations=0,
                caveat="Test link",
            )
        ],
    )


class TestV102Acceptance(unittest.TestCase):
    def test_p0_autorun_skip_and_resume_transitions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = AutoRunner(
                profile_dir=Path(tmp) / "profile",
                import_callback=lambda task, txt: {"reconciliation": {"parsed_offers_count": 0, "needs_review_count": 0}},
                mark_researched_callback=lambda link_id: None,
            )
            with runner._lock:
                runner._status.active = True
                runner._status.state = "LOADING"
                runner._status.current_link = {"link_id": "lnk1", "source": "Skyscanner"}

            runner._enter_human_pause(
                state="WAITING_FOR_HUMAN",
                blocked_source="Skyscanner",
                human_reason="Cookie banner open",
                message="Paused for consent",
                alert_kind="consent",
            )
            st1 = runner.skip_current()
            self.assertEqual(st1["state"], "LOADING")
            self.assertIsNone(st1["blocked_source"])
            self.assertEqual(runner._human_action, "skip")

            runner._enter_human_pause(
                state="STOPPED_CAPTCHA",
                blocked_source="Skyscanner",
                human_reason="PerimeterX",
                message="Paused on CAPTCHA",
                alert_kind="captcha",
            )
            st2 = runner.skip_provider()
            self.assertEqual(st2["state"], "LOADING")
            self.assertIsNone(st2["blocked_source"])
            self.assertEqual(runner._human_action, "skip_provider")

            runner._enter_human_pause(
                state="WAITING_FOR_HUMAN",
                blocked_source="Expedia",
                human_reason="Confirm",
                message="Waiting",
                alert_kind="consent",
            )
            st3 = runner.resume_capture()
            self.assertEqual(st3["state"], "LOADING")
            self.assertIsNone(st3["blocked_source"])
            self.assertEqual(runner._human_action, "resume")

            st4 = runner.stop()
            self.assertTrue(runner._stop_event.is_set())
            self.assertIsNone(st4["blocked_source"])

    def test_p1_destination_filter_with_pax_isolation_and_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = FlightScoutRepository(Path(tmp) / "dest_hist.db")
            pax_a1 = PassengerComposition(adults=1)
            pax_a2 = PassengerComposition(adults=2)

            s_old = _make_search("s_adb_old", ("ADB",), "2027-04-01", "2027-04-03", pax_a1, "2026-12-19T10:00:00Z")
            s_a2 = _make_search("s_adb_a2", ("ADB",), "2027-04-01", "2027-04-03", pax_a2, "2026-12-22T10:00:00Z")
            s_new = _make_search("s_adb_new", ("ADB",), "2027-04-01", "2027-04-03", pax_a1, "2026-12-26T10:00:00Z")
            repo.save_search_with_batches(s_old, [_make_batch("s_adb_old", "b1", "ADB", "2027-04-01", "2027-04-03")])
            repo.save_search_with_batches(s_a2, [_make_batch("s_adb_a2", "b2", "ADB", "2027-04-01", "2027-04-03")])
            repo.save_search_with_batches(s_new, [_make_batch("s_adb_new", "b3", "ADB", "2027-04-01", "2027-04-03")])

            def _save(oid: str, sid: str, bid: str, pax: str, price: str, cap_date: str, imp_at: str) -> None:
                o = FlightOffer(
                    offer_id=oid, search_id=sid, import_batch_id=bid, source_name="Google Flights",
                    capture_date=cap_date, input_format="text", verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
                    origin_requested="PRG", destination_requested="ADB", origin_actual="PRG", destination_actual="ADB",
                    departure_date="2027-04-01", return_date="2027-04-03", outbound_airline="SunExpress", return_airline="SunExpress",
                    outbound_duration_min=170, return_duration_min=175, total_journey_duration_min=345, layover_included="YES",
                    outbound_stops=0, return_stops=0, passenger_signature=pax,
                    price_original=Decimal(price), currency_original="CZK", price_czk=Decimal(price),
                    price_scope=PriceScope.TOTAL_ITINERARY.value, quality_level=QualityLevel.VERIFIED.value,
                    imported_at=imp_at,
                )
                repo.save_import_batch(bid, sid, "Google Flights", cap_date, "text", o.verification_status, 1, 1, 0, [], [], [o], [])

            _save("o_old", "s_adb_old", "imp_1", pax_a1.signature(), "4500", "2026-12-19", "2026-12-19T10:05:00Z")
            _save("o_a2", "s_adb_a2", "imp_2", pax_a2.signature(), "8200", "2026-12-22", "2026-12-22T10:05:00Z")
            _save("o_new", "s_adb_new", "imp_3", pax_a1.signature(), "4100", "2026-12-26", "2026-12-26T10:05:00Z")

            searches = repo.list_searches(limit=50)
            offers = repo.list_offers()

            res_dest = isolate_and_rank_for_search(searches, offers, destination="ADB")
            self.assertEqual(res_dest["filter_meta"]["destination_filter"], "ADB")
            # Strictly isolated to s_adb_new's A1 pax; A2 excluded!
            self.assertEqual(res_dest["filter_meta"]["pax_mismatch_excluded"], 1)
            ids = [r["offer_id"] for r in res_dest["cheapest"]]
            self.assertEqual(ids, ["o_new", "o_old"])

            new_row = res_dest["cheapest"][0]
            self.assertTrue(new_row["price_history"]["has_history"])
            self.assertEqual(new_row["price_history"]["delta_czk"], -400.0)
            self.assertEqual(new_row["price_history"]["previous_capture_date"], "2026-12-19")
            self.assertIn("PRG", new_row["search_label"])

            old_row = res_dest["cheapest"][1]
            self.assertFalse(old_row["price_history"]["has_history"])
            self.assertEqual(old_row["price_history"]["status"], "NO_HISTORY")
            self.assertEqual(old_row["price_history"]["note"], "No comparable price history")

            if main_module is not None:
                with mock.patch.object(main_module, "repo", repo):
                    api_res = main_module.get_rankings(destination="ADB")
                    self.assertEqual(api_res["filter_meta"]["pax_mismatch_excluded"], 1)
                    self.assertEqual([r["offer_id"] for r in api_res["cheapest"]], ["o_new", "o_old"])

    def test_p1_quality_levels_and_url_types(self) -> None:
        # 1. VERIFIED complete offer
        complete = FlightOffer(
            offer_id="q1", search_id="s1", import_batch_id="b1", source_name="Google Flights",
            capture_date="2026-12-26", input_format="text", origin_actual="PRG", destination_actual="IST",
            departure_date="2027-02-09", return_date="2027-02-11",
            outbound_airline="Turkish Airlines", return_airline="Turkish Airlines",
            outbound_duration_min=165, return_duration_min=175, total_journey_duration_min=340, layover_included="YES",
            outbound_stops=0, return_stops=0, passenger_signature="A1|C0[none]|IL0|IS0",
            price_original=Decimal("7200"), currency_original="CZK", price_czk=Decimal("7200"),
            price_scope=PriceScope.TOTAL_ITINERARY.value,
        )
        ql, qr, nr = classify_offer_quality(complete, require_fx_czk=True)
        self.assertEqual(ql, QualityLevel.VERIFIED.value)
        self.assertEqual(qr, [])
        self.assertFalse(nr)

        # 2. PARTIALLY_VERIFIED (missing return leg duration, otherwise priced TOTAL_ITINERARY)
        partial = FlightOffer(
            offer_id="q2", search_id="s1", import_batch_id="b1", source_name="Google Flights",
            capture_date="2026-12-26", input_format="text", origin_actual="PRG", destination_actual="IST",
            departure_date="2027-02-09", return_date="2027-02-11",
            outbound_airline="Turkish Airlines", return_airline="Unknown",
            outbound_duration_min=165, return_duration_min=None, total_journey_duration_min=165, layover_included="YES",
            outbound_stops=0, return_stops=None, passenger_signature="A1|C0[none]|IL0|IS0",
            price_original=Decimal("7200"), currency_original="CZK", price_czk=Decimal("7200"),
            price_scope=PriceScope.TOTAL_ITINERARY.value,
        )
        ql2, qr2, nr2 = classify_offer_quality(partial, require_fx_czk=True)
        self.assertEqual(ql2, QualityLevel.PARTIALLY_VERIFIED.value)
        self.assertFalse(nr2)
        self.assertTrue(any("return" in r.lower() for r in qr2))

        # 3. Source URL persistence & types (SEARCH_URL vs DIRECT_URL vs NONE)
        sc_offers, _ = parse_smart_import(
            "Možnost letu 1.\nSearcharter • Přímý\n08:00 - 11:30 3 hod. 30 min\n12:30 - 14:15 2 hod. 45 min\nPRG - IST\n4 850 Kč\nVybrat",
            "text", "Skyscanner", "2026-12-26", "b_url_1",
            origin_default="PRG", dest_default="IST", dep_default="2027-04-01", ret_default="2027-04-03",
            passenger_signature="A1|C0[none]|IL0|IS0",
            source_url_default="https://www.skyscanner.cz/transport/flights/prg/ist/",
            source_url_type_default=SourceUrlType.SEARCH_URL.value,
        )
        self.assertEqual(len(sc_offers), 1)
        self.assertEqual(sc_offers[0].source_url, "https://www.skyscanner.cz/transport/flights/prg/ist/")
        self.assertEqual(sc_offers[0].source_url_type, SourceUrlType.SEARCH_URL.value)
        self.assertEqual(sc_offers[0].price_scope, PriceScope.TOTAL_ITINERARY.value)
        self.assertEqual(sc_offers[0].outbound_airline, "Unknown")

        csv_raw = "origin,destination,departure_date,return_date,outbound_airline,price_original,currency_original,price_scope,source_url\nPRG,IST,2027-02-09,2027-02-11,Turkish Airlines,7200,CZK,TOTAL_ITINERARY,https://example.com/offer/123\nPRG,IST,2027-02-09,2027-02-11,Pegasus,6500,CZK,TOTAL_ITINERARY,\n"
        csv_offers, _ = parse_smart_import(csv_raw, "csv", "Google Flights", "2026-12-26", "b_url_2", passenger_signature="A1|C0[none]|IL0|IS0")
        self.assertEqual(csv_offers[0].source_url_type, SourceUrlType.DIRECT_URL.value)
        self.assertEqual(csv_offers[1].source_url_type, SourceUrlType.NONE.value)

    def test_p1_kayak_kiwi_expedia_parsers_and_db_migration(self) -> None:
        # KAYAK rejects $25 carry-on fee in favor of US$260 ticket, sums outbound+return durations, flags SAW mismatch
        kayak_raw = (
            "KAYAK\nTurkish Airlines\nPRG-SAW\n09:00 - 12:30\n3h 30m\n"
            "SAW-PRG\n14:00 - 15:45\n2h 45m\nCarry-on bag fee $25\nChecked bag $50\nUS$260 round trip"
        )
        ky, _ = parse_smart_import(
            kayak_raw, "text", "KAYAK", "2026-12-26", "b_ky",
            origin_default="PRG", dest_default="IST", dep_default="2027-02-09", ret_default="2027-02-11",
            passenger_signature="A1|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(ky), 1)
        self.assertEqual(ky[0].price_original, Decimal("260"))
        self.assertEqual(ky[0].currency_original, "USD")
        self.assertEqual(ky[0].total_journey_duration_min, 375)
        self.assertEqual(ky[0].layover_included, "YES")
        self.assertTrue(ky[0].airport_mismatch)

        # Bare '$' stays ambiguous
        kayak_ambig, _ = parse_smart_import(
            "KAYAK\nPegasus\nPRG-IST 09:00 - 12:00 3h 00m\nIST-PRG 14:00 - 15:45 2h 45m\n$210 round trip",
            "text", "KAYAK", "2026-12-26", "b_ky2", origin_default="PRG", dest_default="IST",
        )
        self.assertEqual(len(kayak_ambig), 1)
        self.assertIsNone(kayak_ambig[0].currency_original)
        self.assertEqual(kayak_ambig[0].quality_level, QualityLevel.UNVERIFIED.value)

        # Expedia ad excluded while real (PRG)-(IST) card parses
        expedia_raw = (
            "Sponsored\nSave $30 on Expedia Hotels\nBook your hotel today\n\n"
            "08:00 - 11:30\nPrague (PRG) - Istanbul (IST)\n3h 30m (Nonstop)\nTurkish Airlines\n"
            "13:00 - 14:45\nIstanbul (IST) - Prague (PRG)\n2h 45m (Nonstop)\nUS$310 round trip"
        )
        exp, _ = parse_smart_import(
            expedia_raw, "text", "Expedia", "2026-12-26", "b_exp",
            origin_default="PRG", dest_default="IST", dep_default="2027-02-09", ret_default="2027-02-11",
            passenger_signature="A1|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(exp), 1)
        self.assertEqual(exp[0].price_original, Decimal("310"))
        self.assertEqual(exp[0].outbound_airline, "Turkish Airlines")

        # Kiwi sidebar rejected while multi-line DOM card parses
        kiwi_raw = (
            "Bags\nCabin baggage\nAny\nChecked baggage\nStops\nAny\n\n"
            "PRG\n09:00\nIST\n12:30\n3h 30m\n13:30\nPRG\n15:15\n2h 45m\nTurkish Airlines\n5 100 Kč"
        )
        kw, _ = parse_smart_import(
            kiwi_raw, "text", "Kiwi", "2026-12-26", "b_kw",
            origin_default="PRG", dest_default="IST", dep_default="2027-02-09", ret_default="2027-02-11",
            passenger_signature="A1|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(kw), 1)
        self.assertEqual(kw[0].price_original, Decimal("5100"))

        # Legacy v0.101 SQLite migration preserves rows & backfills v0.102 fields
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "legacy.db"
            conn = sqlite3.connect(str(db_p))
            conn.executescript(
                """
                CREATE TABLE searches (search_id TEXT PRIMARY KEY, origin TEXT, destinations_json TEXT, window_start TEXT, window_end TEXT, target_stay_days INT, stay_tolerance_days INT, passengers_json TEXT, value_per_hour_czk REAL, theoretical_combinations INT, link_represented_combinations INT, manual_researched_combinations INT, notes TEXT, created_at TEXT);
                CREATE TABLE deep_link_batches (batch_id TEXT PRIMARY KEY, search_id TEXT, batch_index INT, priority_tier TEXT, label TEXT, description TEXT, covered_combinations INT);
                CREATE TABLE deep_link_items (link_id TEXT PRIMARY KEY, batch_id TEXT, search_id TEXT, source TEXT, destination TEXT, departure_date TEXT, return_date TEXT, stay_days INT, priority_tier TEXT, url TEXT, supported_params_json TEXT, unsupported_params_json TEXT, covered_combinations INT, omitted_combinations INT, caveat TEXT, opened_or_researched INT);
                CREATE TABLE fx_rates (currency TEXT PRIMARY KEY, czk_per_unit TEXT, rate_date TEXT, source TEXT, fetched_at TEXT);
                CREATE TABLE import_batches (import_batch_id TEXT PRIMARY KEY, search_id TEXT, source_name TEXT, capture_date TEXT, input_format TEXT, verification_status TEXT, candidate_blocks_detected INT, parsed_offers_count INT, needs_review_count INT, unparseable_blocks_json TEXT, warnings_json TEXT, created_at TEXT);
                CREATE TABLE offers (offer_id TEXT PRIMARY KEY, search_id TEXT, import_batch_id TEXT, source_name TEXT, capture_date TEXT, input_format TEXT, verification_status TEXT, origin_requested TEXT, destination_requested TEXT, origin_actual TEXT, destination_actual TEXT, airport_mismatch INT, airport_mismatch_reason TEXT, departure_date TEXT, return_date TEXT, outbound_airline TEXT, return_airline TEXT, operating_airline TEXT, outbound_flight_numbers_json TEXT, return_flight_numbers_json TEXT, outbound_duration_min INT, return_duration_min INT, total_journey_duration_min INT, layover_included TEXT, outbound_stops INT, return_stops INT, baggage_info TEXT, fare_conditions TEXT, passenger_signature TEXT, price_original TEXT, currency_original TEXT, price_scope TEXT, price_czk TEXT, fx_source TEXT, fx_rate_date TEXT, fx_rate_used TEXT, fx_fetched_at TEXT, freshness TEXT, source_url TEXT, uncertain_fields_json TEXT, needs_review INT, raw_excerpt TEXT, imported_at TEXT);
                CREATE TABLE offer_matches (match_id TEXT PRIMARY KEY, import_batch_id TEXT, new_offer_id TEXT, previous_offer_id TEXT, match_type TEXT, previous_price_czk TEXT, new_price_czk TEXT, price_delta_czk TEXT, previous_duration_min INT, new_duration_min INT, duration_delta_min INT, previous_captured_at TEXT, reasons_json TEXT, recorded_at TEXT);
                CREATE TABLE source_verifications (verification_id TEXT PRIMARY KEY, source_name TEXT, capture_date TEXT, input_format TEXT, parsed_count INT, unresolved_fields_json TEXT, verification_status TEXT, notes TEXT, recorded_at TEXT);
                INSERT INTO offers VALUES ('leg_o','s1','b1','KAYAK','2026-12-20','text','REAL_CAPTURE_VERIFIED','PRG','IST','PRG','IST',0,NULL,'2027-02-09','2027-02-11','Turkish Airlines','Turkish Airlines',NULL,'[]','[]',180,180,360,'YES',0,0,'CABIN_INCLUDED','Unknown','A1|C0[none]|IL0|IS0','220','USD','TOTAL_ITINERARY','5000','CNB','2026-12-20','22.7','2026-12-20T10:00:00Z','HISTORICAL','https://www.kayak.com','[]',0,'excerpt','2026-12-20T10:00:00Z');
                """
            )
            conn.commit()
            conn.close()
            migrated = FlightScoutRepository(db_p)
            got = migrated.get_offer("leg_o")
            self.assertIsNotNone(got)
            assert got is not None
            self.assertEqual(got.source_url_type, SourceUrlType.SEARCH_URL.value)
            self.assertEqual(got.quality_level, QualityLevel.VERIFIED.value)

    def test_p2_cli_currency_reporting_fix(self) -> None:
        buf = io.StringIO()
        rankings = {
            "summary_counts": {"total_offers": 1, "cheapest_eligible": 1, "fastest_eligible": 1, "per_passenger_separate": 0, "needs_review": 0},
            "cheapest": [{
                "source_name": "KAYAK",
                "outbound_airline": "Turkish Airlines",
                "departure_date": "2027-02-09",
                "return_date": "2027-02-11",
                "price_czk": "572.88",
                "price_original": "25",
                "currency_original": "USD",
            }],
            "fastest": [],
            "best_balance": [],
        }
        with redirect_stdout(buf):
            cli_runner._print_summary(
                {"state": "COMPLETED", "completed_links": 1, "total_links": 1, "total_offers_imported": 1, "skipped_links": 0, "failed_links": 0},
                rankings,
            )
        out = buf.getvalue()
        self.assertIn("572.88 CZK (25 USD)", out)
        self.assertNotIn("572.88 USD", out)

    def test_p0_autonomous_diagnostics_suite_outputs_and_redaction(self) -> None:
        self.assertNotIn("secretval", redact_sensitive("Authorization: Bearer secretval"))
        self.assertNotIn("tok123", redact_sensitive("x-csrf-token=tok123"))

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "diag_out"
            runner = DiagnosticsRunner(out_dir=out_dir, skip_browser=True, skip_tests=True)
            rc = runner.run_all()
            self.assertEqual(rc, 0)

            for fname in (
                "FULL_DIAGNOSTIC_REPORT.html",
                "FULL_DIAGNOSTIC_REPORT.pdf",
                "diagnostics.json",
                "diagnostics.log",
                "manifest.json",
            ):
                p = out_dir / fname
                self.assertTrue(p.exists(), f"Missing diagnostics artifact: {fname}")
                self.assertGreater(p.stat().st_size, 0)

            self.assertTrue((out_dir / "screenshots").is_dir())
            pdf_bytes = (out_dir / "FULL_DIAGNOSTIC_REPORT.pdf").read_bytes()
            self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))
            diag_data = json.loads((out_dir / "diagnostics.json").read_text(encoding="utf-8"))
            cats = {c["category"] for c in diag_data["checks"]}
            for prefix in ("A.", "B.", "C.", "D.", "E.", "F.", "G.", "H.", "I.", "J."):
                self.assertTrue(any(c.startswith(prefix) for c in cats), f"Missing category {prefix}")

    def test_csp_zero_inline_styles_and_hidden_enforcement(self) -> None:
        static_dir = Path(__file__).resolve().parent.parent / "static"
        index_html = (static_dir / "index.html").read_text(encoding="utf-8")
        app_js = (static_dir / "js" / "app.js").read_text(encoding="utf-8")
        styles_css = (static_dir / "css" / "styles.css").read_text(encoding="utf-8")
        self.assertNotIn("style=", index_html)
        self.assertNotIn(".style.", app_js)
        self.assertIn("[hidden]", styles_css)
        self.assertIn("display: none !important", styles_css)


if __name__ == "__main__":
    unittest.main()
