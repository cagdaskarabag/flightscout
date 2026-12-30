# Flight Scout — Data Quality, FX & Ranking Specification

> **Version covered:** `0.110`
> **Last verified:** `2026-12-29`
> **Source of truth:** `app/services/parsers.py`, `app/services/fx.py`, `app/services/ranking.py`, `app/services/matching.py`, `app/services/airports.py`, `app/services/export_report.py`
> **Related docs:** [`DATA_MODEL.md`](DATA_MODEL.md) · [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md) · [`DECISIONS.md`](DECISIONS.md)

---

## 1. Guiding Principle

Flight Scout treats missing or ambiguous flight metadata as **unknown — never guessed**. A ranking showing fewer results (even `0` in **Fastest**) is always preferred over a table polluted by mixed per-person/family prices, fabricated durations, or self-compared historical deltas.

---

## 2. Parsing & Normalization Pipeline (`app/services/parsers.py`)

Both visible Auto-Run captures and Tab 2 Smart Imports execute `_run_import_pipeline()`:

1. **Format Handling:** `text`, `html` (via `strip_html_safely()`, stripping `<script>`, `<style>`, `<noscript>`, `<svg>`, `<template>`), `csv`, `json`. Hard limit: `2 MiB`.
2. **Source Detection:** Identifies **Google Flights**, **Skyscanner**, **KAYAK**, **Kiwi**, **Expedia**, **Airline Direct**, or **Generic Text** using URL/content heuristics.
3. **Ad & Noise Filtering:** Rejects ad/sponsored blocks on KAYAK and Expedia, hotel/car promo clutter on Skyscanner, and filter sidebars on Kiwi.
4. **Reconciliation (No Silent Drops):** Tracks `candidate_blocks_detected`, `parsed_offers_count`, `needs_review_count`, `unparseable_blocks`, and `warnings`. Writes a redacted diagnostic excerpt (`≤ 64 KiB`) whenever `unparseable_blocks` exist, `needs_review_count > 0`, or `parsed_offers_count == 0`.
5. **Airport Mismatch Detection:** Compares requested IATA vs actual itinerary airports (e.g., searching `IST` and receiving `SAW` Sabiha Gökçen sets `airport_mismatch = True` and records `airport_mismatch_reason`).
6. **Airport Catalog Guidance (`app/services/airports.py:77-78`):** `COV` (Çukurova International Airport) is marked `primary=True` for Adana/Mersin queries; former `ADA` (Adana Şakirpaşa Airport) is marked `primary=False` with a closed-airport warning.

### Strict Price Scope, Currency & Noise Filtering Rules (`v0.104`–`v0.106`)

