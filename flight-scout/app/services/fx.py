"""Keyless central-bank FX conversion service (CNB primary, ECB fallback, SQLite cache).

Zero API keys, zero paid APIs. Never fabricates missing exchange rates.
"""

from __future__ import annotations

import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Callable, Optional

from app.config import (
    CNB_DAILY_URL,
    ECB_DAILY_XML_URL,
    FX_CACHE_TTL_HOURS,
    FX_HTTP_TIMEOUT_SECONDS,
)
from app.db import FlightScoutRepository
from app.models import FxRateRecord
from app.utils.security import utc_now_iso


def parse_cnb_daily_txt(raw_text: str, fetched_at: Optional[str] = None) -> list[FxRateRecord]:
    """Parse Czech National Bank daily.txt (pipe-delimited, CZK per Amount units)."""
    ts = fetched_at or utc_now_iso()
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    if len(lines) < 3:
        raise ValueError("CNB daily.txt payload is too short.")

    # Line 0 example (EN): "23 Dec 2026 #246" or (CS): "24.12.2026 #246"
    header_date_token = lines[0].split("#", 1)[0].strip()
    rate_date: Optional[str] = None
    for fmt in ("%d %b %Y", "%d %B %Y", "%d.%m.%Y"):
        try:
            rate_date = datetime.strptime(header_date_token, fmt).date().isoformat()
            break
        except ValueError:
            continue
    if rate_date is None:
        raise ValueError(f"Unexpected CNB date header: {lines[0]!r}")

    if not lines[1].startswith("Country|Currency|Amount|Code|Rate"):
        raise ValueError(f"Unexpected CNB column header: {lines[1]!r}")

    records: list[FxRateRecord] = [
        FxRateRecord(
            currency="CZK",
            czk_per_unit=Decimal("1"),
            source="IDENTITY",
            rate_date=rate_date,
            fetched_at=ts,
            is_cached=False,
        )
    ]
    for ln in lines[2:]:
        parts = ln.split("|")
        if len(parts) != 5:
            continue
        _, _, amount_str, code_str, rate_str = parts
        try:
            amount = Decimal(amount_str.strip())
            rate = Decimal(rate_str.strip().replace(",", "."))
            if amount <= 0 or rate <= 0:
                continue
            czk_per_unit = (rate / amount).quantize(Decimal("0.000001"))
        except InvalidOperation:
            continue
        records.append(
            FxRateRecord(
                currency=code_str.strip().upper(),
                czk_per_unit=czk_per_unit,
                source="CNB",
                rate_date=rate_date,
                fetched_at=ts,
                is_cached=False,
            )
        )
    return records


def parse_ecb_daily_xml(raw_xml: str, fetched_at: Optional[str] = None) -> list[FxRateRecord]:
    """Parse ECB eurofxref-daily.xml (EUR base) and compute CZK per 1 unit of each currency."""
    ts = fetched_at or utc_now_iso()
    root = ET.fromstring(raw_xml)
    ns = {"ex": "http://www.ecb.int/vocabulary/2002-08-01/eurofxref"}
    time_cube = root.find(".//ex:Cube[@time]", ns)
    if time_cube is None:
        raise ValueError("ECB XML missing time Cube element.")
    rate_date = time_cube.attrib.get("time", "")
    eur_rates: dict[str, Decimal] = {"EUR": Decimal("1")}
    for cube in time_cube.findall("ex:Cube", ns):
        cur = cube.attrib.get("currency", "").upper()
        val = cube.attrib.get("rate", "")
        if cur and val:
            try:
                dec = Decimal(val)
                if dec > 0:
                    eur_rates[cur] = dec
            except InvalidOperation:
                continue

    czk_per_eur = eur_rates.get("CZK")
    if czk_per_eur is None:
        raise ValueError("ECB XML does not contain CZK reference rate.")

    records: list[FxRateRecord] = [
        FxRateRecord(
            currency="CZK",
            czk_per_unit=Decimal("1"),
            source="IDENTITY",
            rate_date=rate_date,
            fetched_at=ts,
            is_cached=False,
        )
    ]
    for cur, units_per_eur in eur_rates.items():
        if cur == "CZK":
            continue
        czk_per_unit = (czk_per_eur / units_per_eur).quantize(Decimal("0.000001"))
        records.append(
            FxRateRecord(
                currency=cur,
                czk_per_unit=czk_per_unit,
                source="ECB",
                rate_date=rate_date,
                fetched_at=ts,
                is_cached=False,
            )
        )
    return records


