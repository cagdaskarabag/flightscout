# Flight Scout — Changelog

> **Policy:** Only changes backed by verified repository code, test suites, diagnostic artifacts, or documented user records are listed below. **No entries or release dates are fabricated.**

---

## `[0.110]` — `2026-12-29` *(Offline-verified; live Linux Mint re-check pending)*
*Stabilization only: fixes 4 defects surfaced by the live `v0.109` `JFK → LAS` search.*

### Fixed / Changed
- **Cross-line & overlapping price regex fix (`app/services/parsers.py`, `app/utils/security.py`):** Restricted `PRICE_PATTERNS` whitespace to horizontal characters (`_HS = r"[ \t\u00a0\u202f]"`) including narrow NBSP `\u202f`, explicitly stripped `\u202f` in `parse_decimal_safe()`, and discarded suffix-currency matches whose currency span overlaps a prefix-currency match — preventing inputs like `1\n0\nCZK 6,045` or `10 CZK 6,045` from misparsing as bogus `10 CZK`.
- **US / North American & international carrier recognition (`app/services/parsers.py`):** Added major US/North American & international airlines (`American Airlines`, `Delta`, `United`, `JetBlue`, `Alaska`, `Southwest`, `Spirit`, `Frontier`, `Allegiant`, `Sun Country`, `Breeze`, `Hawaiian Airlines`, `Avelo`, `SkyWest`, `Air Canada`, `WestJet`, `Porter Airlines`, `Flair Airlines`, `Aeromexico`, `Volaris`, `VivaAerobus`, `Virgin Atlantic`, `Aer Lingus`, `Icelandair`, `Copa Airlines`, `Avianca`, `LATAM`, `Jetstar`, `Scoot`, `AirAsia`, `ZIPAIR`) plus negative lookaheads blocking false positives on `United States/Kingdom/Arab/Nations`, `Spirit of/level`, and `Alaska time/zone/cruise`.
- **AI Prompt & Shareable HTML export formatting (`app/services/export_report.py`):** Fixed `_fmt_duration_status()` so it formats real durations (e.g. `10h 42m (6h 00m + 4h 42m, BOTH_LEGS)` and `6h 09m (Outbound only)`) instead of returning raw `BOTH_LEGS` / `OUTBOUND_ONLY`; added `_fmt_leg_times()` reading `outbound_times_display` and `return_times_display` (previously read nonexistent `leg_times_display`) and included `Dur:` on per-passenger rows.
- **Compact print CSS (`static/css/styles.css`, `app/services/export_report.py`):** Changed `@media print` `.card` to `break-inside: auto` (with `h2, h3 { break-after: avoid }` and `tr { break-inside: avoid }`), tightened table font/padding, and hid `.exclusions-details, .exclusions-raw-list` during printing to prevent 204-page Rankings PDF bloat.
- **Documentation & release rule:** Synced canonical `docs/` and `README.md` to `v0.110`; added mandatory `vXXX` documentation update checklist to `CONTRIBUTING.md`, `HANDOVER.md`, and `DOCUMENTATION_STATUS.md`.
- **Version & tests:** Bumped `app/__init__.py`, `app/config.py`, `app/diagnostics.py`, `start.sh`, and `static/index.html` (`?v=0.110`) to `0.110`; updated version badge regexes in `test_v103_acceptance.py`, `test_v105_acceptance.py`, `test_v106_acceptance.py`, and dynamic `?v={APP_VERSION}` check in `test_v109_export_ui.py`; added `tests/test_v110_jfk_las_fixes.py` (4 tests, total **110 tests**).

### Verification Evidence
- Offline container `unittest`: **110/110 passed** (`10.435s`); `py_compile`, `bash -n start.sh`, and `node --check flight-scout/static/js/app.js` passed.
- **Not yet run:** Linux Mint `.venv` `pytest` / Diagnostics A–J on `v0.110` and a fresh `JFK → LAS` run confirming zero new `10 CZK` rows (note: existing SQLite rows remain untouched).

---