| Rule | Behavior Implemented |
| :--- | :--- |
| **Trip-type phrases (`KI-002`, `v0.104`)** | `"round trip"`, `"roundtrip"`, and `"zpáteční"` alone do **NOT** prove `TOTAL_ITINERARY`; without explicit total wording (`total`, `for all`, `round trip total`, `total price`, `celkem`, `celková cena`, `toplam`), `price_scope` stays `UNKNOWN`. |
| **Google Flights same-page header guard (`v0.104`–`v0.106`)** | `Prices include required taxes + fees for N passengers|adults` promotes `UNKNOWN` → `TOTAL_ITINERARY` **only** when extracted from the **exact same page text being parsed** (`source_name == "Google Flights"`) **and** either `N` matches the offer's `passenger_signature` total or the paste has `passenger_signature = Unknown`. Singular `"1 adult"` added in `v0.105` (live-verified `60/60`); `"for 1 passenger"` singular wording fixed in `v0.106`; mismatched `N` stays `UNKNOWN` (`UNVERIFIED`). |
| **Google Flights glued carriers (`v0.106`)** | `_normalize_google_flights_glued_text()` splits concatenated carrier names (e.g. `VuelingIberia` → `Vueling Iberia`, `LufthansaSwiss` → `Lufthansa Swiss`). |
| **Skyscanner Czech total (`v0.105`)** | `"celková cena"` / `"celkova cena"` recognized in both `_parse_price_scope()` and `SKY_CZ_TOTAL_RE`. |
| **Bare `$` currency (`KI-003`, `v0.104`)** | Bare `$` is **never** guessed as `"USD"` on any provider (including Expedia); `currency_original` stays `None` (`UNVERIFIED`, excluded from rankings). Explicit `US$` / `USD` / `CAD` / `AUD` codes are preserved. |
| **KAYAK loading/header/ad filter (`v0.105`)** | Rejects `"% complete. Loading"`, `"Edit search form"`, `"Go to flights filters"`, `"Go to flights results section"`, `"Smart Filters"`, `"paid placement"`, `"Book your flight to unlock more savings"`, and `"save up to N% when you add a hotel"` blocks; `auto_runner.py` waits past `<100% complete` / `complete. loading`. |
| **Expedia sidebar/count/header filter (`v0.105`–`v0.106`)** | Rejects `"Travel and baggage ... Seat choice included ..."` filter sidebar blocks, standalone `Airline (count)` rows, and (`v0.106`) top header chrome (`"Show less"` + `"Select your departure"` + `"Flexible dates"` / `"Sort by"` / `"How our sort order"` / `"Departing flights"`). |
| **Kiwi guarantee/badge add-on filter (`v0.105`)** | `_ADDON_FEE_RE` covers `Kč`/`CZK`/`GBP`/`£` (`+1,019 Kč`); rejects `"Guarantee available +N Kč"` and standalone `"Self-transfer Verified by ..."` badges lacking route/duration. |
| **Case-insensitive `UNKNOWN` (`v0.104`)** | `classify_offer_quality()` and `rank_offers()` normalize `currency_original`, `price_scope`, `passenger_signature`, and `quality_level` with `.strip().upper()`. |
| **Horizontal-only price regex & overlap guard (`v0.110`)** | `PRICE_PATTERNS` uses horizontal whitespace only (`_HS = r"[ \t\u00a0\u202f]"`) including narrow NBSP `\u202f`; `parse_decimal_safe()` strips `\u202f`; `_parse_price()` discards suffix-currency matches overlapping a prefix-currency match (stops `1\n0\nCZK 6,045` / `10 CZK 6,045` → `10 CZK`). |
| **US / North American & intl carriers (`v0.110`)** | `KNOWN_AIRLINES` includes major US/North American & international carriers (`American Airlines`, `Delta`, `United`, `JetBlue`, `Alaska`, `Southwest`, `Spirit`, `Frontier`, etc.) with negative lookaheads blocking `United States/Kingdom/Arab/Nations`, `Spirit of/level`, and `Alaska time/zone/cruise`. |
| **Export durations & leg clock times (`v0.110`)** | `export_report.py` formats real durations (no raw `BOTH_LEGS` / `OUTBOUND_ONLY`) and reads `outbound_times_display` / `return_times_display` for both AI prompt and Shareable HTML export. |

### Remaining Live Parser Limitations

| Area | Behavior Observed | Risk / Impact |
| :--- | :--- | :--- |
| Pre-`v0.105` SQLite history & Kiwi (`KI-001`) | Existing `v0.103`/`v0.104` DB rows stay intact (including old Expedia sidebar & KAYAK loading captures). Kiwi remains unchecked by default until a real live capture arrives. | Old historical rows may still appear in unfiltered `spot_check.py`; `v0.105` prevents *new* noise rows from being imported. Live `v0.105` re-check pending. |

---

## 3. Quality Levels & URL Types (`v0.102+`)

| Field | Values | Meaning |
| :--- | :--- | :--- |
| `quality_level` | `VERIFIED` | Core fields parsed cleanly (`needs_review == 0`, reliable metadata). |
| `quality_level` | `PARTIAL` | Usable parsed data with minor uncertain/incomplete metadata. |
| `quality_level` | `UNVERIFIED` | Critical ambiguity (missing scope/currency/route/mismatch/parse doubts). Excluded from **Fastest** and **Best Balance**. |
| `source_url_type` | `DIRECT_OFFER`, `SEARCH_URL`, `NONE` | Distinguishes direct booking/offer links from search-results URLs (legacy non-empty URLs backfilled as `SEARCH_URL`). |

---

## 4. Price Scope Rules

| `price_scope` | Meaning | Ranking Treatment |
| :--- | :--- | :--- |
| `TOTAL_ITINERARY` | Price covers **all passengers for the whole round trip**. | Eligible for **Cheapest**; eligible for **Fastest** / **Best Balance** if other gates pass. |
| `PER_PASSENGER` | Price is for **one traveler only**. | **Never multiplied** by passenger count. Shown separately in **Per-Passenger Offers (Shown Separately)** and excluded from **Cheapest**, **Fastest**, and **Best Balance**. |
| `UNKNOWN` | Source did not clearly state total vs per-person. | Excluded from all official rankings until confirmed via `PATCH /api/offers/{offer_id}`. |

