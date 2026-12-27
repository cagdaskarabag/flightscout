# Flight Scout — Data Quality, FX & Ranking Specification

> **Version covered:** `0.103`
> **Last verified:** `2026-12-27`
> **Source of truth:** `app/services/parsers.py`, `app/services/fx.py`, `app/services/ranking.py`, `app/services/matching.py`, `app/services/airports.py`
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

### Known Parser Heuristics & Limitations (Recorded — NOT Changed in Docs Task)

| File & Line | Behavior Observed in Code | Risk / Impact |
| :--- | :--- | :--- |
| `app/services/parsers.py:286` (`_parse_price_scope`) | Matches `"round trip"`, `"roundtrip"`, and `"zpáteční"` as `TOTAL_ITINERARY`. | Those phrases describe **trip type**, not necessarily whether a multi-traveler price is total family fare vs per-passenger. |
| `app/services/parsers.py:163-165` (`_match_price_token`) | Infers bare `$` as `"USD"` specifically when `source_name == "Expedia"` (adding an `uncertain_fields` note). | On non-US Expedia locales bare `$` could be CAD/AUD; KAYAK and other providers keep bare `$` as `None`. |
| Real-world `v0.103` `PRG → IST` run | Kiwi returned `0` offers on `5/5` links; Expedia flagged `15/16` and `12/13` offers `needs_review`; KAYAK flagged `65/65` on link 1. | Provider DOM changes and missing scope/currency markers drive high manual-review rates and low Kiwi yield. |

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

| Gate Condition | **Cheapest** | **Fastest** *(strict `v0.103`)* | **Best Balance** | **Per-Passenger Separate** |
| :--- | :---: | :---: | :---: | :---: |
| `price_scope == TOTAL_ITINERARY` | Required | Required | Required | Excluded (`== PER_PASSENGER`) |
| `price_czk is not None` | Required | Required | Required | Optional (shown in native/CZK) |
| `not airport_mismatch` | Required | Required | Required | Shown with `AIRPORT MISMATCH` badge |
| `currency_original` valid (`not "" / "UNKNOWN"`) | **Not checked** *(see note below)* | Required | Required | Shown |
| `quality_level != "UNVERIFIED"` | **Not checked** *(see note below)* | Required | Required | Shown |
| `outbound_duration_min > 0` AND `return_duration_min > 0` | Not required | Required | Required | Not required |
| `total_journey_duration_min > 0` AND `layover_included != "NO"` | Not required | Required | Required | Not required |
| **Sort Key** | Asc `price_czk` | Asc `total_journey_duration_min` | Asc `balance_score_czk` | Asc `price_czk` |

> **Discrepancy noted (`app/services/ranking.py:661-665, 699-700`):** `cheapest_eligible` checks `has_total_czk` (`price_scope == TOTAL_ITINERARY`, `price_czk is not None`, `not airport_mismatch`) and does **not** currently check `has_valid_currency` or `quality_level != "UNVERIFIED"`, unlike `fastest_eligible` and `best_balance`. Tracked as `KI-004` in [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md).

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

## 10. Provider Reliability Snapshot (Observed `v0.103` Evidence)

| Provider | Deep-Link Support | Observed Real-World `v0.103` Behavior (`PRG → IST`, 25 links) |
| :--- | :--- | :--- |
| **Google Flights** | Natural-language `?q=` hint + `curr=CZK&hl=en` | `5/5` links imported reliably (`7–8` offers/link, `0` flagged review). |
| **KAYAK** | Exact path dates + `adults`, child ages, `1L`/`1S` infants | `5/5` links imported, but high `needs_review` rate (`65/65` on link 1; `1/1` on links 2–5). |
| **Expedia** | Exact `leg1`/`leg2` dates + passengers (`inftinlap` flag) | `5/5` links imported (`13–16` offers/link), high `needs_review` (`15/16`, `12/13`). |
| **Skyscanner** | `skyscanner.cz` exact dates + `adultsv2` / `childrenv2` | Frequent CAPTCHA wall (link 1 blocked, 4 remaining auto-cooldown skipped). |
| **Kiwi** | `/deep` exact dates + `currency=CZK` | `5/5` links returned `offers=0` (`NEEDS_REVIEW`) in the `PRG → IST` run; parser/readiness review needed. |
