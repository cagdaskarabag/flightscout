"""Real-capture regression tests derived from Linux Mint PRG -> IST v0.106 diagnostics.

Covers:
1. Real Kiwi.com full-page innerText with internal blank lines, Guarantee available (+1,207 Kc),
   mid-feed promo banners, and 'for 2 passengers' scope (plus mismatch protection).
2. Real KAYAK full-page innerText (75% complete loading header, explicit 'USD' header,
   standalone 'Ad' card skipped, real 'Select' cards parsed with '$243 total' preferred over
   '$122 / person', multi-line 'PRG\\n-\\nSAW' normalized and flagged as SAW vs IST mismatch,
   Hotels/Cars footer excluded).
3. Real Expedia full-page sidebar header isolated through 'Latest arrival' so cards below
   are never swallowed by _is_expedia_filter_block (while standalone bare '$' stays ambiguous).
"""

from __future__ import annotations

import unittest
from decimal import Decimal

from app.models import PriceScope, QualityLevel
from app.services.parsers import parse_smart_import


REAL_KIWI_CAPTURE = """Flights
Cars
Hotels
Magazine
Extras
Last minute
CZK
Help & support
Return
Economy
2
Passengers
0
0
From
Prague PRG
To
Istanbul IST
Departure
Return
Bags
Cabin baggage
Checked baggage
Stops
Any
Direct
Up to 1 stop
Up to 2 stops
16 Feb - 19 Feb
9,308\u00a0Kč
17 Feb - 20 Feb
7,910\u00a0Kč
Best
9,309\u00a0Kč · 5h 25m
Cheapest
7,958\u00a0Kč · 12h 35m
Fastest
9,309\u00a0Kč · 5h 25m
Other options
AI Mode

Outbound

14:45
2h 45m
19:30
PRG

Direct

IST

Inbound

13:10
2h 40m
13:50
IST

Direct

PRG

2

2

0

Guarantee available
+1,207\u00a0Kč

9,309\u00a0Kč

for 2 passengers

Select

Outbound

09:30
2h 50m
14:20
PRG

Direct

IST

Inbound

13:10
2h 40m
13:50
IST

Direct

PRG

2

2

0

Guarantee available
+1,207\u00a0Kč

7,910\u00a0Kč

for 2 passengers

Select
Kiwi.com Guarantee

The ultimate travel package designed to ensure a hassle-free trip.

Discover more

Outbound

19:20
2h 45m
00:05
+1
PRG

Direct

IST

Inbound

13:10
2h 40m
13:50
IST

Direct

PRG

2

2

0

Guarantee available
+1,207\u00a0Kč

9,372\u00a0Kč

for 2 passengers

Select
AI Mode
BETA
Plan your trip by chatting with our AI trip planner
Pricing table
Price trends
Feedback
"""


REAL_KAYAK_CAPTURE = """Edit search form
Go to flights filters
Go to flights results section
Ask AI
Round-trip
Prague
Istanbul
Tue 2/16 – Fri 2/19
2
USD
75% complete.
Save up to 25% more with Price Alerts.
Track prices
Smart Filters
Filter flights
504 of 1521 flights
Stops
Nonstop
$149
1 stop
$200
2+ stops
$595
Airlines
Pegasus Airlines
$149
Turkish Airlines
$159
Best
$159
Cheapest
$149
Quickest
$180
Go to next result
Go to price section
Go to result details
Find Great Deals on Flights
10:30 am – 3:10 pm
Pegasus Airlines
nonstop
2h 40m
PRG
-
SAW
8:50 am – 9:35 am
Pegasus Airlines
nonstop
2h 45m
SAW
-
PRG
Ad
0
$149
/ person
$298 total
Light
Booking.com
View deal
Go to next result
Go to previous result
Go to price section
Go to result details
Compare
Best
9:30 am – 2:20 pm
Turkish Airlines
nonstop
2h 50m
PRG
-
IST
5:25 pm – 6:00 pm
Turkish Airlines
nonstop
2h 35m
IST
-
PRG
1
0
$159
/ person
$317 total
EcoFly
Select
Go to next result
Go to previous result
Go to price section
Go to result details
Compare
Cheapest
10:30 am – 3:10 pm
Pegasus Airlines
nonstop
2h 40m
PRG
-
SAW
11:10 am – 12:05 pm
AJet
nonstop
2h 55m
SAW
-
PRG
0
0
$131
/ person
$261 total
Economy Cabin
Select
Find stays
Example Hotel Istanbul
Very good 8.9
$40
/ night
Find cars
Small
Medium
"""


REAL_EXPEDIA_FULLPAGE_WITH_CARDS = """Skip to main content
Shop travel
Open app
USD
•
List your property
Support
Trips
Change your search
Roundtrip
One-way
Dates
Thu, Feb 18 - Sun, Feb 21
Travelers, Cabin class
2 travelers, Economy
Filter by
Stops
From

Nonstop (6)

$164

1 Stop (45)

$192
Airlines
From

Turkish Airlines (42)

$164

LOT-Polish Airlines (20)

$213
Show less
Preferred class

Basic economy (90)

$164
Travel and baggage
Seat choice included
$251
Carry-on bag included
$164
Refundable fare
$315
Changes included
$251
Total travel time
Under 28h
Departure time in Prague
Morning
(5:00am - 11:59am)
Show less
Select your departure to Istanbul
Flexible dates: Price comparison for nearby dates
Thu, Feb 18
$164
Departing flights
How our sort order and personalized savings work
Sort by
Recommended
Price: low to high
Earliest arrival
Latest arrival
9:30am - 2:20pm
Turkish Airlines
2h 50m (Nonstop)
PRG - IST
$164 roundtrip per traveler
2:25pm - 7:05pm
Pegasus Airlines
2h 40m (Nonstop)
PRG - SAW
$180 roundtrip per traveler
"""