---

## 5. Keyless FX Conversion (`app/services/fx.py`)

- **Primary:** Czech National Bank (CNB) `daily.txt` (`8s` timeout). Supports EN and CS date headers and scales `Rate / Amount` accurately (e.g., `100 JPY`).
- **Fallback:** European Central Bank (ECB) `eurofxref-daily.xml`, deriving CZK cross-rate `(CZK_per_EUR / units_per_EUR)` quantized to `0.000001`.
- **Identity:** `CZK` → `fx_source = "IDENTITY"`, rate `1.000000`.
- **Offline Safety During Import:** `_run_import_pipeline()` calls `convert_to_czk(..., allow_network=False)`. Missing FX rates leave `price_czk = None` and record `price_czk (missing FX rate)` in `uncertain_fields` rather than guessing or hanging.
- **Cache TTL:** `FX_CACHE_TTL_HOURS = 18`. Stale cached rates remain usable with transparent `rate_date` and `fetched_at` metadata. Manual overrides store `source = "MANUAL"`.

---

## 6. Duration & Outbound/Return Display Rules (`v0.103`)

- Single-leg durations are **never** doubled or falsely treated as total round-trip duration.
- `_duration_status()` & `_extract_display_leg_times()` format durations explicitly:
  - Both legs verified (incl. layovers): `Total journey: 5h 30m`
  - Only outbound verified: `1h 15m (Outbound only)`
  - Only return verified: `1h 15m (Return only)`
  - Missing / unusable: `Unavailable`
- Ambiguous leg timestamps that cannot be confidently attributed to outbound vs return are NOT forced onto the wrong leg.

---

## 7. Deduplication Strategy (`deduplicate_offers()` in `app/services/ranking.py:580`)

Before ranking tables are computed, duplicate captures of the same flight are collapsed to **one representative row** (`duplicate_count` rendered as `×N`):
- Uses `_base_flight_key()` and `_compatible_same_flight()`.
- Keeps the **highest-quality copy** using `_offer_quality_key()`.
- Distinct departure/return times or flight numbers remain separate rows.
- **Zero raw data loss:** All raw captures remain intact inside SQLite (`offers`, `import_batches`, `offer_matches`).

---

## 8. Ranking Eligibility Decision Matrix (`rank_offers()`, `app/services/ranking.py:640-725`)

| Gate Condition | **Cheapest** *(tightened `v0.104`)* | **Fastest** *(strict `v0.103+`)* | **Best Balance** | **Per-Passenger Separate** |
| :--- | :---: | :---: | :---: | :---: |
| `price_scope == TOTAL_ITINERARY` | Required | Required | Required | Excluded (`== PER_PASSENGER`) |
| `price_czk is not None` | Required | Required | Required | Optional (shown in native/CZK) |
| `not airport_mismatch` | Required | Required | Required | Shown with `AIRPORT MISMATCH` badge |
| `currency_original` valid (`not "" / "UNKNOWN"`, case-insensitive) | **Required (`v0.104`)** | Required | Required | Shown |
| `quality_level != "UNVERIFIED"` (case-insensitive) | **Required (`v0.104`)** | Required | Required | Shown |
| `outbound_duration_min > 0` AND `return_duration_min > 0` | **Optional** | Required | Required | Not required |
| `total_journey_duration_min > 0` AND `layover_included != "NO"` | **Optional** | Required | Required | Not required |
| **Sort Key** | Asc `price_czk` | Asc `total_journey_duration_min` | Asc `balance_score_czk` | Asc `price_czk` |

> **Separation principle (`v0.104`):** `Cheapest` protects **price correctness** (durations stay optional so verified total-price offers remain rankable even when duration is missing). `Fastest` and `Best Balance` protect **both price and duration correctness**. `spot_check.py --cheapest-eligible` mirrors the exact `Cheapest` gate in read-only mode.

### Best Balance Formula

$$\text{balance\_score\_czk} = \text{price\_czk} + \left(\frac{\text{total\_journey\_duration\_min}}{60.0} \times \text{value\_per\_hour\_czk}\right)$$

- Default `value_per_hour_czk`: `400.0` (range `0`–`10000`).
- **Concrete Example:** A round-trip flight costing `4,250 CZK` with `5h 55m` (`355 min` = `5.9167h`) total duration at `400 CZK/h` scores:
  `4250 + (355 / 60.0) × 400 = 4250 + 2366.67 = 6,617 CZK` (matching [`images/03-compare-rankings-v0103.png`](images/03-compare-rankings-v0103.png)).

