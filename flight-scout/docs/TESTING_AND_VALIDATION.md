# Flight Scout — Testing & Validation

> **Version covered:** `0.110`
> **Last verified:** `2026-12-29`
> **Rule:** Evidence categories are kept **strictly separate**. Offline unit tests do NOT prove live provider HTML parsing, and isolated Playwright UI smoke tests do NOT prove CAPTCHA-free live browsing.

---

## 1. Validation Matrix (`v0.110`)

| Validation Layer | Environment | Latest Evidence & Date | Result | What It Proves (and Does NOT Prove) |
| :--- | :--- | :--- | :--- | :--- |
| **Automated Unit & Acceptance Suite (`110` tests)** | Offline container (stdlib `unittest`) | `2026-12-29` (`v0.110`) | **110 / 110 PASS** (`10.435s`) | All `v0.101`–`v0.110` rules incl. cross-line/overlap `10 CZK` fix, US carriers + country-name guards, export durations/leg times, compact print CSS, strict CSP. |
| **Offline Syntax & JS Checks** | Offline container | `2026-12-29` (`v0.110`) | `py_compile`, `bash -n start.sh`, `node --check` OK | Syntax clean across Python, shell launcher, and frontend JS. |
| **Linux Mint 22.3 `pytest` & Diagnostics (A–J)** | Linux Mint 22.3 (`.venv`, Python `3.12.3`) | `2026-12-29T22:21:27Z` (`v0.109`) | **106 passed, 1 warning (`10.91s`); PASS=15, FAIL=0, WARN=0, SKIP=0** | Verified on `v0.109` (read-only DB `quick_check=ok`, `offers=1056`); **NOT YET RE-RUN on `v0.110`**. |
| **Real Browser UI Smoke (Check J)** | Headless Playwright on temp server | `2026-12-29T22:21:27Z` (`v0.109`) | **PASS** (`0` CSP/console errors, Kiwi unchecked) | Verified on `v0.109`; **NOT YET RE-RUN on `v0.110`**. |
| **Real-World Live `PRG -> IST` & `JFK -> LAS` (`v0.109`)** | Linux Mint 22.3, visible Chrome | `2026-12-29` (`v0.109`) | **`PRG -> IST`: `20/25` links, `428` offers (Expedia `125`); AI Prompt & HTML Export live; `JFK -> LAS` cross-provider agreement (`~255–267 USD`)** | Exposed 4 `JFK -> LAS` issues fixed in `v0.110` (`10 CZK` regex, US carriers, export durations/times, 204-page print PDF). |
| **Live `v0.110` Re-Check (`JFK -> LAS`)** | Linux Mint 22.3, visible Chrome | Pending `v0.110` | **NOT YET EXECUTED** | Install `flight-scout-v0.110.zip`, run `./run_full_diagnostics.sh`, and run a fresh `JFK -> LAS` check. |

---

## 2. Test Suite Inventory (`flight-scout/tests/`, 110 tests across 18 modules)

