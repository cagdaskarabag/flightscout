# Providers & Smart Import

Flight Scout keeps search-link generation and result parsing strictly separated and transparent.

---

## 1. Deep-Link Providers & Parameter Honesty

Each generated deep-link card encodes **exactly 1** `(origin, destination, departure_date, return_date)` date pair. Flight Scout explicitly distinguishes:
- **Theoretical Combinations:** `destinations × ((window_end - window_start + 1) × (1 + 2 * stay_tolerance_days))`
- **Link-Represented Date Pairs:** Unique prioritized date pairs generated across `ANCHOR`, `SHOULDER`, and `EXTENDED` tiers.
- **Manually Researched:** Pairs marked researched automatically after successful Auto-Run import or manually via UI.

### Provider URL Encoding Matrix

| Provider | Base URL Pattern | Supported URL Params | Disclosed Unsupported Params |
| :--- | :--- | :--- | :--- |
| **Google Flights** | `https://www.google.com/travel/flights?q=...&curr=CZK&hl=en` | `origin`, `destination`, `departure_date`, `return_date`, `currency_hint_CZK` | `stay_tolerance_window`, `departure_window_sweep`, `baggage_filter`, plus `exact_child_ages` / `infant_seat_assignment_confirmation` when children/infants set |
| **Skyscanner** | `https://www.skyscanner.cz/transport/flights/{orig}/{dest}/{YYMMDD}/{YYMMDD}/?adultsv2=...` | `origin`, `destination`, `departure_date`, `return_date`, `adults`, `children_ages` (`childrenv2`) | `stay_tolerance_window`, `departure_window_sweep`, `baggage_filter`, `infants_lap_vs_seat_distinction` |
| **KAYAK** | `https://www.kayak.com/flights/{ORIG}-{DEST}/{YYYY-MM-DD}/{YYYY-MM-DD}/{N}adults...?sort=bestflight_a` | `origin`, `destination`, `departure_date`, `return_date`, `adults`, `children_ages`, `infants_lap` (`1L`), `infants_seat` (`1S`) | `stay_tolerance_window`, `departure_window_sweep`, `baggage_filter` |
| **Kiwi** | `https://www.kiwi.com/deep?from={ORIG}&to={DEST}&departure=...&return=...&adults=...&currency=CZK` | `origin`, `destination`, `departure_date`, `return_date`, `adults`, `currency_hint_CZK`, `children_count`, `infants_count` | `stay_tolerance_window`, `departure_window_sweep`, `baggage_filter`, exact child ages & lap/seat distinction |
| **Expedia** | `https://www.expedia.com/Flights-Search?flight-type=on&mode=search&trip=roundtrip&leg1=...&leg2=...&passengers=...` | `origin`, `destination`, `departure_date`, `return_date`, `adults`, `children_ages`, `infantinlap` flag | `stay_tolerance_window`, `departure_window_sweep`, `baggage_filter`, exact lap vs seat counts |

All generated URLs pass `validate_https_url()` (`https://` only, valid hostname, no embedded credentials).

---

## 2. Prioritized Sampling Tiers

1. **`ANCHOR` (Priority 1):** Window start, midpoint, near-end (quarters), and end at the exact `target_stay_days` (up to 4 date pairs per destination).
2. **`SHOULDER` (Priority 2):** Evenly spaced intermediate departures across the window at `target_stay_days` (up to 6 pairs).
3. **`EXTENDED` (Priority 3):** Boundary stay-duration checks (`target_stay - tolerance` and `target_stay + tolerance`) on anchor dates when `stay_tolerance_days > 0`.

---

## 3. Smart Import Formats & Parsers (`app/services/parsers.py`)

Both automated visible-page captures and Tab **2. Smart Import** feed into `_run_import_pipeline()`:

- **`text`:** Splits and normalizes real browser `innerText` or copy-paste blocks across:
  - **Google Flights:** Supports single-line, 2-line, 3-line, and tab-separated DOM text blocks as well as English and Czech labels (e.g., `bez mezipřistání`, `kg CO2e`, `round trip`).
  - **Skyscanner (`Možnost letu` / `celkem`):** Extracts separate outbound + return leg durations, airlines, and filters out hotel/car promo noise.
  - **KAYAK, Kiwi, Expedia, Airline Direct, Generic Text:** Multi-offer block splitting with airline, flight-number, stop-count, duration, price, and baggage regexes.
- **`html`:** Strips `<script>`, `<style>`, `<noscript>`, `<svg>`, `<template>`, and HTML tags via `strip_html_safely()` while preserving line breaks — zero script execution.
- **`csv` & `json`:** Accepts structured exports (single object or array), sanitizes `source_url` via `validate_https_url()`, and preserves `price_scope`.
- **Upload limit:** `2 MiB` hard cap (`MAX_IMPORT_BYTES = 2 * 1024 * 1024`).

---

## 4. Honest Reconciliation & Uncertain Fields

Flight Scout **never** invents missing values or silently drops failed blocks:

- **Reconciliation Report:** Every import batch tracks `candidate_blocks_detected`, `parsed_offers_count`, `needs_review_count`, `unparseable_blocks`, and `warnings`.
- **Diagnostic Files:** Whenever `unparseable_blocks` exist, `needs_review_count > 0`, or `parsed_offers_count == 0`, the full excerpt is saved under `reports/YYYY-MM-DD_HHMMSS/diagnostics/{batch_id}_reconciliation.txt` (redacted and capped at `64 KiB`).
- **Ambiguity Detection:**
  - Standalone `$` symbols without ISO code (`USD`/`CAD`/`AUD`) flag `currency_original` as uncertain (`Unknown`).
  - Missing explicit scope words (`per person`, `celkem`, `total`, etc.) keep `price_scope = UNKNOWN`, blocking it from `Cheapest` / `Best Balance` until confirmed inline via `PATCH /api/offers/{offer_id}`.
  - Actual airports differing from requested IATA codes (e.g. searching `IST` and returning `SAW` Sabiha Gökçen) set `airport_mismatch = True` with an explicit `airport_mismatch_reason`.
