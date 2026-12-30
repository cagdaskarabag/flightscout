# Flight Scout — Known Issues & Discrepancies

> **Version covered:** `0.110`
> **Last verified:** `2026-12-29`
> **Policy:** Record remaining open defects honestly and distinguish offline-fixed items from live-site-verified items.

---

## Active Issues Register

| ID | Severity | Area | Status | Version Seen | Summary |
| :--- | :---: | :--- | :--- | :---: | :--- |
| [KI-001](#ki-001-kiwi-live-capture-returns-0-offers) | Medium | Provider / Parser | Improved (`15–17` offers in `v0.107`–`v0.108`) | `0.103`–`0.108` | Unchecked by default; code retained for manual opt-in |
| [KI-002](#ki-002-round-trip-wording-treated-as-total_itinerary) | High | Parser / Scope | Fixed & live-verified (`v0.104`–`v0.105`) | `0.103` | Bare `"round trip"` stays `UNKNOWN`; `v0.105` GF `"1 adult"` live-verified `60/60` on `MXP -> IST`; `v0.106` fixes `"for 1 passenger"` wording |
| [KI-003](#ki-003-expedia-bare-symbol-inferred-as-usd) | Medium | Parser / Currency | Fixed & live-verified (`v0.104`–`v0.105`) | `0.103` | Bare `$` never guessed as `"USD"` on any provider (live `v0.104`–`v0.105` `spot_check.py` confirmed `CZK: Unavailable`) |
| [KI-004](#ki-004-cheapest_eligible-missing-currency-quality-gate-parity) | Medium | Ranking | Fixed & live-verified (`v0.104`–`v0.105`) | `0.103` | `cheapest_eligible` enforces valid currency & `quality_level != "UNVERIFIED"` (`ATH -> FCO` & `MXP -> IST` confirmed) |
| [KI-005](#ki-005-cli-top-cheapest-summary-omits-flight-distinguishers) | Low | CLI Reporting | Open | `0.103` | `run_prg_ist_test_search.py` omits `Out:/Ret:` times, stops, durations, flight numbers |
| [KI-006](#ki-006-smart-import-default-date-inputs-clipped) | Low | UI / CSS | Fixed & visually verified (`v0.105`) | `0.103`–`0.104` | `.date-pair-field` CSS fix confirmed unclipped (`mm/dd/yyyy`) in `v0.105` Check J `02_import.png` |
| [KI-007](#ki-007-skyscanner-frequent-live-captcha-challenges) | Medium | Provider / External | External constraint | `0.102`–`0.109` | Skyscanner blocks live automated runs frequently (expected anti-bot behavior) |
| [KI-008](#ki-008-high-needs_review-rate-on-live-kayak-expedia) | Medium | Parser / Provider | Improved (`v0.107`–`v0.109`) | `0.103`–`0.109` | Expedia yield jumped `5 → 45 → 125` on `PRG→IST`; `needs_review` still elevated on KAYAK |
| [KI-009](#ki-009-stale-references-in-readmemd-pre-existing-lowercase-docs) | Low | Documentation | Resolved for canonical docs (`v0.110`) | `0.103` | Canonical `docs/`, `README.md`, and `CONTRIBUTING.md` synced to `v0.110` with mandatory `vXXX` release rule; legacy lowercase docs kept as historical |
| [KI-010](#ki-010-python_multipart-deprecation-warning-in-pytest) | Low | Dependencies | Open | `0.103`–`0.109` | 1 harmless `PendingDeprecationWarning` from `python_multipart` during `pytest` |
| [KI-011](#ki-011-open-ux-observations-from-v0101-static-audit) | Low | UI / UX | Partially open (Wave 2) | `0.101`–`0.109` | Wave 2 (`F-05` UX + `F-04` Tooltips) will address remaining items; `UX-20` & `KI-006` fixed |
| `KI-012` | High | Parser / Price | Fixed offline (`v0.110`, live check pending) | `0.109` | Bogus `10 CZK` Google Flights prices from cross-line `\n` & overlapping suffix match (`10 CZK 6,045`); fixed with horizontal whitespace + `\u202f` + overlap discard |
| `KI-013` | Medium | Parser / Airlines | Fixed offline (`v0.110`, live check pending) | `0.109` | `JFK → LAS` rows showed `Airline: Unknown` (missing US carriers); added US/North American & intl airlines + country-name guards |
| `KI-014` | Low | Export Report | Fixed offline (`v0.110`, live check pending) | `0.109` | AI Prompt & Shareable HTML printed raw `BOTH_LEGS`/`OUTBOUND_ONLY` and omitted `Out`/`Ret` clock times; fixed in `export_report.py` |
| `KI-015` | Low | UI / Print CSS | Fixed offline (`v0.110`, live check pending) | `0.109` | Rankings PDF bloated to 204 pages; `@media print` now hides expanded raw exclusions and sets `.card { break-inside: auto }` |

---

### KI-001: Kiwi Live Capture Returns `0` Offers
- **Severity:** High | **Area:** `app/services/auto_runner.py`, `app/services/parsers.py`
- **Evidence:** Real-world `v0.103` `PRG → IST` Auto-Run summary (`2026-12-27`): all `5/5` Kiwi links returned `offers=0 | NEEDS_REVIEW | OK`.
- **Impact:** Kiwi offers do not contribute to live comparison rankings unless imported manually.
- **Workaround:** Open the generated Kiwi search link manually and check or paste results in **Tab 2: Smart Import**.

### KI-002: `"round trip"` Wording Treated as `TOTAL_ITINERARY`
- **Severity:** High | **Area:** `app/services/parsers.py:286` (`_parse_price_scope`)
- **Description:** Keyword list includes `"round trip"`, `"roundtrip"`, and `"zpáteční"` alongside `"total"` / `"for all"` / `"celkem"`. Trip type alone does **not** prove whether a multi-passenger quote is family total vs per-person.
- **Impact:** Could misclassify ambiguous round-trip quotes as `TOTAL_ITINERARY`, allowing them into official ranking tables.
- **Workaround:** Inspect `price_scope` carefully in **Import Reconciliation** or confirm against the provider page before booking.

### KI-003: Expedia Bare `$` Symbol Inferred as `USD`
- **Severity:** Medium | **Area:** `app/services/parsers.py:163-165` (`_match_price_token`)
- **Description:** When `source_name == "Expedia"`, bare `$` is inferred as `"USD"` (with an `uncertain_fields` warning note). On KAYAK and other providers, bare `$` remains `None` (ambiguous USD/CAD/AUD).
- **Impact:** Inconsistent currency inference across providers; wrong FX conversion if a non-US dollar locale is ever captured.
- **Workaround:** Verify the `uncertain_fields` note and currency displayed on the actual Expedia link.

### KI-004: `cheapest_eligible` Missing Currency & Quality Gate Parity
- **Severity:** Medium | **Area:** `app/services/ranking.py:661-665, 699-700`
- **Description:** `cheapest_eligible` only checks `has_total_czk` (`price_scope == TOTAL_ITINERARY`, `price_czk is not None`, `not airport_mismatch`). Unlike `fastest_eligible` and `best_balance`, it does **not** explicitly check `has_valid_currency` or `quality_level != "UNVERIFIED"`.
- **Impact:** An `UNVERIFIED` offer with a converted `price_czk` could appear in **Cheapest** while being rejected from **Fastest** and **Best Balance**.
- **Workaround:** Check the `Verified` / `Partial` / `Unverified` badge in the **Quality / Scope** column of **Cheapest**.

### KI-005: CLI `Top Cheapest` Summary Omits Flight Distinguishers
- **Severity:** Low | **Area:** `run_prg_ist_test_search.py:185-205`
- **Description:** Prints only source, airline, dates, and `price_czk`, omitting `Out:/Ret:` leg times, stops, durations, and flight numbers.
- **Impact:** Two distinct flights sharing the same date and price appear identical in terminal output (confirmed by user question comparing two `7276.00 CZK` Turkish Airlines rows).
- **Workaround:** Inspect full itinerary details in Tab 3 (**Compare & Rankings**) or click **Search Link**.

### KI-006: Smart Import Default Date Inputs Clipped
- **Severity:** Low | **Area:** `static/css/` / `static/index.html`
- **Evidence:** Directly visible in [`images/02-smart-import-v0103.png`](images/02-smart-import-v0103.png) (`Default Depart / Return` displays `mm/dd/y...`).
- **Impact:** Cosmetic usability annoyance when manually entering fallback dates.
- **Workaround:** Click the calendar icon or use keyboard arrows to enter dates.

### KI-007: Skyscanner Frequent Live CAPTCHA Challenges
- **Severity:** Medium | **Area:** External anti-bot wall (`skyscanner.cz`)
- **Evidence:** Live `v0.103` `PRG → IST`: link 1 hit `Verification / CAPTCHA page detected`; links 2–5 were cleanly auto-skipped via cooldown.
- **Impact:** Reduced live Skyscanner coverage during unattended runs.
- **Workaround:** Keep pacing on `slow` (`90–180s`), disable VPN if active, solve manually when paused, or let provider cooldown skip it. **Never add bypass tools.**

### KI-008: High `needs_review` Rate on Live KAYAK & Expedia
- **Severity:** Medium | **Area:** `app/services/parsers.py`
- **Evidence:** Live `v0.103` `PRG → IST`: KAYAK link 1 saved `65` offers (`65 need review`); Expedia links saved `16` (`15 need review`) and `13` (`12 need review`).
- **Impact:** Many live offers end up excluded from **Fastest** / **Best Balance** (`needs_review=134` out of `176` unique).
- **Workaround:** Review key candidates inline in Tab 2 **Import Reconciliation** or verify on the provider page.

### KI-009: Stale References in `README.md` & Pre-Existing Lowercase Docs
- **Severity:** Low | **Area:** `README.md:177`, `docs/api-reference.md`, older lowercase docs in `docs/`
- **Description:** `README.md` test list omits `test_v103_acceptance`; legacy `api-reference.md` lacks `v0.102`/`v0.103` query params on `GET /api/rankings`; older lowercase docs mention `58` tests instead of `73`.
- **Impact:** Readers opening legacy files instead of canonical uppercase docs may see outdated counts.
- **Workaround:** Follow [`DOCUMENTATION_STATUS.md`](DOCUMENTATION_STATUS.md) and start from [`PROJECT_STATUS.md`](PROJECT_STATUS.md).

### KI-010: `python_multipart` Deprecation Warning in `pytest`
- **Severity:** Low | **Area:** `requirements.txt` (`python-multipart==0.0.20`)
- **Evidence:** Linux Mint 22.3 diagnostics Check D (`2026-12-27`): `pytest exit=0 (73 passed, 1 warning in 11.24s)`.
- **Impact:** Harmless log warning; no test failures.

### KI-011: Open UX Observations from `v0.101` Static Audit
- **Severity:** Low | **Area:** `static/index.html`, `static/js/app.js`
- **Reference:** [`UX_OBSERVATIONS.md`](UX_OBSERVATIONS.md) (24 items logged in `v0.101`).
- **Resolved since `v0.101`:** UX-20 inline styles removed in `v0.102` (strict `style-src 'self'` CSP verified in Check J).
- **Still open examples:** Infant lap/seat visual labels, `"2 stop"` pluralization, `STOPPED_CAPTCHA` label used for both paused and stopped states, duplicate action buttons across inline alert/card/floating popup.

---

## Resolved Issues (Historical Confirmation)
- **Fixed / improved in `v0.105` (offline regression-tested `86/86`; live Mint re-check pending):**
  - `KI-008` noise filters: Rejects KAYAK loading/header/paid-placement/promo blocks (plus waits past `<100% complete` / `complete. loading` in Auto-Run), Expedia filter sidebar & standalone `Airline (count)` rows, and Kiwi guarantee/self-transfer badge rows; adds Skyscanner Czech `"Celková cena"`.
  - `KI-002` extension: Broadened Google Flights same-page header regex to accept singular `"1 adult"` while keeping `offer_pax_total != pax_n` mismatch blocking intact.
  - `KI-006`: Added `.date-pair-field` CSS rule (`grid-column: span 2`) for `Default Depart / Return` date inputs while preserving strict CSP (`style-src 'self'`).
  - Chromium `__CLOSED__` UX clarity: All 7 `__CLOSED__` messages note completed links are saved and direct the user to **`Auto-Run All Pending Links`**.
  - *Note:* Existing pre-`v0.105` noise rows already stored in SQLite are intentionally preserved (DB safety); `v0.105` stops new noise captures.
- **Fixed & live-verified in `v0.104` (`PASS=15`, `80/80 pytest`, `ATH -> FCO` & `spot_check.py`):**
  - `KI-002`: Bare `"round trip"` / `"roundtrip"` / `"zpáteční"` stay `UNKNOWN`; Google Flights same-page `"for N passengers"` header requires matching pax count when known and never leaks across parses.
  - `KI-003`: Bare `$` is never guessed as `"USD"` (including on Expedia).
  - `KI-004`: `cheapest_eligible` now enforces valid non-`UNKNOWN` currency and `quality_level != "UNVERIFIED"` while keeping durations optional.
  - Case-insensitive `UNKNOWN` / `Unknown` / `unknown` handling aligned in `classify_offer_quality()` and `rank_offers()`.
  - `KI-001` mitigation: Kiwi checkbox defaults unchecked in `static/index.html` while keeping provider/parser/login code intact for manual opt-in until a real Kiwi capture is available.
  - Enhanced existing `flight-scout/spot_check.py` with `--cheapest-eligible`, optional `--search-id`, and separate outbound/return leg durations.
- **Resolved in `v0.103`:** Misleading same-run inline historical price deltas (`-4,468 CZK`, `+2,177 CZK`, `-8,954 CZK`) eliminated by `autorun_run_id` + 9-rule guards + 6h/same-UTC-date legacy fallback.
- **Resolved in `v0.103`:** `PER_PASSENGER` and single-leg durations entering **Fastest** blocked (`fastest_eligible=0` verified honestly when none qualify).
- **Resolved in `v0.103`:** `FlightOffer` dataclass field ordering bug (moved `autorun_run_id: Optional[str] = None` to end of `FlightOffer`).
- **Resolved in `v0.102`:** Inline style CSP violations fixed (strict `style-src 'self'` verified with `0` errors in Check J).