| File | Count | Coverage |
| :--- | :---: | :--- |
| `test_airports.py` | 4 | Multilingual city lookup, IATA resolution, primary-first ordering, unknown city errors |
| `test_auto_runner.py` | 14 | Capacity math, CAPTCHA/consent detection, browser detection, readiness, happy path, pause/skip/cooldown, non-HTTPS blocking |
| `test_deeplinks.py` | 4 | Theoretical combination math, prioritized batching, unsupported param disclosure, `PRG→IST` CLI defaults |
| `test_fx.py` | 5 | CNB amount scaling, EN header, ECB cross-rate, CNB→ECB fallback, manual override/missing currency |
| `test_matching.py` | 6 | `EXACT`/`APPROXIMATE`/`NON_COMPARABLE`, preference order, native vs FX change separation |
| `test_parsers.py` | 11 | Google Flights (single/multi-line/Czech/live innerText), Skyscanner CZ, HTML XSS stripping, CSV/JSON, Kiwi/Expedia detection |
| `test_ranking.py` | 2 | Scope isolation, Best Balance formula, single-leg & mismatch exclusion |
| `test_security_reporting.py` | 7 | Validators, decimal parsing, Host/Origin/redaction, atomic reporter, WAL, legacy migration, XDG state dir, spot check |
| `test_v101_acceptance.py` | 6 | Search/pax isolation, `UNKNOWN` exclusion, quality-first dedup, `SAW` mismatch, KAYAK/Kiwi/Expedia noise filters |
| `test_v102_acceptance.py` | 7 | Skip/resume transitions, destination filter, quality tiers/URL types, parsers/DB migration, CLI CZK format, diagnostics runner, strict CSP |
| `test_v103_acceptance.py` | 7 | `autorun_run_id` generation, `v0.102→v0.103` migration, strict 9-rule history guards, `Fastest=0` gate, duration status labels, `COV`/`ADA` guidance, alert toggle + strict CSP *(regex accepts `v0.103+` badge)* |
| `test_v104_acceptance.py` | 7 | `KI-002` bare `round trip` & matching/mismatched/non-leaking Google Flights header, `KI-003` bare `$` on Expedia, `KI-004` `cheapest_eligible` gate (durations optional), case-insensitive `UNKNOWN`, `KI-001` Kiwi unchecked default, `spot_check.py --cheapest-eligible` & leg durations |
| `test_v105_acceptance.py` | 6 | KAYAK loading/header/paid-placement + readiness wait, Expedia sidebar/count filter, Skyscanner CZ `Celková cena` (`5856`, `385/365` min), Kiwi guarantee/self-transfer rejection, GF singular `1 adult` header (`A1` match / `A2` mismatch), `__CLOSED__` message + `KI-006` CSS *(regex accepts `v0.105+` badge)* |
| `test_v106_acceptance.py` | 10 | GF glued airline splitting (`VuelingIberia`), Expedia top header chrome rejection, singular/plural `"for 1 passenger"` wording, read-only `mode=ro` Explorer + secret redaction + filters/pagination, AI prompt rules/numbers, HTML export XSS escaping & self-contained assets, routes & strict CSP *(regex accepts `v0.106+` badge)* |
| `test_v107_live_captures.py` | 4 | Real-capture regression tests derived from live `v0.106` `PRG → IST` diagnostics |
| `test_v108_real_fixes.py` | 3 | Real-capture regression tests derived from live `v0.107` SQLite excerpts |
| `test_v109_export_ui.py` | 3 | `Cache-Control: no-store`, dynamic `?v={APP_VERSION}` cache-busters, inline AI Prompt/HTML Export feedback & clipboard fallback |
| `test_v110_jfk_las_fixes.py` | 4 | Cross-line/overlap `10 CZK` rejection + `\u202f`, US carriers + country-name false-positive guards, formatted durations & leg clock times in AI prompt & HTML export, compact `@media print` CSS |

---

## 3. Commands

```bash
# Run full automated test suite (inside .venv)
.venv/bin/pytest -q

# Stdlib-only offline fallback (if pytest unavailable)
python3 -m unittest discover -s tests -t .

# Run full autonomous QA & diagnostics (Categories A–J)
./run_full_diagnostics.sh

# Run local verification script (add --skip-network for offline)
.venv/bin/python run_local_verification.py
```

---

## 4. Known Test & Coverage Gaps

1. **No Live Provider DOM Regression Suite (incl. Kiwi `KI-001`):** Real websites change DOM structure frequently; unit tests rely on saved snapshots/fixtures.
2. **Incomplete Check J Visual States:** Check J runs on a clean 1-offer DB, so populated FX rates, multi-offer history matches, `Exclusions Explained`, Import Reconciliation editing, and `STOPPED_CAPTCHA` overlays are not screenshot-tested automatically.
3. **Live `v0.110` Verification Pending:** Linux Mint `pytest`, Diagnostics A–J, and a fresh `JFK → LAS` capture confirming zero new `10 CZK` rows (and US carrier parsing + compact print PDF) have **not yet been executed** on `v0.110`.
4. **Google Flights Raw DOM Text Note:** Container lacks `pdftotext`/`pypdf`, so if any `10 CZK` row still occurs on a fresh `v0.110` run, share 1 raw excerpt from **Tab 5 Data Explorer** to pinpoint it directly.
5. **Deprecation Warning:** `python-multipart==0.0.20` emits 1 `PendingDeprecationWarning` under Starlette/FastAPI `0.115.6` during `pytest`.
