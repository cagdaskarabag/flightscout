# Flight Scout — Feature Status Matrix

> **Version covered:** `0.103`
> **Last verified:** `2026-12-27`
> **Allowed status labels:** `Working` · `Built, limited` · `Partially implemented` · `Not implemented` · `Planned` · `Deferred` · `Unverified`

| Feature | Status | Evidence / Verification | Key Limitations | Tests / ADR |
| :--- | :--- | :--- | :--- | :--- |
| **Multilingual Airport Resolution (`COV`/`ADA` guidance)** | `Working` | `app/services/airports.py`; unit tests + Diagnostics Check F/G | Static bundled catalog (no live airport API) | `test_airports.py`, `test_v103_acceptance.py` |
| **Prioritized Deep-Link Batching (5 Providers)** | `Working` | `app/services/deeplinks.py`; Check J screenshot `01-search-v0103.png` | Sampling is non-exhaustive by design; caps `3` dest / `62` days / `9` pax | `test_deeplinks.py`, [ADR-006](DECISIONS.md) |
| **Browser Account & Login Assistant** | `Working` | `app/services/auto_runner.py`; Chrome detected on Mint 22.3 | Must be closed before Auto-Run to avoid `SingletonLock` | `test_auto_runner.py`, [ADR-005](DECISIONS.md) |
| **Visible Auto-Run Pool (1 win × ≤3 tabs)** | `Working` | Live `v0.103` `PRG → IST` (20/25 imported, 0 failed) | `PRG → LAS, SIN` 100-link run still in progress (`Unverified` completion) | `test_auto_runner.py`, [ADR-004](DECISIONS.md) |
| **CAPTCHA / Consent Pause & Provider Cooldown Skip** | `Built, limited` | Live `PRG → IST` auto-skipped Skyscanner (1 CAPTCHA + 4 cooldown); Check E PASS | Manual solve+resume flow tested in mocks/diagnostics, not captured live in `v0.103` screenshot | `test_auto_runner.py`, `test_v102_acceptance.py` |
| **Desktop Notification Alerts Toggle (`localStorage`)** | `Built, limited` | `static/index.html`, `images/05-autorun-loading-v0103.png` (`Disabled`) | Live OS notification delivery depends on browser permission grant (`Blocked` in Check J) | `test_v103_acceptance.py` |
| **Google Flights Live Parsing** | `Working` | Live `v0.103` `PRG → IST` (`5/5` links, `7–8` offers/link, `0` review flags) | Total duration sometimes missing on card text | `test_parsers.py` |
| **KAYAK Live Parsing** | `Built, limited` | Live `v0.103` `PRG → IST` (`5/5` links imported) | High review rate (`65/65` link 1; `1/1` links 2–5); bare `$` stays ambiguous | `test_v101_acceptance.py`, `test_v102_acceptance.py` |
| **Expedia Live Parsing** | `Built, limited` | Live `v0.103` `PRG → IST` (`5/5` links imported, `13–16` offers/link) | High review rate (`15/16`, `12/13`); bare `$` inferred as `USD` (`KI-003`) | `test_v101_acceptance.py`, `test_v102_acceptance.py` |
| **Skyscanner Live Capture & Parsing** | `Built, limited` | Fixtures pass; live `PRG → IST` hit CAPTCHA on link 1 | Frequent live bot walls (`skyscanner.cz` locale) | `test_parsers.py`, [ADR-004](DECISIONS.md) |
| **Kiwi Live Capture & Parsing** | `Partially implemented` | Live `v0.103` `PRG → IST` returned `offers=0` on `5/5` links (`NEEDS_REVIEW`) | Fixtures pass offline, but live DOM/readiness extraction currently fails to yield offers (`KI-001`) | `test_parsers.py`, `test_v101_acceptance.py` |
| **Smart Import (Text, HTML, CSV, JSON, `≤ 2 MiB`)** | `Working` | `app/services/parsers.py`; Check J `02-smart-import-v0103.png` | Narrow `Default Depart / Return` inputs clip placeholder (`KI-006`) | `test_parsers.py` |
| **Import Reconciliation & Inline Field Confirm (`PATCH`)** | `Working` | `app/main.py`; `test_parsers.py` | Populated reconciliation UI not screenshot-verified on `v0.103` | `test_parsers.py` |
| **Keyless CNB / ECB FX Caching & Manual Override** | `Working` | Live DB audit has `fx_rates=31`; Check F PASS | Requires manual refresh before/after import (`allow_network=False` during parse) | `test_fx.py`, [ADR-007](DECISIONS.md) |
| **Search / Passenger Isolation & Filters** | `Working` | `app/services/ranking.py`; `test_v101` & `test_v102` | Legacy `api-reference.md` omits new query params | `test_v101_acceptance.py`, `test_v102_acceptance.py` |
| **Quality Tiers & `source_url_type`** | `Working` | `app/db.py`, `app/services/parsers.py`; Check C & F PASS | `cheapest_eligible` omits `quality_level != 'UNVERIFIED'` check (`KI-004`) | `test_v102_acceptance.py`, [ADR-009](DECISIONS.md) |
| **Strict `Fastest` & `Best Balance` Gates** | `Working` | Live `v0.103` `PRG → IST` (`fastest_eligible=0`); Check G PASS | Conservative gates may yield `0` until richer durations/scopes captured | `test_v103_acceptance.py`, [ADR-012](DECISIONS.md) |
| **Strict `Cheapest` Currency/Quality Parity** | `Partially implemented` | `app/services/ranking.py:661-665, 699-700` | Checks `TOTAL_ITINERARY`, `price_czk`, mismatch — omits `has_valid_currency` & `quality_level` (`KI-004`) | — |
| **Strict Price Scope Parsing (`round trip` wording)** | `Partially implemented` | `app/services/parsers.py:286` | Maps trip-type words (`round trip`, `roundtrip`, `zpáteční`) to `TOTAL_ITINERARY` (`KI-002`) | — |
| **Strict Historical Price Comparison (`autorun_run_id`)** | `Working` | Live DB migration verified (Check C); Check G & `03-compare-rankings-v0103.png` | Legacy rows without `autorun_run_id` rely on 6h/same-UTC-date fallback | `test_v103_acceptance.py`, [ADR-011](DECISIONS.md) |
| **Explicit Outbound/Return Duration Labels** | `Working` | `app/services/ranking.py`; `test_v103_acceptance.py` | Depends on parser extracting leg context cleanly | `test_v103_acceptance.py`, [ADR-012](DECISIONS.md) |
| **CLI `Top Cheapest` Flight Disambiguation** | `Partially implemented` | `run_prg_ist_test_search.py:185-205` | Omits leg times (`Out:/Ret:`), stops, durations, flight numbers (`KI-005`) | — |
| **Localhost Security & Strict CSP (`style-src 'self'`)** | `Working` | Diagnostics Check B, I, J (`403` confirmed, `0` CSP errors) | Single-user local workstation trust model only | `test_security_reporting.py`, `test_v102_acceptance.py`, [ADR-010](DECISIONS.md) |
| **Autonomous QA Diagnostics (JSON/HTML/PDF/Screenshots)** | `Working` | Linux Mint 22.3: `PASS=15, FAIL=0, WARN=0, SKIP=0` | Check J uses clean 1-offer DB (does not cover populated FX/history/CAPTCHA) | `test_v102_acceptance.py` |
| **Optional Bundled uBlock Noise Filter** | `Unverified` | `extensions/ublock/` exists & loaded by `app/config.py` | No isolated A/B test verifying parsing improvement vs disabled | — |
| **100-Link Multi-Destination Family Run (`PRG → LAS, SIN`)** | `Unverified` | Started in `images/05-autorun-loading-v0103.png` | Final run summary & exported PDFs not yet received | — |
| **History / Data Explorer Tab** | `Deferred` | Explicitly excluded from `v0.103` scope | Planned only after core stabilization | — |
| **AI Decision Assistant** | `Deferred` | Explicitly excluded from `v0.103` scope | Out of scope for current local-first milestone | — |
| **UI Language Selection (EN/TR/CS)** | `Deferred` | Explicitly excluded from `v0.103` scope | UI stays English; parser handles multilingual text | — |
| **Contextual Tooltips / Inline Glossary** | `Deferred` | Explicitly excluded from `v0.103` scope | Documented in `USER_GUIDE.md` meanwhile | — |
| **Automated Booking / Checkout / Cloud Sync** | `Not implemented` | Out of architectural scope | Intentionally excluded | — |
