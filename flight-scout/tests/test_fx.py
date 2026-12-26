from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from app.config import CNB_DAILY_URL, ECB_DAILY_XML_URL
from app.db import FlightScoutRepository
from app.services.fx import FxService, parse_cnb_daily_txt, parse_ecb_daily_xml

SAMPLE_CNB = """24.12.2026 #246
Country|Currency|Amount|Code|Rate
EMU|euro|1|EUR|25.120
USA|dollar|1|USD|23.450
Hungary|forint|100|HUF|6.150
"""

SAMPLE_ECB = """<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"
                 xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
  <Cube>
    <Cube time="2026-12-24">
      <Cube currency="USD" rate="1.0800"/>
      <Cube currency="CZK" rate="25.200"/>
      <Cube currency="GBP" rate="0.8500"/>
    </Cube>
  </Cube>
</gesmes:Envelope>
"""


class TestFxService(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = FlightScoutRepository(Path(self._tmp.name) / "fx_test.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_parse_cnb_handles_amount_scaling(self) -> None:
        records = {r.currency: r for r in parse_cnb_daily_txt(SAMPLE_CNB)}
        self.assertEqual(records["EUR"].czk_per_unit, Decimal("25.120000"))
        self.assertEqual(records["HUF"].czk_per_unit, Decimal("0.061500"))
        self.assertEqual(records["EUR"].rate_date, "2026-12-24")
        self.assertEqual(records["EUR"].source, "CNB")

    def test_parse_cnb_english_date_header(self) -> None:
        cnb_en = (
            "23 Dec 2026 #246\n"
            "Country|Currency|Amount|Code|Rate\n"
            "EMU|euro|1|EUR|24.495\n"
            "Turkey|lira|100|TRY|44.380\n"
        )
        records = {r.currency: r for r in parse_cnb_daily_txt(cnb_en)}
        self.assertEqual(records["EUR"].rate_date, "2026-12-23")
        self.assertEqual(records["EUR"].czk_per_unit, Decimal("24.495000"))
        self.assertEqual(records["TRY"].czk_per_unit, Decimal("0.443800"))

    def test_parse_ecb_cross_rate_to_czk(self) -> None:
        records = {r.currency: r for r in parse_ecb_daily_xml(SAMPLE_ECB)}
        self.assertEqual(records["EUR"].czk_per_unit, Decimal("25.200000"))
        self.assertEqual(records["EUR"].source, "ECB")
        self.assertGreater(records["GBP"].czk_per_unit, records["EUR"].czk_per_unit)

    def test_cnb_failure_falls_back_to_ecb_and_caches(self) -> None:
        def fake_get(url: str, timeout: float) -> str:
            if url == CNB_DAILY_URL:
                raise ConnectionError("CNB unreachable")
            if url == ECB_DAILY_XML_URL:
                return SAMPLE_ECB
            raise AssertionError(f"Unexpected URL {url}")

        svc = FxService(self.repo, http_get=fake_get)
        source, count, warnings = svc.refresh_rates()
        self.assertEqual(source, "ECB")
        self.assertGreaterEqual(count, 4)
        self.assertEqual(len(warnings), 1)

        czk, rate = svc.convert_to_czk(Decimal("100"), "EUR", allow_network=False)
        self.assertEqual(czk, Decimal("2520.00"))
        self.assertIsNotNone(rate)
        self.assertEqual(rate.source, "ECB")

    def test_manual_override_and_missing_currency(self) -> None:
        svc = FxService(self.repo, http_get=lambda u, t: (_ for _ in ()).throw(RuntimeError("offline")))
        czk_none, rate_none = svc.convert_to_czk(Decimal("500"), "JPY", allow_network=False)
        self.assertIsNone(czk_none)
        self.assertIsNone(rate_none)

        svc.set_manual_rate("EUR", Decimal("25.5"), "2026-12-25")
        czk, rate = svc.convert_to_czk(Decimal("200"), "EUR", allow_network=False)
        self.assertEqual(czk, Decimal("5100.00"))
        self.assertEqual(rate.source, "MANUAL")


if __name__ == "__main__":
    unittest.main()