## `[0.109]` — Verified `2026-12-29`
*AI Prompt & Shareable HTML Export UI hardening and static cache-busting.*

### Fixed / Changed
- Added `Cache-Control: no-store` for `/` and `/static/*` plus `?v=0.109` asset cache-busters (eliminating stale pre-`v0.106` cached `app.js` causing inert export buttons).
- Added inline status/error feedback beside **Export Shareable HTML** and **Generate AI Prompt**, `execCommand` clipboard fallback, 5s Blob revoke delay, right-aligned `.section-header` layout, and blank query-param normalization.
- Added `tests/test_v109_export_ui.py` (3 tests, total **106 tests**).

### Verification Evidence
- Linux Mint 22.3 autonomous diagnostics (`2026-12-29T22:21:27Z`, Python `3.12.3`): **`PASS=15, FAIL=0, WARN=0, SKIP=0`**, `pytest`: **`106 passed, 1 warning in 10.91s`**, read-only DB audit (`quick_check=ok`, `wal=wal`, `0o600`, `offers=1056`).
- Live `PRG → IST`: `20/25` links imported (`5` Skyscanner CAPTCHA/cooldown skipped, `0` failed), **`428` offers** (Expedia reached `125` offers, up from `45` in `v0.108`).
- AI Decision Assistant prompt and Shareable HTML export confirmed working live (`shareable.html`, `aiprompt.txt`).
- Live `JFK → LAS` (`A1`, `2027-02-12 – 2027-02-15`, `700 CZK/h`) confirmed real cross-provider price agreement (`~255–267 USD / 5,870–6,154 CZK`) and exposed the 4 bugs fixed in `v0.110`.

---

## `[0.108]` — Verified `2026-12-29`
*Real-capture fixes derived from live `v0.107` SQLite excerpts.*

### Verification Evidence
- Added `tests/test_v108_real_fixes.py` (3 tests, total **103 tests**).
- Linux Mint 22.3 autonomous diagnostics (`2026-12-29T21:50:13Z`): **`PASS=15, FAIL=0, WARN=0, SKIP=0`**, `pytest`: **`103 passed, 1 warning in 10.79s`**, DB `offers=548`.
- Live `PRG → IST` (`2 adults`): `351` offers (Expedia jumped `5 → 45`, GF `39`, Kiwi `17`, KAYAK `250`).
- Live `AMS → BER` (`1 adult`): `157` offers, `100` Fastest/Best Balance Verified, only `6` `needs_review`, GF `3,921 CZK ≈ KAYAK 172 USD == Expedia 172 USD`.

---

## `[0.107]` — Verified `2026-12-29`
*Real-capture parser fixes derived from live `v0.106` `PRG → IST` diagnostics.*

### Verification Evidence
- Added `tests/test_v107_live_captures.py` (4 tests, total **100 tests**).
- Linux Mint 22.3 autonomous diagnostics (`2026-12-29T20:43:41Z`): **`PASS=15, FAIL=0, WARN=0, SKIP=0`**, `pytest`: **`100 passed, 1 warning in 10.97s`**, DB `offers=44`.
- Live `PRG → IST` (`2 adults`): `300` offers (GF `30`, Kiwi `15`, KAYAK `250`, Expedia `5` smashed into 1 block each — fixed further in `v0.108`–`v0.109`).
- Live `COV → GZT` (`1 adult`): `204` offers (Expedia `4`, KAYAK `200 UNKNOWN`).

---

## `[0.106]` — Verified `2026-12-29` *(offline `2026-12-28`, live Mint `2026-12-29T20:13:53Z`)*
*Wave 1 — Data & Decision Package (`F-01`, `F-02`, Shareable HTML Export) plus 3 small `v0.105` parser/wording fixes.*