### Why `Fastest Eligible = 0` Is Valid (`v0.103`)
In the real-world `v0.103` `PRG → IST` run (`176` unique offers, `42` `cheapest_eligible`, `9` `per_passenger`, `134` `needs_review`), **`fastest_eligible` legitimately evaluated to `0`** because no `TOTAL_ITINERARY` offer carried verified outbound + return + total durations without `UNVERIFIED` status.

---

## 9. Historical Price Comparison — 9 Strict Rules (`_find_historical_comparison()`, `app/services/ranking.py:212-360`)

To eliminate misleading inline deltas observed in `v0.102` (such as `-4,468 CZK`, `+2,177 CZK`, `-8,954 CZK`), an earlier snapshot is eligible **only if ALL 9 rules pass**; otherwise UI displays **`No comparable price history`**:

1. **Matching Provider/Source:** Normalized `source_name` must match.
2. **No Airport Mismatch:** Neither current nor previous offer may have `airport_mismatch`.
3. **Matching Passenger Signature:** Exact non-`Unknown` `passenger_signature` match.
4. **Matching Dates:** Exact `departure_date` and `return_date` match (and strictly earlier timestamp `prev_ts < curr_ts`).
5. **Matching Stops:** Exact `outbound_stops` and `return_stops` match (blocks conflicts AND blocks `int` vs `None`).
6. **Compatible Airlines & Flight Numbers:** When known on both sides, outbound airline, return airline, sorted outbound flight numbers, and sorted return flight numbers must match.
7. **Compatible Leg Times & Duration Tolerance:** When leg times are extracted on both offers, they must match; when total duration exists on both, `|delta| <= 60 min`.
8. **Valid Price, Currency & Matching Scope:** Both require non-null `price_czk`, non-`UNKNOWN` currency, non-`UNKNOWN` `price_scope`, and identical `price_scope`.
9. **Separate Import Batch & Separate Auto-Run Session:**
   - Rejects identical `import_batch_id`.
   - Rejects identical non-null `autorun_run_id` *(even across midnight UTC)*.
   - **Conservative legacy fallback:** When either row lacks `autorun_run_id` and both share `search_id`, blocks comparisons within **6 hours** OR on the **same UTC calendar date**.

Candidate ranking selects: `EXACT` before `APPROXIMATE`, same airline first, then most recent earlier snapshot.

### Native Currency vs. FX-Rate Separation (`app/services/matching.py`)
`offer_matches` separates airline ticket price movement from exchange-rate drift by storing `currency_original`, `previous_price_original`, `new_price_original`, `original_price_delta`, `previous_fx_rate`, `new_fx_rate`, `fx_changed`, and `price_change_note`.

---

## 10. Provider Reliability Snapshot (Observed `v0.107`–`v0.109` Evidence)

| Provider | Deep-Link Support | Observed Real-World Behavior (`PRG → IST`, `AMS → BER`, `JFK → LAS`) |
| :--- | :--- | :--- |
| **Google Flights** | Natural-language `?q=` hint + `curr=CZK&hl=en` | Reliable capture (`30–39` offers on `PRG→IST`); `v0.110` fixes `10 CZK` cross-line/overlap misparse & missing US carriers seen on `JFK→LAS`. |
| **KAYAK** | Exact path dates + `adults`, child ages, `1L`/`1S` infants | High yield (`250` offers on `PRG→IST`); strong price agreement (`172 USD` on `AMS→BER`, `255–267 USD` on `JFK→LAS`); elevated `needs_review` on multi-stop cards. |
| **Expedia** | Exact `leg1`/`leg2` dates + passengers (`inftinlap` flag) | Yield improved `5 → 45 → 125` offers on `PRG→IST` (`v0.107`–`v0.109`); strong agreement with KAYAK (`172 USD`, `257–267 USD`). |
| **Skyscanner** | `skyscanner.cz` exact dates + `adultsv2` / `childrenv2` | Frequent CAPTCHA wall (link 1 blocked, remaining links cleanly auto-cooldown skipped). |
| **Kiwi** | `/deep` exact dates + `currency=CZK` | Improved to `15–17` offers on `v0.107`–`v0.108` `PRG→IST`; stays unchecked by default for manual opt-in. |
