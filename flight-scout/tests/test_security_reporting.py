from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from app.config import ALLOWED_HOSTS, ALLOWED_ORIGINS
from app.db import FlightScoutRepository
from app.reporting.reporter import (
    RunReporter,
    build_allowlisted_environment_text,
    prune_old_reports,
)
from app.utils.security import (
    parse_decimal_safe,
    sanitize_text_for_log,
    validate_date_window,
    validate_host_and_origin,
    validate_https_url,
    validate_iata,
)


class TestSecurityAndReporting(unittest.TestCase):
    def test_validators_and_decimal_parsing(self) -> None:
        self.assertEqual(validate_iata(" prg "), "PRG")
        with self.assertRaises(ValueError):
            validate_iata("PR1")
        with self.assertRaises(ValueError):
            validate_date_window("2027-01-01", "2027-04-01", max_days=62)

        self.assertEqual(validate_https_url("https://www.google.com/travel/flights"), "https://www.google.com/travel/flights")
        self.assertIsNone(validate_https_url("javascript:alert(1)"))
        self.assertIsNone(validate_https_url("http://127.0.0.1:8000"))
        self.assertIsNone(validate_https_url("https://user:pass@example.com"))

        self.assertEqual(parse_decimal_safe("4.520"), Decimal("4520"))
        self.assertEqual(parse_decimal_safe("12 500,50"), Decimal("12500.50"))
        self.assertEqual(parse_decimal_safe("12,500.75"), Decimal("12500.75"))
        self.assertIsNone(parse_decimal_safe("-50"))

    def test_host_origin_and_redaction(self) -> None:
        self.assertTrue(validate_host_and_origin("127.0.0.1:8000", "http://127.0.0.1:8000", ALLOWED_HOSTS, ALLOWED_ORIGINS))
        self.assertFalse(validate_host_and_origin("evil.example.com", None, ALLOWED_HOSTS, ALLOWED_ORIGINS))
        self.assertFalse(validate_host_and_origin("127.0.0.1:8000", "https://evil.example.com", ALLOWED_HOSTS, ALLOWED_ORIGINS))

        raw = "Authorization: Bearer supersecret123 email=user@example.com ?api_key=abc999"
        redacted = sanitize_text_for_log(raw)
        self.assertNotIn("supersecret123", redacted)
        self.assertNotIn("user@example.com", redacted)
        self.assertNotIn("abc999", redacted)

        env_text = build_allowlisted_environment_text()
        self.assertIn("api_keys_used: false", env_text)
        self.assertIn("browser_automation_used: true", env_text)
        self.assertIn("browser_visible: true", env_text)
        self.assertIn("stealth_or_bypass_used: false", env_text)
        self.assertNotIn("browser_scraping_used: false", env_text)
        self.assertNotIn("GEMINI_API_KEY", env_text)

    def test_atomic_reporter_diag_cap_and_retention(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "reports"
            rep = RunReporter(root)
            diag_path = rep.write_diagnostic("big.txt", "A" * 100000)
            self.assertIsNotNone(diag_path)
            self.assertLessEqual(diag_path.stat().st_size, 65536)

            report_file = rep.finalize("SUCCESS", "Clean test finalize", exit_code=0)
            content = report_file.read_text(encoding="utf-8")
            self.assertIn("<!-- FLIGHT_SCOUT_APP_REPORT -->", content)
            self.assertIn("SUCCESS", content)
            self.assertIn("visible Playwright browser extraction", content)

            # Create 35 synthetic run folders and ensure keep_count=30 prunes oldest 5
            for i in range(35):
                d = root / f"2026-01-01_0000{i:02d}"
                d.mkdir(parents=True, exist_ok=True)
                (d / "report.md").write_text("ok", encoding="utf-8")
            removed = prune_old_reports(root, keep_count=30)
            self.assertGreaterEqual(len(removed), 5)

    def test_sqlite_wal_mode_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            FlightScoutRepository(db_path)
            conn = sqlite3.connect(str(db_path))
            try:
                mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
                self.assertEqual(mode.lower(), "wal")
            finally:
                conn.close()
            if os.name == "posix":
                perms = db_path.stat().st_mode & 0o777
                self.assertEqual(perms, 0o600)

    def test_legacy_offer_matches_migration_and_spot_check(self) -> None:
        from app.models import FlightOffer
        import spot_check

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.db"
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute(
                    """
                    CREATE TABLE offer_matches (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        new_offer_id TEXT NOT NULL,
                        previous_offer_id TEXT,
                        match_type TEXT NOT NULL,
                        previous_price_czk TEXT,
                        new_price_czk TEXT,
                        price_delta_czk TEXT,
                        previous_duration_min INTEGER,
                        new_duration_min INTEGER,
                        duration_delta_min INTEGER,
                        previous_captured_at TEXT,
                        reasons_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    """
                )
                conn.commit()
            finally:
                conn.close()

            repo = FlightScoutRepository(db_path)
            cols = set()
            conn = sqlite3.connect(str(db_path))
            try:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(offer_matches);").fetchall()}
            finally:
                conn.close()
            self.assertIn("original_price_delta", cols)
            self.assertIn("fx_changed", cols)
            self.assertIn("price_change_note", cols)

            sample_offer = FlightOffer(
                offer_id="off_spot_1",
                search_id="s1",
                import_batch_id="imp_1",
                source_name="Kiwi",
                capture_date="2026-12-26",
                input_format="text",
                origin_requested="PRG",
                destination_requested="IST",
                origin_actual="PRG",
                destination_actual="IST",
                departure_date="2027-02-09",
                return_date="2027-02-11",
                outbound_airline="Turkish Airlines",
                return_airline="Turkish Airlines",
                total_journey_duration_min=340,
                passenger_signature="A2|C0[none]|IL0|IS0",
                price_original=Decimal("295.00"),
                currency_original="EUR",
                price_scope="TOTAL_ITINERARY",
                raw_excerpt="PRG -> IST EUR 295 total",
                imported_at="2026-12-26T01:00:00+00:00",
            )
            repo.save_import_batch(
                import_batch_id="imp_1",
                search_id="s1",
                source_name="Kiwi",
                capture_date="2026-12-26",
                input_format="text",
                verification_status="REAL_CAPTURE_VERIFIED",
                candidate_blocks_detected=1,
                parsed_offers_count=1,
                needs_review_count=0,
                unparseable_blocks=[],
                warnings=[],
                offers=[sample_offer],
                matches=[
                    {
                        "new_offer_id": "off_spot_1",
                        "previous_offer_id": None,
                        "match_type": "NON_COMPARABLE",
                        "currency_original": "EUR",
                        "original_price_delta": "0.00",
                        "fx_changed": True,
                        "price_change_note": "FX rate changed only.",
                        "reasons": ["First snapshot"],
                    }
                ],
            )
            saved_matches = repo.list_matches(limit=5)
            self.assertEqual(saved_matches[0]["original_price_delta"], "0.00")
            self.assertTrue(saved_matches[0]["fx_changed"])

            summary = spot_check.load_db_summary(db_path)
            self.assertEqual(summary["total_offers"], 1)
            self.assertEqual(summary["fx_rates_rows"], 0)
            picks = spot_check.select_spot_check_offers(db_path, per_source=2, total=5, seed=7)
            self.assertEqual(len(picks), 1)
            self.assertTrue(picks[0]["check_url"].startswith("https://www.kiwi.com/deep?"))
            report_text = spot_check.render_spot_check_report(summary, picks, fmt="text")
            self.assertIn("WARNING: fx_rates table is empty", report_text)
            self.assertIn("off_spot_1", report_text)

    def test_resolve_state_dir_and_legacy_migration(self) -> None:
        from unittest.mock import patch
        from app.config import migrate_legacy_state, resolve_state_dir
        from app.models import FxRateRecord

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj = base / "flight-scout"
            proj.mkdir()

            with patch.dict(os.environ, {"FLIGHT_SCOUT_HOME": str(base / "custom_home")}, clear=False):
                self.assertEqual(resolve_state_dir(proj), (base / "custom_home").resolve())

            with patch.dict(
                os.environ,
                {"FLIGHT_SCOUT_HOME": "", "FLIGHT_SCOUT_PORTABLE": "1"},
                clear=False,
            ):
                self.assertEqual(resolve_state_dir(proj), proj)

            with patch.dict(
                os.environ,
                {"FLIGHT_SCOUT_HOME": "", "FLIGHT_SCOUT_PORTABLE": "", "XDG_DATA_HOME": str(base / "xdg")},
                clear=False,
            ):
                self.assertEqual(resolve_state_dir(proj), (base / "xdg").resolve() / "flight-scout")

            # Seed legacy data/ & reports/ inside project directory (with WAL mode)
            legacy_db = proj / "data" / "flight_scout.db"
            repo = FlightScoutRepository(legacy_db)
            repo.save_fx_rates([
                FxRateRecord(
                    currency="EUR",
                    czk_per_unit=Decimal("25.10"),
                    source="CNB",
                    rate_date="2026-12-26",
                    fetched_at="2026-12-26T00:00:00+00:00",
                )
            ])

            legacy_profile = proj / "data" / "browser_profile"
            (legacy_profile / "Default").mkdir(parents=True, exist_ok=True)
            (legacy_profile / "Default" / "Cookies").write_text("cookie-data", encoding="utf-8")
            (legacy_profile / "SingletonLock").write_text("lock", encoding="utf-8")
            (legacy_profile / "Cache").mkdir(parents=True, exist_ok=True)
            (legacy_profile / "Cache" / "junk.bin").write_text("cache", encoding="utf-8")

            legacy_rep = proj / "reports" / "2026-12-25_120000"
            legacy_rep.mkdir(parents=True, exist_ok=True)
            (legacy_rep / "report.md").write_text("legacy report", encoding="utf-8")

            target_state = base / "xdg_state" / "flight-scout"
            first = migrate_legacy_state(project_root=proj, state_dir=target_state)
            self.assertTrue(first["db_migrated"])
            self.assertTrue(first["profile_migrated"])
            self.assertEqual(first["reports_migrated"], 1)

            target_db = target_state / "data" / "flight_scout.db"
            self.assertTrue(target_db.is_file())
            if os.name == "posix":
                self.assertEqual(target_db.stat().st_mode & 0o777, 0o600)
            migrated_repo = FlightScoutRepository(target_db)
            eur_row = migrated_repo.get_fx_rate("EUR")
            self.assertIsNotNone(eur_row)
            self.assertEqual(eur_row.czk_per_unit, Decimal("25.10"))

            self.assertTrue((target_state / "data" / "browser_profile" / "Default" / "Cookies").is_file())
            self.assertFalse((target_state / "data" / "browser_profile" / "SingletonLock").exists())
            self.assertFalse((target_state / "data" / "browser_profile" / "Cache").exists())
            self.assertTrue((target_state / "reports" / "2026-12-25_120000" / "report.md").is_file())

            # Second run must be an idempotent no-op (never overwrites newer target DB)
            migrated_repo.save_fx_rates([
                FxRateRecord(
                    currency="USD",
                    czk_per_unit=Decimal("23.50"),
                    source="CNB",
                    rate_date="2026-12-26",
                    fetched_at="2026-12-26T00:05:00+00:00",
                )
            ])
            second = migrate_legacy_state(project_root=proj, state_dir=target_state)
            self.assertFalse(second["db_migrated"])
            self.assertFalse(second["profile_migrated"])
            self.assertEqual(second["reports_migrated"], 0)
            self.assertIsNotNone(FlightScoutRepository(target_db).get_fx_rate("USD"))

    def test_verification_includes_spot_check_section(self) -> None:
        from unittest.mock import patch
        from app.models import FlightOffer
        import run_local_verification

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "spot_verify.db"
            repo = FlightScoutRepository(db_path)
            offer = FlightOffer(
                offer_id="off_verify_1",
                search_id="s1",
                import_batch_id="imp_1",
                source_name="Google Flights",
                capture_date="2026-12-26",
                input_format="text",
                origin_requested="PRG",
                destination_requested="IST",
                origin_actual="PRG",
                destination_actual="IST",
                departure_date="2027-02-09",
                return_date="2027-02-11",
                outbound_airline="Turkish Airlines",
                total_journey_duration_min=330,
                passenger_signature="A2|C0[none]|IL0|IS0",
                price_original=Decimal("19146.00"),
                currency_original="CZK",
                price_scope="TOTAL_ITINERARY",
                raw_excerpt="CZK 19,146 round trip Turkish Airlines PRG-IST",
                imported_at="2026-12-26T01:00:00+00:00",
            )
            repo.save_import_batch(
                import_batch_id="imp_1",
                search_id="s1",
                source_name="Google Flights",
                capture_date="2026-12-26",
                input_format="text",
                verification_status="REAL_CAPTURE_VERIFIED",
                candidate_blocks_detected=1,
                parsed_offers_count=1,
                needs_review_count=0,
                unparseable_blocks=[],
                warnings=[],
                offers=[offer],
                matches=[],
            )

            rw = run_local_verification.ReportWriter()
            with patch.object(run_local_verification, "DB_PATH", db_path):
                run_local_verification.section_spot_check(rw, per_source=2, total=5, seed=1)

            rendered = rw.render()
            self.assertIn("## 8. Real Offer Spot-Check (spot_check.py)", rendered)
            self.assertIn("off_verify_1", rendered)
            self.assertIn("Real Offer Spot-Check", rendered)
            self.assertEqual(rw.summary_rows[0][1], "WARN")  # fx_rates empty warning


if __name__ == "__main__":
    unittest.main()