### Added / Changed
- **`F-01` History / Data Explorer (`Tab 5`, Read-Only):** New `query_explorer_offers()` (`app/db.py`, `sqlite3` `mode=ro`, zero writes), `GET /api/explorer` (`app/main.py`), and `#tab-explorer` (`static/index.html`, `static/js/app.js`, `static/css/styles.css`). Supports filters (search, passenger mix, provider, quality level, price scope, needs review, min/max CZK, text search), KPI summary, pagination, and side-by-side **Parsed Fields ↔ Sanitized Raw Excerpt** inspector.
- **`F-02` AI Decision Assistant (Zero AI API):** New `build_ai_decision_prompt()` (`app/services/export_report.py`), `GET /api/rankings/ai-prompt`, and Tab 3 card generating a deterministic paste-ready prompt for ChatGPT/Gemini from the exact active filtered rankings, FX snapshot, `CZK/hour`, `PER_PASSENGER` warnings, `airport_mismatch` flags, optional user preferences, and strict anti-hallucination rules.
- **Shareable Single-File HTML Export:** New `build_shareable_html_report()` (`app/services/export_report.py`) and `GET /api/rankings/export` (`Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`). Self-contained, mobile/print-friendly, read-only HTML with `html.escape()` on all interpolated values, `validate_https_url()` on links, zero `<script>` tags, and zero external assets.
- **3 `v0.105` live parser/wording fixes (`app/services/parsers.py`):**
  1. Split glued Google Flights carrier names (e.g., `VuelingIberia` → `Vueling Iberia`, `LufthansaSwiss` → `Lufthansa Swiss`).
  2. Reject Expedia top header chrome (`"Show less"` + `"Select your departure"` + `"Flexible dates"` / `"Sort by"` / `"How our sort order"` / `"Departing flights"`).
  3. Fix singular/plural wording: `"for 1 passenger"` instead of `"for 1 passengers"` (`"for N passengers"` when `N != 1`).
- **Version & tests:** Bumped app/UI/scripts/diagnostics docstring to `0.106`; added `tests/test_v106_acceptance.py` (10 tests, total **96 tests**); relaxed `test_v105_acceptance.py` badge check to `r"v0\.10[5-9]"`.

### Verification Evidence
- Linux Mint 22.3 autonomous diagnostics (`2026-12-29T20:13:53Z`): **`PASS=15, FAIL=0, WARN=0, SKIP=0`**, `pytest`: **`96 passed`** (`11.38s`).
- Offline container `unittest`: **96/96 passed** (`10.417s`); `DiagnosticsRunner`: `PASS=10, FAIL=0, WARN=1, SKIP=4`.
- `PRG → IST` run surfaced `0` offers on Kiwi/KAYAK/Expedia (GF parsed `44/44` cleanly) → addressed in `v0.107`.

---

## `[0.105]` — Verified `2026-12-28`
*Stabilization only (zero new features): fixes driven directly by real `v0.104` Linux Mint `spot_check.py` and `ATH -> FCO` capture evidence.*

### Fixed / Changed
- **KAYAK loading/header/ad noise & readiness wait (`app/services/parsers.py`, `app/services/auto_runner.py`):** Reject `"% complete. Loading"`, `"Edit search form"`, `"Go to flights filters"`, `"Go to flights results section"`, `"Smart Filters"`, `"paid placement"`, `"Book your flight to unlock more savings"`, and `"save up to N% when you add a hotel"` blocks; wait past partial load (`<100% complete` / `complete. loading`) in `is_results_page_ready()` and `has_partial_results()`.
- **Expedia filter sidebar & count rows (`app/services/parsers.py`):** Reject `"Travel and baggage ... Seat choice included ... Carry-on bag included ... Refundable fare ... Changes included ... Total travel time Under ... Departure time in ..."` filter sidebar blocks and standalone `Airline (count)` rows (e.g., `Air Serbia (1)`, `Turkish Airlines (41)`).
- **Skyscanner Czech `"Celková cena"` (`app/services/parsers.py`):** Added `"celková cena"` / `"celkova cena"` to `_parse_price_scope()` and `celkov[áa]\s+cena` to `SKY_CZ_TOTAL_RE`.
- **Kiwi guarantee/badge add-ons (`app/services/parsers.py`):** Expanded `_ADDON_FEE_RE` for `Kč`/`CZK`/`GBP`/`£` (`+1,019 Kč`); reject `"Guarantee available +N Kč"` and standalone `"Self-transfer Verified by ..."` badges lacking route/duration.
- **Google Flights singular `"1 adult"` header (`app/services/parsers.py`):** Broadened `GF_TOTAL_PAX_RE` from `passengers?` to `(?:passengers?|adults?)` while keeping existing `offer_pax_total != pax_n` mismatch blocking intact.
- **Chromium `__CLOSED__` recovery message (`app/services/auto_runner.py`):** Clarified all 7 `__CLOSED__` skip reasons to state that completed links are already saved and to click **`Auto-Run All Pending Links`** to resume remaining links.
- **`KI-006` Smart Import date width (`static/css/styles.css`, `static/index.html`):** Widened `Default Depart / Return` date pair using `.date-pair-field` CSS class (strict CSP `style-src 'self'`, zero inline styles).
- **Version & tests:** Bumped app/UI/scripts/diagnostics docstring to `0.105`; added `tests/test_v105_acceptance.py` (6 tests, total **86 tests**).

