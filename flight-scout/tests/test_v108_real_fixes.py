"""Real-capture regression tests for Flight Scout v0.108 (derived from live v0.107 SQLite excerpts).

Covers:
1. Real Expedia accessibility-line card splitting ('Cheapest, Select Turkish Airlines flight, departing at...')
   separating PRG->IST cleanly from PRG->SAW and dropping 'Bundle & Save' promos.
2. Real KAYAK '1h 20m layover' duration stripping so 1-stop legs capture true leg durations
   (4h 35m + 4h 35m = 550 min, NOT 1h 20m + 4h 35m = 355 min).
3. Full-page single-adult round-trip KAYAK pricing (no 'total' / '/ person' label) classified as
   TOTAL_ITINERARY with explicit note, while pax=2 or standalone snippet stays UNKNOWN.
"""

from __future__ import annotations

import unittest
from decimal import Decimal

from app.models import PriceScope
from app.services.parsers import parse_smart_import


REAL_EXPEDIA_A11Y_CAPTURE = """Skip to main content
Shop travel
Open app
USD
•
Support
Filter by
Stops
From
Nonstop (6)
$164
Show less
Select your departure to Istanbul
Sort by
Recommended
Latest arrival
Cheapest, Select Turkish Airlines flight, departing at 9:30am, arriving at 2:20pm, priced at $164 Roundtrip per traveler. Nonstop.
9:30am
2:20pm
Prague (PRG) - Istanbul (IST)
Prague (P R G) - Istanbul (I S T)
Turkish Airlines
2h 50m • Nonstop
$164
$164
Roundtrip per traveler
Cheapest, Select Turkish Airlines flight, departing at 2:45pm, arriving at 7:30pm, priced at $164 Roundtrip per traveler. Nonstop.
2:45pm
7:30pm
Prague (PRG) - Istanbul (IST)
Prague (P R G) - Istanbul (I S T)
Turkish Airlines
2h 45m • Nonstop
$164
$164
Roundtrip per traveler
Select Pegasus Airlines flight, departing at 10:30am, arriving at 3:10pm, priced at $168 Roundtrip per traveler. Nonstop.
10:30am
3:10pm
Prague (PRG) - Istanbul (SAW)
Prague (P R G) - Istanbul (S A W)
Pegasus Airlines
2h 40m • Nonstop
$168
$168
Roundtrip per traveler
Bundle & Save in Istanbul!
Save up to $974 by booking flight + hotel
"""

REAL_KAYAK_A1_LAYOVER_CAPTURE = """Edit search form
Go to flights filters
Go to flights results section
Round-trip
Adana
Gaziantep
Mon 2/22 – Wed 2/24
1
USD
Filter flights
100% complete.
Go to next result
Best
10:45 am – 3:20 pm
Pegasus Airlines
1 stop
SAW
1h 20m layover, Istanbul Sabiha Gokcen
4h 35m
COV - GZT
5:10 am – 9:45 am
Pegasus Airlines
1 stop
SAW
1h 25m layover, Istanbul Sabiha Gokcen
4h 35m
GZT - COV
1
$152
Economy Cabin
Select
Go to next result
Cheapest
11:50 pm – 6:50 am+1
Pegasus Airlines
1 stop
SAW
3h 45m layover, Istanbul Sabiha Gokcen
7h 00m
COV - GZT
5:10 am – 9:45 am
Pegasus Airlines
1 stop
SAW
1h 25m layover, Istanbul Sabiha Gokcen
4h 35m
GZT - COV
1
$150
Economy Cabin
Select
"""


class TestV108RealFixes(unittest.TestCase):
    def test_real_expedia_a11y_cards_split_cleanly_without_saw_bleed(self) -> None:
        offers, recon = parse_smart_import(
            raw_content=REAL_EXPEDIA_A11Y_CAPTURE,
            input_format="text",
            source_hint="Expedia",
            capture_date="2026-12-29",
            import_batch_id="bat_v108_exp",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-09",
            ret_default="2027-02-11",
            passenger_signature="A2|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers), 3, f"Expected 3 Expedia cards, got {len(offers)}: {recon.warnings}")
        self.assertEqual([o.price_original for o in offers], [Decimal("164"), Decimal("164"), Decimal("168")])
        self.assertEqual(offers[0].destination_actual, "IST")
        self.assertFalse(offers[0].airport_mismatch)
        self.assertEqual(offers[1].destination_actual, "IST")
        self.assertFalse(offers[1].airport_mismatch)
        self.assertEqual(offers[2].destination_actual, "SAW")
        self.assertTrue(offers[2].airport_mismatch)
        for o in offers:
            self.assertEqual(o.currency_original, "USD")
            self.assertEqual(o.price_scope, PriceScope.PER_PASSENGER.value)

    def test_real_kayak_a1_strips_post_layover_durations_and_sets_single_adult_total(self) -> None:
        offers, recon = parse_smart_import(
            raw_content=REAL_KAYAK_A1_LAYOVER_CAPTURE,
            input_format="text",
            source_hint="KAYAK",
            capture_date="2026-12-29",
            import_batch_id="bat_v108_ky_a1",
            origin_default="COV",
            dest_default="GZT",
            dep_default="2027-02-22",
            ret_default="2027-02-24",
            passenger_signature="A1|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers), 2, f"Expected 2 KAYAK cards, got {len(offers)}: {recon.warnings}")

        best, cheapest = offers[0], offers[1]
        self.assertEqual(best.price_original, Decimal("152"))
        self.assertEqual(best.currency_original, "USD")
        self.assertEqual(best.price_scope, PriceScope.TOTAL_ITINERARY.value)
        self.assertEqual(best.outbound_duration_min, 275)
        self.assertEqual(best.return_duration_min, 275)
        self.assertEqual(best.total_journey_duration_min, 550)
        self.assertEqual(best.layover_included, "YES")
        self.assertFalse(best.airport_mismatch)

        self.assertEqual(cheapest.price_original, Decimal("150"))
        self.assertEqual(cheapest.outbound_duration_min, 420)
        self.assertEqual(cheapest.return_duration_min, 275)
        self.assertEqual(cheapest.total_journey_duration_min, 695)
        self.assertEqual(cheapest.price_scope, PriceScope.TOTAL_ITINERARY.value)

    def test_kayak_pax_2_without_total_label_stays_unknown(self) -> None:
        offers, _ = parse_smart_import(
            raw_content=REAL_KAYAK_A1_LAYOVER_CAPTURE,
            input_format="text",
            source_hint="KAYAK",
            capture_date="2026-12-29",
            import_batch_id="bat_v108_ky_a2",
            origin_default="COV",
            dest_default="GZT",
            dep_default="2027-02-22",
            ret_default="2027-02-24",
            passenger_signature="A2|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers), 2)
        for o in offers:
            self.assertEqual(o.price_scope, PriceScope.UNKNOWN.value)
            self.assertTrue(o.needs_review)


if __name__ == "__main__":
    unittest.main()