def _default_http_get(url: str, timeout: float) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "FlightScout-Local/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


class FxService:
    def __init__(
        self,
        repo: FlightScoutRepository,
        http_get: Optional[Callable[[str, float], str]] = None,
        ttl_hours: int = FX_CACHE_TTL_HOURS,
    ) -> None:
        self.repo = repo
        self.http_get = http_get or _default_http_get
        self.ttl_hours = ttl_hours

    def _is_fresh(self, fetched_at_iso: str) -> bool:
        try:
            dt = datetime.fromisoformat(fetched_at_iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age_h = (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0
            return age_h <= self.ttl_hours
        except ValueError:
            return False

    def refresh_rates(self) -> tuple[str, int, list[str]]:
        """Attempt CNB daily.txt first, then ECB XML fallback. Returns (source_used, count, warnings)."""
        warnings: list[str] = []
        try:
            raw_cnb = self.http_get(CNB_DAILY_URL, FX_HTTP_TIMEOUT_SECONDS)
            records = parse_cnb_daily_txt(raw_cnb)
            self.repo.save_fx_rates(records)
            return "CNB", len(records), warnings
        except Exception as exc:
            warnings.append(f"CNB fetch failed ({type(exc).__name__}); trying ECB fallback.")

        try:
            raw_ecb = self.http_get(ECB_DAILY_XML_URL, FX_HTTP_TIMEOUT_SECONDS)
            records = parse_ecb_daily_xml(raw_ecb)
            self.repo.save_fx_rates(records)
            return "ECB", len(records), warnings
        except Exception as exc:
            warnings.append(f"ECB fallback failed ({type(exc).__name__}); using cached or manual rates.")
            return "UNAVAILABLE", 0, warnings

    def get_rate_to_czk(self, currency: str, allow_network: bool = False) -> Optional[FxRateRecord]:
        cur = (currency or "").strip().upper()
        if not cur:
            return None
        if cur == "CZK":
            now = utc_now_iso()
            return FxRateRecord(
                currency="CZK",
                czk_per_unit=Decimal("1"),
                source="IDENTITY",
                rate_date=now[:10],
                fetched_at=now,
                is_cached=True,
            )

        cached = self.repo.get_fx_rate(cur)
        if cached and self._is_fresh(cached.fetched_at):
            return cached

        if allow_network:
            source, _, _ = self.refresh_rates()
            if source in ("CNB", "ECB"):
                refreshed = self.repo.get_fx_rate(cur)
                if refreshed:
                    return refreshed

        # Return stale cached rate if available (caller always sees rate_date + fetched_at!)
        return cached

    def convert_to_czk(
        self,
        amount: Optional[Decimal],
        currency: Optional[str],
        allow_network: bool = False,
    ) -> tuple[Optional[Decimal], Optional[FxRateRecord]]:
        if amount is None or not currency:
            return None, None
        rate = self.get_rate_to_czk(currency, allow_network=allow_network)
        if not rate:
            return None, None
        czk = (amount * rate.czk_per_unit).quantize(Decimal("0.01"))
        return czk, rate

    def set_manual_rate(self, currency: str, czk_per_unit: Decimal, rate_date: str) -> FxRateRecord:
        cur = currency.strip().upper()
        if czk_per_unit <= 0:
            raise ValueError("FX rate must be positive.")
        rec = FxRateRecord(
            currency=cur,
            czk_per_unit=czk_per_unit.quantize(Decimal("0.000001")),
            source="MANUAL",
            rate_date=rate_date,
            fetched_at=utc_now_iso(),
            is_cached=True,
        )
        self.repo.save_fx_rates([rec])
        return rec