### Verification Evidence
- Offline container `unittest`: **86/86 passed** (`10.423s`); `DiagnosticsRunner`: `PASS=10, FAIL=0, WARN=1, SKIP=4`.
- Linux Mint 22.3 autonomous diagnostics (`2026-12-28T22:18:32+00:00`, Python `3.12.3`, Linux `7.0.0-56-generic`): **`PASS=15, FAIL=0, WARN=0, SKIP=0`**, `pytest`: **`86 passed, 1 warning in 13.51s`**, read-only DB audit (`quick_check=ok`, `wal=wal`, `0o600`, `offers=3210`, `searches=19`, `fx_rates=31`), Check J confirmed `v0.105` badge, Kiwi unchecked by default, `0` CSP/console errors, and **`KI-006` visually fixed** (`mm/dd/yyyy` unclipped).
- Live `MXP -> IST` (`A1`, `+63` offers): Google Flights `+60/60` clean `TOTAL_ITINERARY` `Cheapest Eligible` (`needs_review` stayed `405 -> 405`, `unknown_scope` stayed `188 -> 188`); Expedia `+3` safely isolated as `PER_PASSENGER` / `UNVERIFIED` / `CZK: Unavailable` (exposed top header chrome fixed in `v0.106`). KAYAK and Skyscanner were not run in that `MXP -> IST` session.

---

## `[0.104]` — Verified `2026-12-28`
*Correctness stabilization only: `Cheapest` price/currency/quality integrity, strict `price_scope`, bare-`$` removal, Kiwi default-off, and enhanced read-only `spot_check.py`.*

### Fixed / Changed
- **`KI-002` — Strict `price_scope` (`app/services/parsers.py`):** Removed trip-type keywords (`"round trip"`, `"roundtrip"`, `"zpáteční"`) from `TOTAL_ITINERARY` detection; preserved Google Flights same-page header confirmation (`Prices include required taxes + fees for N passengers`) **only** when extracted from the exact same page text **and** matching `passenger_signature` total when known (mismatched pax stays `UNKNOWN` / `UNVERIFIED`, zero cross-parse leakage).
- **`KI-003` — Bare `$` currency (`app/services/parsers.py`):** Removed Expedia-specific bare `$` → `"USD"` guess. Bare `$` now returns `currency_original = None` on all providers (`UNVERIFIED`, excluded from rankings). Explicit `US$` / `USD` / `CAD` / `AUD` codes preserved.
- **`KI-004` — `cheapest_eligible` gate (`app/services/ranking.py`):** Required valid non-`UNKNOWN` currency and `quality_level != "UNVERIFIED"` on `cheapest_eligible`, while keeping durations **optional** for `Cheapest` (mandatory only for `Fastest` / `Best Balance`). Updated exclusion messages accordingly.
- **Case-insensitive `UNKNOWN` (`app/services/parsers.py`, `app/services/ranking.py`):** Normalized `currency_original`, `price_scope`, `passenger_signature`, and `quality_level` checks with `.strip().upper()`.
- **`KI-001` — Kiwi default-off (`static/index.html`):** Unchecked the Kiwi provider checkbox by default; retained all Kiwi deep-link/parser/login code so users can opt in manually until a real capture is available.
- **Enhanced `flight-scout/spot_check.py`:** Added `--cheapest-eligible` (mirroring `v0.104` `Cheapest` rules in read-only SQLite mode), optional `--search-id`, and separate `OutDur` / `RetDur` reporting in both `text` and `markdown` outputs.
- **Version & tests:** Bumped `APP_VERSION` / `__version__` / UI badge to `0.104`; updated `test_v103_acceptance.py` badge regex (`r"v0\.10[3-9]"`); added `tests/test_v104_acceptance.py` (7 tests, total **80 tests**).

