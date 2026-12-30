"""Regression & acceptance tests for Flight Scout v0.104 correctness stabilization.

Covers:
- KI-002: trip-type phrases ('round trip', 'roundtrip', 'zpáteční') do NOT prove TOTAL_ITINERARY;
  same-page Google Flights header confirmation works ONLY for the same page and matching pax count.
- KI-003: bare '$' is never guessed as USD (including on Expedia); stays UNKNOWN and excluded from rankings.
- KI-004: cheapest_eligible requires valid currency and quality_level != 'UNVERIFIED' while keeping durations optional.
- Case sensitivity: UNKNOWN / Unknown / unknown handled consistently in classify_offer_quality and rank_offers.
- KI-001: Kiwi checkbox defaults unchecked in static/index.html while provider remains supported & usable manually.
- spot_check.py: --cheapest-eligible filtering (read-only) + separate outbound/return durations.
"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from app.db import FlightScoutRepository
from app.models import (
    BaggageStatus,
    FlightOffer,
    FreshnessStatus,
    PriceScope,
    QualityLevel,
    VerificationStatus,
)
from app.services.deeplinks import SOURCES_SUPPORTED, build_source_link
from app.services.parsers import classify_offer_quality, parse_smart_import
from app.services.ranking import rank_offers
from datetime import date
from app.models import PassengerComposition
import spot_check


FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _make_offer(
    offer_id: str,
    *,
    source: str = "Google Flights",
    price_original: str | None = "7500",
    currency_original: str | None = "CZK",
    price_czk: str | None = "7500",
    price_scope: str = PriceScope.TOTAL_ITINERARY.value,
    quality_level: str = QualityLevel.VERIFIED.value,
    needs_review: bool = False,
    out_dur: int | None = 180,
    ret_dur: int | None = 175,
    total_dur: int | None = 355,
    layover_included: str = "YES",
    airport_mismatch: bool = False,
    pax_sig: str = "A2|C0[none]|IL0|IS0",
    search_id: str = "srch_v104",
) -> FlightOffer:
    return FlightOffer(
        offer_id=offer_id,
        search_id=search_id,
        import_batch_id=f"imp_{offer_id}",
        source_name=source,
        capture_date="2026-12-28",
        input_format="text",
        verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
        origin_requested="PRG",
        destination_requested="IST",
        origin_actual="PRG",
        destination_actual="IST",
        airport_mismatch=airport_mismatch,
        airport_mismatch_reason="Destination mismatch: requested IST, got SAW" if airport_mismatch else None,
        departure_date="2027-02-10",
        return_date="2027-02-14",
        outbound_airline="Turkish Airlines",
        return_airline="Turkish Airlines",
        operating_airline="Turkish Airlines",
        outbound_flight_numbers=["TK1768"],
        return_flight_numbers=["TK1767"],
        outbound_duration_min=out_dur,
        return_duration_min=ret_dur,
        layover_included=layover_included,
        total_journey_duration_min=total_dur,
        outbound_stops=0,
        return_stops=0,
        baggage_info=BaggageStatus.CHECKED_INCLUDED.value,
        fare_conditions="Economy",
        passenger_signature=pax_sig,
        price_original=Decimal(price_original) if price_original is not None else None,
        currency_original=currency_original,
        price_scope=price_scope,
        price_czk=Decimal(price_czk) if price_czk is not None else None,
        fx_source="IDENTITY" if currency_original == "CZK" else "CNB",
        fx_rate_date="2026-12-28",
        fx_rate_used=Decimal("1.0") if currency_original == "CZK" else Decimal("23.0"),
        fx_fetched_at="2026-12-28T08:00:00Z",
        freshness=FreshnessStatus.LIVE.value,
        source_url="https://www.google.com/travel/flights",
        uncertain_fields=[],
        needs_review=needs_review,
        quality_level=quality_level,
        raw_excerpt=f"{source} TK1768 PRG-IST",
        imported_at="2026-12-28T08:00:00Z",
    )


class TestV104Acceptance(unittest.TestCase):
    def test_ki002_bare_round_trip_stays_unknown(self) -> None:
        samples = [
            ("KAYAK", "KAYAK\nTurkish Airlines PRG-IST 3h 00m Nonstop US$260 round trip"),
            ("Expedia", "Expedia\nLufthansa PRG-IST 4h 10m 1 stop US$310 roundtrip"),
            ("Google Flights", "9:30 AM – 2:20 PM\nSmartwings\n2 hr 50 min\nPRG–IST\nNonstop\n8 990 Kč\nzpáteční"),
        ]
        for hint, raw in samples:
            offers, _recon = parse_smart_import(
                raw_content=raw,
                input_format="text",
                source_hint=hint,
                capture_date="2026-12-28",
                import_batch_id="imp_ki002_bare",
                origin_default="PRG",
                dest_default="IST",
                dep_default="2027-02-10",
                ret_default="2027-02-14",
                passenger_signature="A2|C1[6]|IL1|IS1",
            )
            self.assertGreaterEqual(len(offers), 1, msg=f"No offer parsed for {hint}")
            self.assertEqual(offers[0].price_scope, PriceScope.UNKNOWN.value, msg=f"{hint} must stay UNKNOWN")
            self.assertEqual(offers[0].quality_level, QualityLevel.UNVERIFIED.value)
            self.assertTrue(offers[0].needs_review)

    def test_ki002_real_google_flights_header_matching_and_isolation(self) -> None:
        raw = (FIXTURES_DIR / "real_google_flights_prg_ist_2026_12_25.txt").read_text(encoding="utf-8")

        # 1. Matching pax count (3 passengers == A3) preserves TOTAL_ITINERARY
        offers_match, recon_match = parse_smart_import(
            raw_content=raw,
            input_format="text",
            source_hint="auto",
            capture_date="2026-12-28",
            import_batch_id="imp_gf_match3",
            origin_default="PRG",
            dest_default="IST",
            passenger_signature="A3|C0[none]|IL0|IS0",
        )
        self.assertEqual(recon_match.parsed_offers_count, 10)
        self.assertEqual(offers_match[0].price_scope, PriceScope.TOTAL_ITINERARY.value)

        # 2. Mismatched pax count (header says 3 passengers, offer signature is A2) MUST stay UNKNOWN
        offers_mismatch, _ = parse_smart_import(
            raw_content=raw,
            input_format="text",
            source_hint="auto",
            capture_date="2026-12-28",
            import_batch_id="imp_gf_mismatch2",
            origin_default="PRG",
            dest_default="IST",
            passenger_signature="A2|C0[none]|IL0|IS0",
        )
        self.assertEqual(offers_mismatch[0].price_scope, PriceScope.UNKNOWN.value)
        self.assertEqual(offers_mismatch[0].quality_level, QualityLevel.UNVERIFIED.value)
        self.assertTrue(any("for 3 passengers" in u and "2" in u for u in offers_mismatch[0].uncertain_fields))

        # 3. Header context must NOT leak into a subsequent separate Google Flights parse without header
        followup_raw = (
            "9:30 AM – 2:20 PM\nTurkish Airlines\n2 hr 50 min\nPRG–IST\nNonstop\n"
            "283 kg CO2e\nCZK 7,276\nround trip"
        )
        followup_offers, _ = parse_smart_import(
            raw_content=followup_raw,
            input_format="text",
            source_hint="Google Flights",
            capture_date="2026-12-28",
            import_batch_id="imp_gf_followup",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-11",
            ret_default="2027-02-13",
            passenger_signature="A3|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(followup_offers), 1)
        self.assertEqual(followup_offers[0].price_scope, PriceScope.UNKNOWN.value)

    def test_ki003_bare_dollar_never_guessed_as_usd_even_on_expedia(self) -> None:
        raw_expedia = (
            "Expedia\n"
            "PRG-IST 09:00 - 12:30 3h 30m Nonstop\n"
            "IST-PRG 14:00 - 15:45 2h 45m Nonstop\n"
            "$310 total price"
        )
        offers, _ = parse_smart_import(
            raw_content=raw_expedia,
            input_format="text",
            source_hint="Expedia",
            capture_date="2026-12-28",
            import_batch_id="imp_ki003_exp",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-10",
            ret_default="2027-02-14",
        )
        self.assertEqual(len(offers), 1)
        self.assertIsNone(offers[0].currency_original)
        self.assertEqual(offers[0].quality_level, QualityLevel.UNVERIFIED.value)
        self.assertTrue(offers[0].needs_review)

        # Explicit US$ / USD still parses as USD
        raw_explicit = (
            "Expedia\n"
            "PRG-IST 09:00 - 12:30 3h 30m Nonstop\n"
            "IST-PRG 14:00 - 15:45 2h 45m Nonstop\n"
            "US$310 total price"
        )
        exp_offers, _ = parse_smart_import(
            raw_content=raw_explicit,
            input_format="text",
            source_hint="Expedia",
            capture_date="2026-12-28",
            import_batch_id="imp_ki003_exp_ok",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-10",
            ret_default="2027-02-14",
        )
        self.assertEqual(exp_offers[0].currency_original, "USD")

    def test_ki004_cheapest_gates_and_optional_duration(self) -> None:
        # Must BE ELIGIBLE for Cheapest even with NO durations (duration optional for Cheapest, required for Fastest)
        valid_no_dur = _make_offer(
            "valid_no_dur",
            price_original="5000",
            currency_original="CZK",
            price_czk="5000",
            quality_level=QualityLevel.PARTIALLY_VERIFIED.value,
            out_dur=None,
            ret_dur=None,
            total_dur=None,
            layover_included="UNKNOWN",
        )
        # Must BE EXCLUDED from Cheapest: UNVERIFIED quality, UNKNOWN currency (mixed cases), mismatch, PER_PASSENGER
        unverified_ok_price = _make_offer(
            "unverified_ok_price",
            price_original="4000",
            currency_original="CZK",
            price_czk="4000",
            quality_level=QualityLevel.UNVERIFIED.value,
            needs_review=True,
        )
        unknown_cur_lower = _make_offer(
            "unknown_cur_lower",
            price_original="3500",
            currency_original="unknown",
            price_czk="3500",
            quality_level=QualityLevel.PARTIALLY_VERIFIED.value,
        )
        empty_cur = _make_offer(
            "empty_cur",
            price_original="3400",
            currency_original="",
            price_czk="3400",
            quality_level=QualityLevel.PARTIALLY_VERIFIED.value,
        )
        per_pax = _make_offer(
            "per_pax",
            price_original="2000",
            currency_original="CZK",
            price_czk="2000",
            price_scope=PriceScope.PER_PASSENGER.value,
            quality_level=QualityLevel.PARTIALLY_VERIFIED.value,
        )
        mismatch = _make_offer(
            "mismatch",
            price_original="3000",
            currency_original="CZK",
            price_czk="3000",
            airport_mismatch=True,
        )

        ranked = rank_offers(
            [valid_no_dur, unverified_ok_price, unknown_cur_lower, empty_cur, per_pax, mismatch],
            value_per_hour_czk=400.0,
        )
        cheapest_ids = [r["offer_id"] for r in ranked["cheapest"]]
        fastest_ids = [r["offer_id"] for r in ranked["fastest"]]

        self.assertEqual(cheapest_ids, ["valid_no_dur"])
        self.assertEqual(fastest_ids, [])  # Duration missing -> excluded from Fastest only
        self.assertEqual([r["offer_id"] for r in ranked["per_passenger_separate"]], ["per_pax"])

    def test_case_insensitive_unknown_in_classify_offer_quality(self) -> None:
        for bad_cur in (None, "", "Unknown", "UNKNOWN", "unknown"):
            offer = _make_offer("cur_case", currency_original=bad_cur)
            ql, _reasons, needs_rev = classify_offer_quality(offer)
            self.assertEqual(ql, QualityLevel.UNVERIFIED.value, msg=f"currency={bad_cur!r}")
            self.assertTrue(needs_rev)

        for bad_scope in ("UNKNOWN", "Unknown", "unknown"):
            offer = _make_offer("scope_case", price_scope=bad_scope)
            ql, _reasons, needs_rev = classify_offer_quality(offer)
            self.assertEqual(ql, QualityLevel.UNVERIFIED.value, msg=f"scope={bad_scope!r}")
            self.assertTrue(needs_rev)

    def test_ki001_kiwi_unchecked_by_default_but_still_usable(self) -> None:
        root = Path(__file__).resolve().parent.parent
        index_html = (root / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<input type="checkbox" value="Kiwi" />', index_html)
        self.assertNotIn('<input type="checkbox" value="Kiwi" checked', index_html)
        self.assertIn("Kiwi", SOURCES_SUPPORTED)
        url, _sup, _unsup, _cav = build_source_link(
            "Kiwi", "PRG", "IST", date(2027, 2, 10), date(2027, 2, 14), PassengerComposition(adults=2)
        )
        self.assertTrue(url.startswith("https://www.kiwi.com/"))

    def test_spot_check_cheapest_eligible_and_leg_durations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "spot_test.db"
            repo = FlightScoutRepository(db_path)

            good_both_legs = _make_offer("good_both", price_czk="6200", out_dur=180, ret_dur=170, total_dur=350)
            good_no_dur = _make_offer(
                "good_no_dur",
                price_czk="5800",
                quality_level=QualityLevel.PARTIALLY_VERIFIED.value,
                out_dur=None,
                ret_dur=None,
                total_dur=None,
                layover_included="UNKNOWN",
            )
            bad_unverified = _make_offer(
                "bad_unv",
                price_czk="3000",
                quality_level=QualityLevel.UNVERIFIED.value,
                needs_review=True,
            )
            bad_per_pax = _make_offer(
                "bad_pp",
                price_czk="2500",
                price_scope=PriceScope.PER_PASSENGER.value,
                quality_level=QualityLevel.PARTIALLY_VERIFIED.value,
            )
            bad_cur = _make_offer(
                "bad_cur",
                price_czk="2800",
                currency_original="unknown",
                quality_level=QualityLevel.PARTIALLY_VERIFIED.value,
            )
            for off in (good_both_legs, good_no_dur, bad_unverified, bad_per_pax, bad_cur):
                repo.save_import_batch(
                    import_batch_id=off.import_batch_id,
                    search_id=off.search_id,
                    source_name=off.source_name,
                    capture_date=off.capture_date,
                    input_format=off.input_format,
                    verification_status=off.verification_status,
                    candidate_blocks_detected=1,
                    parsed_offers_count=1,
                    needs_review_count=1 if off.needs_review else 0,
                    unparseable_blocks=[],
                    warnings=[],
                    offers=[off],
                    matches=[],
                )

            selected = spot_check.select_spot_check_offers(
                db_path=db_path,
                per_source=10,
                total=10,
                seed=1,
                cheapest_eligible_only=True,
                search_id="srch_v104",
            )
            selected_ids = {o["offer_id"] for o in selected}
            self.assertEqual(selected_ids, {"good_both", "good_no_dur"})

            summary = spot_check.load_db_summary(db_path)
            text_out = spot_check.render_spot_check_report(summary, selected, fmt="text")
            md_out = spot_check.render_spot_check_report(summary, selected, fmt="markdown")
            self.assertIn("OutDur: 3h 00m (180 min)", text_out)
            self.assertIn("RetDur: 2h 50m (170 min)", text_out)
            self.assertIn("**Out Dur:** `3h 00m (180 min)`", md_out)
            self.assertIn("**Ret Dur:** `2h 50m (170 min)`", md_out)

            # Ensure read-only check did not corrupt SQLite
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            self.assertEqual(conn.execute("PRAGMA quick_check;").fetchone()[0], "ok")
            conn.close()


if __name__ == "__main__":
    unittest.main()
