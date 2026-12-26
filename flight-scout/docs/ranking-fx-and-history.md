# FX Conversion, Ranking & Price History

Flight Scout uses exact `Decimal` currency arithmetic, keyless public central-bank feeds, strict `price_scope` isolation, and snapshot-based historical matching.

---

## 1. Keyless Central-Bank FX Conversion (`app/services/fx.py`)

Zero API keys or paid currency feeds are used. Every FX rate tracks `currency`, `czk_per_unit` (quantized to `0.000001`), `source`, `rate_date`, and `fetched_at`.

### Feed Priority

1. **Primary — Czech National Bank (CNB):**
   - Fetches `daily.txt` from `https://www.cnb.cz/en/financial-markets/foreign-exchange-market/central-bank-exchange-rate-fixing/central-bank-exchange-rate-fixing/daily.txt` (`8s` timeout).
   - Supports both English (`23 Dec 2026 #246`) and Czech (`24.12.2026 #246`) headers and divides `Rate / Amount` accurately (e.g., `100 JPY` or `1 EUR`).
2. **Fallback — European Central Bank (ECB):**
   - Fetches `https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml` if CNB is unreachable.
   - Derives `CZK per 1 unit` via cross-rate `(CZK_per_EUR / units_per_EUR)` quantized to 6 decimals.
3. **Cache & Manual Override:**
   - Rates persist in SQLite table `fx_rates` with a `18`-hour freshness TTL (`FX_CACHE_TTL_HOURS = 18`).
   - During imports (`_run_import_pipeline`), `convert_to_czk(..., allow_network=False)` reads **only** the local SQLite cache (even if stale, preserving `rate_date` and `fetched_at`). Missing currencies are never guessed — the offer flags `price_czk (missing FX rate)` in `uncertain_fields`.
   - Click **Refresh CNB/ECB Rates** in Tab **4. History & Sources** (`POST /api/fx/refresh`) or save an explicit manual rate via `POST /api/fx/manual`.

---

## 2. Scope-Safe CZK Ranking Engine (`app/services/ranking.py`)

Rankings (`GET /api/rankings?search_id=...&value_per_hour=400`) partition offers strictly by `price_scope` and duration completeness:

| Category | Inclusion Criteria | Sort Key |
| :--- | :--- | :--- |
| **Cheapest** | `price_scope == "TOTAL_ITINERARY"` AND `price_czk` is present | Ascending `price_czk` |
| **Fastest** | `total_journey_duration_min` is verified (`> 0`, layovers included) | Ascending `total_journey_duration_min` |
| **Best Balance** | Both `TOTAL_ITINERARY` `price_czk` **and** verified `total_journey_duration_min` exist | Ascending `balance_score_czk` |
| **Per-Passenger Separate** | `price_scope == "PER_PASSENGER"` | Ascending `price_czk` (surfaced separately) |
| **Exclusions** | Missing scope (`UNKNOWN`), missing FX rate, `PER_PASSENGER`, or missing total duration | Listed with explicit `reasons[]` |

### Best Balance Formula

$$\text{balance\_score\_czk} = \text{price\_czk} + \left(\frac{\text{total\_journey\_duration\_min}}{60.0} \times \text{value\_per\_hour\_czk}\right)$$

- Default `value_per_hour_czk`: `400.0` (configurable `0`–`10000` CZK/h in Search Plan or Tab 3).
- `PER_PASSENGER` rows are **never** multiplied by passenger count to fabricate family totals because infant/child tax rules vary by carrier.

---

## 3. Comparable Itinerary Price History (`app/services/matching.py`)

When offers are imported, each new `FlightOffer` is compared against all previously stored offers (excluding its own `import_batch_id`) to classify historical price changes honestly:

### Match Classification Rules

1. **`NON_COMPARABLE`** — Returned immediately if **any** hard requirement differs:
   - `origin_actual` or `destination_actual` differs
   - `departure_date` or `return_date` differs
   - Known `passenger_signature` differs (both non-`Unknown`)
   - `price_scope` differs or is `UNKNOWN` (prevents mixing `PER_PASSENGER` and `TOTAL_ITINERARY` prices)
2. **`EXACT`** — Same hard criteria **plus** matching outbound/return airlines, sorted outbound/return flight numbers, outbound/return stops, `baggage_info`, `fare_conditions`, complete passenger signatures, and non-`Unknown` carrier/flight metadata.
   - Computes `price_delta_czk` quantized to `Decimal("0.01")` and `duration_delta_min`.
3. **`APPROXIMATE`** — Same airports, dates, passengers, and `price_scope`, with one or more soft metadata differences (e.g., different return airline, missing flight numbers, or baggage difference). Every difference is recorded in `reasons_json` so approximate matches are never presented as exact price changes.

Candidate selection (`match_offer_against_history`) strictly prioritizes `EXACT` > fewest-diff `APPROXIMATE` > `NON_COMPARABLE` (preferring same destination).
