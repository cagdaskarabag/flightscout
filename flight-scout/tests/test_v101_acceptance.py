"""Acceptance tests for Flight Scout v0.101 mandatory criteria."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

try:
    import app.main as main_module
except ModuleNotFoundError:  # Allow offline stdlib unittest runs without FastAPI installed
    main_module = None  # type: ignore[assignment]
from app.db import FlightScoutRepository
from app.models import (
    DeepLinkBatch,
    DeepLinkItem,
    FlightOffer,
    PassengerComposition,
    PriceScope,
    SearchPlan,
    VerificationStatus,
)
from app.services.parsers import parse_smart_import
from app.services.ranking import isolate_and_rank_for_search, rank_offers


def _make_search(
    search_id: str,
    origin: str,
    destinations: tuple[str, ...],
    window_start: str,
    window_end: str,
    pax: PassengerComposition,
    created_at: str,
) -> SearchPlan:
    return SearchPlan(
        search_id=search_id,
        origin=origin,
        destinations=destinations,
        window_start=window_start,
        window_end=window_end,
        target_stay_days=3,
        stay_tolerance_days=0,
        passengers=pax,
        value_per_hour_czk=400.0,
        theoretical_combinations=1,
        link_represented_combinations=1,
        manual_researched_combinations=0,
        notes="",
        created_at=created_at,
    )


def _make_batch(search_id: str, batch_id: str, dest: str, dep: str, ret: str) -> DeepLinkBatch:
    return DeepLinkBatch(
        batch_id=batch_id,
        batch_index=1,
        priority_tier="ANCHOR",
        label="Anchor",
        description="Test batch",
        covered_combinations=1,
        links=[
            DeepLinkItem(
                link_id=f"lnk_{batch_id}",
                source="Google Flights",
                destination=dest,
                departure_date=dep,
                return_date=ret,
                stay_days=3,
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


def _save_offer_in_repo(repo: FlightScoutRepository, offer: FlightOffer) -> None:
    batch_id = offer.import_batch_id
    repo.save_import_batch(
        import_batch_id=batch_id,
        search_id=offer.search_id,
        source_name=offer.source_name,
        capture_date=offer.capture_date,
        input_format=offer.input_format,
        verification_status=offer.verification_status,
        candidate_blocks_detected=1,
        parsed_offers_count=1,
        needs_review_count=1 if offer.needs_review else 0,
        unparseable_blocks=[],
        warnings=[],
        offers=[offer],
        matches=[],
    )


def _build_offer(
    offer_id: str,
    search_id: str,
    batch_id: str,
    dest: str,
    dep: str,
    ret: str,
    pax_sig: str,
    price_czk: str | None = "8000",
    price_original: str | None = "8000",
    currency: str | None = "CZK",
    scope: str = PriceScope.TOTAL_ITINERARY.value,
    duration_min: int | None = 300,
    outbound_duration_min: int | None = 150,
    return_duration_min: int | None = 150,
    outbound_stops: int | None = 0,
    return_stops: int | None = 0,
    airline: str = "British Airways",
    source_name: str = "Skyscanner",
    needs_review: bool = False,
    verification_status: str = VerificationStatus.REAL_CAPTURE_VERIFIED.value,
    imported_at: str = "2026-12-26T10:00:00Z",
    raw_excerpt: str = "09:00-11:00 PRG-LHR",
    outbound_flight_numbers: list[str] | None = None,
) -> FlightOffer:
    return FlightOffer(
        offer_id=offer_id,
        search_id=search_id,
        import_batch_id=batch_id,
        source_name=source_name,
        capture_date="2026-12-26",
        input_format="text",
        verification_status=verification_status,
        origin_requested="PRG",
        destination_requested=dest,
        origin_actual="PRG",
        destination_actual=dest,
        departure_date=dep,
        return_date=ret,
        outbound_airline=airline,
        return_airline=airline,
        outbound_flight_numbers=outbound_flight_numbers or [],
        outbound_duration_min=outbound_duration_min,
        return_duration_min=return_duration_min,
        total_journey_duration_min=duration_min,
        layover_included="YES" if duration_min is not None else "UNKNOWN",
        outbound_stops=outbound_stops,
        return_stops=return_stops,
        passenger_signature=pax_sig,
        price_original=Decimal(price_original) if price_original is not None else None,
        currency_original=currency,
        price_scope=scope,
        price_czk=Decimal(price_czk) if price_czk is not None else None,
        needs_review=needs_review,
        quality_level="UNVERIFIED" if needs_review else "VERIFIED",
        raw_excerpt=raw_excerpt,
        imported_at=imported_at,
    )


class TestV101Acceptance(unittest.TestCase):
    def test_criterion_1_and_2_search_and_passenger_isolation(self) -> None:
        """Default view isolates to latest search_id and strictly excludes mismatched pax signatures."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_repo = FlightScoutRepository(Path(tmp) / "test.db")
            pax_2a = PassengerComposition(adults=2, child_ages=(), infants_lap=0, infants_seat=0)
            pax_fam = PassengerComposition(adults=2, child_ages=(6,), infants_lap=1, infants_seat=0)

            s_old = _make_search("s_ist", "PRG", ("IST",), "2027-02-09", "2027-02-12", pax_2a, "2026-12-26T08:00:00Z")
            s_new = _make_search("s_lhr_cdg", "PRG", ("LHR", "CDG"), "2027-02-01", "2027-02-05", pax_fam, "2026-12-26T12:00:00Z")
            tmp_repo.save_search_with_batches(s_old, [_make_batch("s_ist", "b_ist", "IST", "2027-02-09", "2027-02-12")])
            tmp_repo.save_search_with_batches(s_new, [_make_batch("s_lhr_cdg", "b_lhr", "LHR", "2027-02-01", "2027-02-04")])

            _save_offer_in_repo(
                tmp_repo,
                _build_offer("off_ist_2a", "s_ist", "imp_1", "IST", "2027-02-09", "2027-02-12", pax_2a.signature(), price_czk="5000", price_original="5000"),
            )
            _save_offer_in_repo(
                tmp_repo,
                _build_offer("off_lhr_fam", "s_lhr_cdg", "imp_2", "LHR", "2027-02-01", "2027-02-04", pax_fam.signature(), price_czk="9000", price_original="9000"),
            )
            _save_offer_in_repo(
                tmp_repo,
                _build_offer("off_lhr_wrong_pax", "s_lhr_cdg", "imp_3", "LHR", "2027-02-01", "2027-02-04", pax_2a.signature(), price_czk="4000", price_original="4000"),
            )

            searches = tmp_repo.list_searches(limit=50)
            offers_all = tmp_repo.list_offers()

            # Default (no search_id) must pick latest search (s_lhr_cdg), never "All"
            default_res = isolate_and_rank_for_search(searches, offers_all)
            self.assertEqual(default_res["filter_meta"]["selected_search_id"], "s_lhr_cdg")
            self.assertFalse(default_res["filter_meta"]["include_all"])
            self.assertEqual([o["offer_id"] for o in default_res["cheapest"]], ["off_lhr_fam"])
            self.assertEqual(default_res["filter_meta"]["pax_mismatch_excluded"], 1)

            # Explicit old search_id returns only s_ist offer
            old_res = isolate_and_rank_for_search(searches, offers_all, search_id="s_ist")
            self.assertEqual(old_res["filter_meta"]["selected_search_id"], "s_ist")
            self.assertEqual([o["offer_id"] for o in old_res["cheapest"]], ["off_ist_2a"])
            self.assertEqual(old_res["filter_meta"]["pax_mismatch_excluded"], 0)

            # Explicit include_all=True shows all saved searches
            all_res = isolate_and_rank_for_search(searches, offers_all, include_all=True)
            self.assertTrue(all_res["filter_meta"]["include_all"])
            self.assertEqual(len(all_res["cheapest"]), 3)

            if main_module is not None:
                with mock.patch.object(main_module, "repo", tmp_repo):
                    api_res = main_module.get_rankings()
                    self.assertEqual(api_res["filter_meta"]["selected_search_id"], "s_lhr_cdg")
                    self.assertEqual([o["offer_id"] for o in api_res["cheapest"]], ["off_lhr_fam"])
                    self.assertEqual(api_res["filter_meta"]["pax_mismatch_excluded"], 1)

    def test_criterion_3_unknown_scope_excluded_from_rankings(self) -> None:
        offers = [
            _build_offer("cheap_unknown", "s1", "b1", "LHR", "2027-02-01", "2027-02-04", "A2|C0[none]|IL0|IS0", price_czk="1200", price_original="1200", scope=PriceScope.UNKNOWN.value),
            _build_offer("per_pax", "s1", "b1", "LHR", "2027-02-01", "2027-02-04", "A2|C0[none]|IL0|IS0", price_czk="2500", price_original="2500", scope=PriceScope.PER_PASSENGER.value),
            _build_offer("verified_total", "s1", "b1", "LHR", "2027-02-01", "2027-02-04", "A2|C0[none]|IL0|IS0", price_czk="7400", price_original="7400", scope=PriceScope.TOTAL_ITINERARY.value),
        ]
        res = rank_offers(offers, value_per_hour_czk=400.0)
        self.assertEqual([o["offer_id"] for o in res["cheapest"]], ["verified_total"])
        self.assertEqual([o["offer_id"] for o in res["best_balance"]], ["verified_total"])
        self.assertEqual([o["offer_id"] for o in res["per_passenger_separate"]], ["per_pax"])
        excluded_ids = {e["offer_id"] for e in res["exclusions"]}
        self.assertIn("cheap_unknown", excluded_ids)
        self.assertIn("per_pax", excluded_ids)

    def test_criterion_4_dedup_quality_first_distinct_kept_and_history_preserved(self) -> None:
        """Identical flights collapse keeping better-quality older record; distinct flights remain separate."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_repo = FlightScoutRepository(Path(tmp) / "dedup.db")
            pax_sig = "A2|C0[none]|IL0|IS0"
            complete_older = _build_offer(
                "off_complete_old", "s1", "b1", "LHR", "2027-02-02", "2027-02-05", pax_sig,
                duration_min=260, outbound_duration_min=130, return_duration_min=130,
                outbound_stops=0, return_stops=0, needs_review=False,
                verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
                imported_at="2026-12-26T09:00:00Z", raw_excerpt="08:00-10:10 PRG-LHR",
            )
            incomplete_newer = _build_offer(
                "off_incomplete_new", "s1", "b2", "LHR", "2027-02-02", "2027-02-05", pax_sig,
                duration_min=None, outbound_duration_min=None, return_duration_min=None,
                outbound_stops=None, return_stops=None, needs_review=True,
                verification_status=VerificationStatus.USER_ENTERED.value,
                imported_at="2026-12-26T12:00:00Z", raw_excerpt="08:00-10:10 PRG-LHR",
            )
            distinct_evening = _build_offer(
                "off_distinct_pm", "s1", "b3", "LHR", "2027-02-02", "2027-02-05", pax_sig,
                duration_min=260, outbound_duration_min=130, return_duration_min=130,
                outbound_stops=0, return_stops=0, needs_review=False,
                imported_at="2026-12-26T11:00:00Z", raw_excerpt="18:30-20:40 PRG-LHR",
            )
            distinct_fnum = _build_offer(
                "off_distinct_fnum", "s1", "b4", "LHR", "2027-02-02", "2027-02-05", pax_sig,
                duration_min=260, outbound_duration_min=130, return_duration_min=130,
                outbound_stops=0, return_stops=0, needs_review=False,
                imported_at="2026-12-26T11:30:00Z", raw_excerpt="08:00-10:10 PRG-LHR",
                outbound_flight_numbers=["BA853"],
            )
            distinct_fnum_2 = _build_offer(
                "off_distinct_fnum_2", "s1", "b5", "LHR", "2027-02-02", "2027-02-05", pax_sig,
                duration_min=260, outbound_duration_min=130, return_duration_min=130,
                outbound_stops=0, return_stops=0, needs_review=False,
                imported_at="2026-12-26T11:35:00Z", raw_excerpt="08:00-10:10 PRG-LHR",
                outbound_flight_numbers=["BA855"],
            )

            for o in (complete_older, incomplete_newer, distinct_evening, distinct_fnum, distinct_fnum_2):
                _save_offer_in_repo(tmp_repo, o)

            # Raw SQLite history retains ALL 5 rows
            self.assertEqual(len(tmp_repo.list_offers()), 5)

            # Ranking collapses only complete_older + incomplete_newer (note: distinct_fnum vs distinct_fnum_2 stay separate)
            res = rank_offers([complete_older, incomplete_newer, distinct_evening], value_per_hour_czk=400.0)
            self.assertEqual(res["dedup_summary"]["raw_count"], 3)
            self.assertEqual(res["dedup_summary"]["unique_count"], 2)
            self.assertEqual(res["dedup_summary"]["duplicates_collapsed"], 1)
            cheapest_ids = {o["offer_id"]: o for o in res["cheapest"]}
            self.assertIn("off_complete_old", cheapest_ids)
            self.assertNotIn("off_incomplete_new", cheapest_ids)
            self.assertEqual(cheapest_ids["off_complete_old"]["duplicate_count"], 2)
            self.assertIn("off_distinct_pm", cheapest_ids)

            res_fn = rank_offers([distinct_fnum, distinct_fnum_2], value_per_hour_czk=400.0)
            self.assertEqual(res_fn["dedup_summary"]["unique_count"], 2)
            self.assertEqual(res_fn["dedup_summary"]["duplicates_collapsed"], 0)

        # Exclusions summary groups repeated identical exclusion reasons accurately
        dup_excl = [
            _build_offer("ex1", "s1", "b1", "CDG", "2027-02-01", "2027-02-04", "A2|C0[none]|IL0|IS0", duration_min=None, outbound_duration_min=None, return_duration_min=None, scope=PriceScope.UNKNOWN.value, raw_excerpt="07:00-08:45 PRG-CDG"),
            _build_offer("ex2", "s1", "b2", "CDG", "2027-02-01", "2027-02-04", "A2|C0[none]|IL0|IS0", duration_min=None, outbound_duration_min=None, return_duration_min=None, scope=PriceScope.UNKNOWN.value, raw_excerpt="14:00-15:45 PRG-CDG"),
        ]
        ex_res = rank_offers(dup_excl, value_per_hour_czk=400.0)
        self.assertEqual(len(ex_res["exclusions_summary"]), 1)
        self.assertEqual(ex_res["exclusions_summary"][0]["count"], 2)

    def test_criterion_5_airport_mismatch_saw_on_outbound_and_return(self) -> None:
        raw_out = "KAYAK\nTurkish Airlines PRG-SAW 3h 00m Nonstop US$220 round trip"
        offers_out, _ = parse_smart_import(
            raw_content=raw_out,
            input_format="text",
            source_hint="KAYAK",
            capture_date="2026-12-26",
            import_batch_id="imp_saw_out",
            origin_default="PRG",
            dest_default="IST",
        )
        self.assertEqual(len(offers_out), 1)
        self.assertTrue(offers_out[0].airport_mismatch)
        self.assertIn("SAW", offers_out[0].airport_mismatch_reason or "")
        self.assertIn("IST", offers_out[0].airport_mismatch_reason or "")

        raw_ret = "KAYAK\nPRG-IST 08:00-12:00 3h 00m\nSAW-PRG 14:00-16:00 3h 00m\nPegasus US$240 round trip"
        offers_ret, _ = parse_smart_import(
            raw_content=raw_ret,
            input_format="text",
            source_hint="KAYAK",
            capture_date="2026-12-26",
            import_batch_id="imp_saw_ret",
            origin_default="PRG",
            dest_default="IST",
        )
        self.assertEqual(len(offers_ret), 1)
        self.assertTrue(offers_ret[0].airport_mismatch)
        self.assertIn("SAW", offers_ret[0].airport_mismatch_reason or "")
        self.assertIn("IST", offers_ret[0].airport_mismatch_reason or "")

    def test_criterion_6_kayak_currency_scope_duration_and_noise_filters(self) -> None:
        # Bare '$' on KAYAK must NOT be assumed to be USD
        bare_offers, _ = parse_smart_import(
            raw_content="KAYAK\nAir France PRG-CDG 1h 50m Nonstop $221 per person",
            input_format="text",
            source_hint="KAYAK",
            capture_date="2026-12-26",
            import_batch_id="imp_kayak_bare",
            origin_default="PRG",
            dest_default="CDG",
        )
        self.assertEqual(len(bare_offers), 1)
        self.assertIsNone(bare_offers[0].currency_original)
        self.assertTrue(bare_offers[0].needs_review)
        self.assertTrue(any("ambiguous" in u for u in bare_offers[0].uncertain_fields))
        self.assertEqual(bare_offers[0].price_scope, PriceScope.PER_PASSENGER.value)

        # Explicit US$, CAD, AUD must be preserved accurately
        for token, expected_iso in (("US$154 pp", "USD"), ("CAD 210 per person", "CAD"), ("AUD 300 per person", "AUD")):
            offers, _ = parse_smart_import(
                raw_content=f"KAYAK\nLufthansa PRG-LHR 2h 10m Nonstop {token}",
                input_format="text",
                source_hint="KAYAK",
                capture_date="2026-12-26",
                import_batch_id=f"imp_{expected_iso}",
                origin_default="PRG",
                dest_default="LHR",
            )
            self.assertEqual(len(offers), 1, msg=f"Failed for {token}")
            self.assertEqual(offers[0].currency_original, expected_iso)
            self.assertEqual(offers[0].price_scope, PriceScope.PER_PASSENGER.value)

        # Round-trip card with 2 leg durations sums to total duration with layover_included='YES'
        rt_raw = (
            "KAYAK\n"
            "09:00 - 12:10 PRG-LHR 3h 10m Nonstop\n"
            "15:00 - 17:50 LHR-PRG 2h 50m Nonstop\n"
            "British Airways US$280 round trip"
        )
        rt_offers, _ = parse_smart_import(
            raw_content=rt_raw,
            input_format="text",
            source_hint="KAYAK",
            capture_date="2026-12-26",
            import_batch_id="imp_kayak_rt",
            origin_default="PRG",
            dest_default="LHR",
        )
        self.assertEqual(len(rt_offers), 1)
        self.assertEqual(rt_offers[0].outbound_duration_min, 190)
        self.assertEqual(rt_offers[0].return_duration_min, 170)
        self.assertEqual(rt_offers[0].total_journey_duration_min, 360)
        self.assertEqual(rt_offers[0].layover_included, "YES")

        # Ads, hotel promos, and <= $75 fee chips without duration are rejected
        noise_raw = (
            "Expedia Ad\nSave $25 on hotels near LHR\n\n"
            "KAYAK\n$25 carry-on bag fee\n\n"
            "KAYAK\n$50 checked baggage\n\n"
            "KAYAK\n$75 Air Serbia PRG-IST\n\n"
            "Hotel stay $120 / night"
        )
        noise_offers, _ = parse_smart_import(
            raw_content=noise_raw,
            input_format="text",
            source_hint="KAYAK",
            capture_date="2026-12-26",
            import_batch_id="imp_kayak_noise",
            origin_default="PRG",
            dest_default="IST",
        )
        self.assertEqual(noise_offers, [])

    def test_criterion_6_kiwi_filter_sidebar_and_expedia_ads_rejected(self) -> None:
        kiwi_raw = (
            "Kiwi.com\n"
            "Bags\nCabin baggage\nChecked baggage\nStops\nAny\nEUR 150\n\n"
            "Kiwi.com\nTurkish Airlines PRG-IST 2h 45m Direct EUR 189 total"
        )
        kw_offers, _ = parse_smart_import(
            raw_content=kiwi_raw,
            input_format="text",
            source_hint="Kiwi",
            capture_date="2026-12-26",
            import_batch_id="imp_kiwi_filter",
            origin_default="PRG",
            dest_default="IST",
        )
        self.assertEqual(len(kw_offers), 1)
        self.assertEqual(str(kw_offers[0].price_original), "189")
        self.assertEqual(kw_offers[0].currency_original, "EUR")

        exp_raw = (
            "Sponsored\nExpedia Ad\nSmartwings PRG-CDG 307 USD\n\n"
            "Expedia\nSmartwings PRG-CDG 307 USD 3h 45m"
        )
        exp_offers, _ = parse_smart_import(
            raw_content=exp_raw,
            input_format="text",
            source_hint="Expedia",
            capture_date="2026-12-26",
            import_batch_id="imp_exp_neutral",
            origin_default="PRG",
            dest_default="CDG",
        )
        self.assertEqual(len(exp_offers), 1)
        # No unproven assumption: Expedia 307 USD without scope label stays UNKNOWN
        self.assertEqual(exp_offers[0].price_scope, PriceScope.UNKNOWN.value)


if __name__ == "__main__":
    unittest.main()
