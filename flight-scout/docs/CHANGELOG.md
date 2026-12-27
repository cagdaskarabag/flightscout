# Flight Scout — Changelog

> **Policy:** Only changes backed by verified repository code, test suites, diagnostic artifacts, or documented user records are listed below. **No entries or release dates are fabricated.**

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
