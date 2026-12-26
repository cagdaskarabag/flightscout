from __future__ import annotations

import unittest

from app.services.airports import resolve_airport_input, search_airports


class TestAirports(unittest.TestCase):
    def test_resolve_city_names_multilingual(self) -> None:
        self.assertEqual(resolve_airport_input("Punta Cana", "destination"), "PUJ")
        self.assertEqual(resolve_airport_input("punta cana", "destination"), "PUJ")
        self.assertEqual(resolve_airport_input("Prague", "origin"), "PRG")
        self.assertEqual(resolve_airport_input("Praha", "origin"), "PRG")
        self.assertEqual(resolve_airport_input("Prag", "origin"), "PRG")
        self.assertEqual(resolve_airport_input("İstanbul", "destination"), "IST")
        self.assertEqual(resolve_airport_input("istanbul", "destination"), "IST")
        self.assertEqual(resolve_airport_input("Roma", "destination"), "FCO")
        self.assertEqual(resolve_airport_input("Barselona", "destination"), "BCN")
        self.assertEqual(resolve_airport_input("Maldivler", "destination"), "MLE")
        self.assertEqual(resolve_airport_input("Cancún", "destination"), "CUN")

    def test_resolve_iata_and_autocomplete_labels(self) -> None:
        self.assertEqual(resolve_airport_input("puj", "destination"), "PUJ")
        self.assertEqual(resolve_airport_input("PUJ — Punta Cana, Dominican Republic (Punta Cana International)"), "PUJ")
        self.assertEqual(resolve_airport_input("Punta Cana (PUJ)"), "PUJ")

    def test_search_airports_returns_primary_first(self) -> None:
        results = search_airports("punta cana")
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]["iata"], "PUJ")

        ist_results = search_airports("istanbul")
        self.assertEqual(ist_results[0]["iata"], "IST")
        self.assertIn("SAW", [r["iata"] for r in ist_results])

        empty_defaults = search_airports("")
        self.assertIn("PUJ", [r["iata"] for r in empty_defaults])

    def test_unknown_city_raises_helpful_error(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            resolve_airport_input("Xyzzyville Nonexistent", "destination")
        self.assertIn("Could not find an airport", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