### Verification Evidence
- Offline container `unittest`: **80/80 passed** (`10.439s`); `DiagnosticsRunner`: `PASS=10, FAIL=0, WARN=1, SKIP=4`.
- Saved real fixtures: Google Flights `A3` (`10/10 TOTAL_ITINERARY`), Google Flights `A2` mismatch (`10/10 UNKNOWN`), Skyscanner CZ `A2` (`11/11 TOTAL_ITINERARY`, `VERIFIED`).
- Linux Mint 22.3 autonomous diagnostics (`2026-12-28T21:33:56+00:00`, Python `3.12.3`, Linux `7.0.0-56-generic`): **`PASS=15, FAIL=0, WARN=0, SKIP=0`**, `pytest`: **`80 passed, 1 warning in 10.93s`**, read-only DB audit (`quick_check=ok`, `wal=wal`, `0o600`, `offers=2828`), Check J confirmed `v0.104` badge, Kiwi unchecked by default, and `0` CSP/console errors.
- Live `spot_check.py` (`3,069` unfiltered / `3,210` post-`ATH -> FCO` offers) and `ATH -> FCO` PDFs (`+141` offers, `Needs Review = 141`, `Cheapest = 0`, `Fastest = 0`, `5` Expedia `PER_PASSENGER` isolated) verified `v0.104` safety gates and surfaced the real parser/readiness noise addressed in `v0.105`.

---

## `[0.103]` — Verified `2026-12-27`
*Incremental stabilization: Historical price integrity, strict `Fastest` eligibility, duration transparency, `COV`/`ADA` guidance, and Desktop Alert toggle.*

### Added
- **`autorun_run_id` session tracking:** Added nullable `autorun_run_id` column to `import_batches` and `offers` plus index `idx_offers_autorun` via backward-compatible additive migration (`app/db.py`, `app/models.py`, `app/services/auto_runner.py`, `app/main.py`).
- **9-rule strict historical price comparison:** `_find_historical_comparison()` (`app/services/ranking.py`) now enforces same-run (`autorun_run_id`) exclusion, conservative legacy 6-hour / same-UTC-date same-`search_id` fallback, matching provider/route/pax/dates/stops/airlines/flight numbers/leg times/duration tolerance (`<= 60 min`)/price scope, and no airport mismatch.
- **Explicit duration display labels:** `Total journey: ...`, `<dur> (Outbound only)`, `<dur> (Return only)`, `Unavailable`, without attributing ambiguous times to the wrong leg.
- **Airport guidance:** `COV` (Çukurova International Airport) set as primary for Adana/Mersin queries; closed `ADA` (Adana Şakirpaşa) marked non-primary with warning (`app/services/airports.py:77-78`).
- **Desktop Alerts toggle:** Persistent `localStorage` preference (`flight_scout_desktop_alerts_enabled`) inside strict CSP (`static/index.html`).
- **Acceptance test suite:** Added `tests/test_v103_acceptance.py` (7 tests, bringing total suite to **73 tests**).

### Changed / Fixed
- **Strict `Fastest` eligibility gate:** Requires `TOTAL_ITINERARY`, valid currency, `price_czk`, `quality_level != "UNVERIFIED"`, both outbound & return durations (`> 0`), total duration (`> 0`), `layover_included != "NO"`, and no airport mismatch (`Fastest Eligible = 0` accepted as honest outcome).
- Fixed `FlightOffer` dataclass field ordering so defaulted `autorun_run_id` follows required fields.

