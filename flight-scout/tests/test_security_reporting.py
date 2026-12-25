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


if __name__ == "__main__":
    unittest.main()