class TestV107LiveCaptures(unittest.TestCase):
    def test_real_kiwi_prg_ist_capture_parses_all_three_cards(self) -> None:
        offers, recon = parse_smart_import(
            raw_content=REAL_KIWI_CAPTURE,
            input_format="text",
            source_hint="Kiwi",
            capture_date="2026-12-29",
            import_batch_id="bat_v107_kiwi_live",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-16",
            ret_default="2027-02-19",
            passenger_signature="A2|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers), 3, f"Expected 3 Kiwi cards, got {len(offers)}: {recon.warnings}")
        prices = [o.price_original for o in offers]
        self.assertEqual(prices, [Decimal("9309"), Decimal("7910"), Decimal("9372")])
        for o in offers:
            self.assertEqual(o.currency_original, "CZK")
            self.assertEqual(o.price_scope, PriceScope.TOTAL_ITINERARY.value)
            self.assertEqual(o.origin_actual, "PRG")
            self.assertEqual(o.destination_actual, "IST")
            self.assertEqual(o.outbound_stops, 0)
            self.assertEqual(o.return_stops, 0)
            self.assertEqual(o.layover_included, "YES")
            self.assertFalse(o.airport_mismatch)
            # Kiwi text cards omit airline logos -> honestly Unknown, PARTIALLY_VERIFIED
            self.assertEqual(o.outbound_airline, "Unknown")
            self.assertEqual(o.quality_level, QualityLevel.PARTIALLY_VERIFIED.value)
        self.assertEqual(offers[0].total_journey_duration_min, 325)

    def test_kiwi_pax_mismatch_keeps_scope_unknown(self) -> None:
        offers, _ = parse_smart_import(
            raw_content=REAL_KIWI_CAPTURE,
            input_format="text",
            source_hint="Kiwi",
            capture_date="2026-12-29",
            import_batch_id="bat_v107_kiwi_pax_mismatch",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-16",
            ret_default="2027-02-19",
            passenger_signature="A1|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers), 3)
        for o in offers:
            self.assertEqual(o.price_scope, PriceScope.UNKNOWN.value)
            self.assertTrue(o.needs_review)

    def test_real_kayak_prg_ist_capture_skips_ad_and_parses_totals_and_saw_mismatch(self) -> None:
        offers, recon = parse_smart_import(
            raw_content=REAL_KAYAK_CAPTURE,
            input_format="text",
            source_hint="KAYAK",
            capture_date="2026-12-29",
            import_batch_id="bat_v107_kayak_live",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-16",
            ret_default="2027-02-19",
            passenger_signature="A2|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers), 2, f"Expected 2 non-ad KAYAK cards, got {len(offers)}: {recon.warnings}")
        self.assertTrue(any("75% complete" in w for w in recon.warnings))

        tk, pc = offers[0], offers[1]
        self.assertEqual(tk.price_original, Decimal("317"))
        self.assertEqual(tk.currency_original, "USD")
        self.assertEqual(tk.price_scope, PriceScope.TOTAL_ITINERARY.value)
        self.assertEqual(tk.outbound_airline, "Turkish Airlines")
        self.assertEqual(tk.destination_actual, "IST")
        self.assertFalse(tk.airport_mismatch)
        self.assertEqual(tk.total_journey_duration_min, 325)
        self.assertEqual(tk.layover_included, "YES")

        self.assertEqual(pc.price_original, Decimal("261"))
        self.assertEqual(pc.currency_original, "USD")
        self.assertEqual(pc.price_scope, PriceScope.TOTAL_ITINERARY.value)
        self.assertEqual(pc.outbound_airline, "Pegasus Airlines")
        self.assertEqual(pc.return_airline, "AJet")
        self.assertEqual(pc.destination_actual, "SAW")
        self.assertTrue(pc.airport_mismatch)
        self.assertEqual(pc.total_journey_duration_min, 335)

    def test_real_expedia_sidebar_isolated_and_header_usd_resolved(self) -> None:
        offers, recon = parse_smart_import(
            raw_content=REAL_EXPEDIA_FULLPAGE_WITH_CARDS,
            input_format="text",
            source_hint="Expedia",
            capture_date="2026-12-29",
            import_batch_id="bat_v107_exp_live",
            origin_default="PRG",
            dest_default="IST",
            dep_default="2027-02-18",
            ret_default="2027-02-21",
            passenger_signature="A2|C0[none]|IL0|IS0",
        )
        self.assertEqual(len(offers), 2, f"Expected 2 Expedia cards, got {len(offers)}: {recon.warnings}")
        self.assertEqual(offers[0].price_original, Decimal("164"))
        self.assertEqual(offers[0].currency_original, "USD")
        self.assertEqual(offers[0].price_scope, PriceScope.PER_PASSENGER.value)
        self.assertEqual(offers[0].outbound_airline, "Turkish Airlines")
        self.assertFalse(offers[0].airport_mismatch)
        self.assertEqual(offers[1].price_original, Decimal("180"))
        self.assertEqual(offers[1].destination_actual, "SAW")
        self.assertTrue(offers[1].airport_mismatch)


if __name__ == "__main__":
    unittest.main()