### Verification Evidence
- Linux Mint 22.3 autonomous diagnostics (`2026-12-27T00:16:48Z`): **`PASS=15, FAIL=0, WARN=0, SKIP=0`**, `pytest`: `73 passed, 1 warning in 11.24s`, real DB read-only audit (`offers=2306`, `wal`, `0o600`, `quick_check=ok`).
- Offline stdlib container check: `73/73` unit tests passed.
- Real-world `PRG → IST` Auto-Run: `20/25` links imported, `5` Skyscanner CAPTCHA/cooldown-skipped, `0` failed, `183` offers saved.

---

## `[0.102]` — Pre-`0.103` Baseline (Exact Release Date Not Recorded in Repo)
*Evidenced by `tests/test_v102_acceptance.py`, `app/db.py` migrations, and real `v0.102` comparison PDFs captured `2026-12-27T00:35–00:36`.*

### Added / Changed
- **Quality tiers & URL typing:** Added `source_url_type` (`DIRECT_OFFER`, `SEARCH_URL`, `NONE`), `quality_level` (`VERIFIED`, `PARTIAL`, `UNVERIFIED`), and `quality_reasons_json` columns to `offers` via additive migration (`app/db.py`).
- **Destination filtering:** Added `destination`, `route`, `source`, `pax_signature`, `include_all` query filtering on `GET /api/rankings` with passenger isolation.
- **Auto-Run skip/resume hardening:** Verified atomic transitions for `skip_current`, `skip_provider`, `resume_capture`, and `stop` (`test_p0_autorun_skip_and_resume_transitions`).
- **Autonomous QA Diagnostics:** Added `app/diagnostics.py` and `run_full_diagnostics.sh` (Categories A–J producing JSON, HTML, PDF, and isolated UI screenshots).
- **Strict CSP enforcement:** Removed inline styles from UI (`test_csp_zero_inline_styles_and_hidden_enforcement`), resolving `UX-20`.
- **CLI currency formatting fix:** Fixed `price_czk` formatting so CLI output never prints `'CZK USD'` (`test_p2_cli_currency_reporting_fix`).
- **Parser expansions:** Enhanced KAYAK, Kiwi, and Expedia parser tests (`test_p1_kayak_kiwi_expedia_parsers_and_db_migration`).
- **Test count:** `66` tests (prior to 7 tests added in `v0.103`).

---

## `[0.101]` — Evidenced by `tests/test_v101_acceptance.py` & `docs/UX_OBSERVATIONS.md` (Date Not Recorded)
*Evidenced by repo files; no separate git tag metadata inspected.*

### Key Verified Capabilities
- Search and passenger isolation rules (`test_criterion_1_and_2_search_and_passenger_isolation`).
- `UNKNOWN` `price_scope` excluded from rankings.
- Quality-first deduplication preserving distinct itineraries and raw SQLite history.
- `SAW` airport mismatch detection on outbound and return legs when searching `IST`.
- KAYAK bag-fee/duration/noise filtering; Kiwi filter sidebar and Expedia ad rejection.
- Static UX audit recorded 24 observations in `docs/UX_OBSERVATIONS.md`.
- XDG persistent state directory (`~/.local/share/flight-scout/`) & legacy migration documented (exact split between `0.100` and `0.101` not recorded in repo).

---

## `[0.100]` & Earlier — Evidenced Partially by Migrations & Legacy Docs (Incomplete History)
- `OFFER_MATCHES_MIGRATIONS` (`app/db.py:212-221`) introduced native-currency vs FX-rate change columns (`currency_original`, `previous_price_original`, `new_price_original`, `original_price_delta`, `previous_fx_rate`, `new_fx_rate`, `fx_changed`, `price_change_note`).
- Legacy docs mention a `58`-test milestone.
- Exact commit dates and version notes prior to `0.101` are **not recorded** in the repository files inspected here.
