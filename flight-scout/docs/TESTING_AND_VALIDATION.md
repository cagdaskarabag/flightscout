# Flight Scout — Testing & Validation

> **Version covered:** `0.103`
> **Last verified:** `2026-12-27`
> **Rule:** Evidence categories are kept **strictly separate**. Offline unit tests do NOT prove live provider HTML parsing, and isolated Playwright UI smoke tests do NOT prove CAPTCHA-free live browsing.

---

## 1. Validation Matrix (`v0.103`)

| Validation Layer | Environment | Latest Evidence & Date | Result | What It Proves (and Does NOT Prove) |
| :--- | :--- | :--- | :--- | :--- |
| **Automated Unit & Acceptance Suite (`73` tests)** | Offline container (stdlib `unittest`) | `2026-12-27` | **73 / 73 PASS** | Logic correctness for airports, deep links, FX parsers, matching, ranking, security, migrations, `v0.101`/`v0.102`/`v0.103` acceptance. Does NOT test FastAPI runtime or live sites. |
| **Automated Unit & Acceptance Suite (`pytest`)** | Linux Mint 22.3 (`.venv`, Python `3.12.3`) | `2026-12-27T00:16:48Z` | **73 passed, 1 warning** (`11.24s`) | Same 73 tests inside real `.venv`. Warning is `python_multipart` `PendingDeprecationWarning`. |
| **Autonomous Diagnostics (Categories A–J)** | Linux Mint 22.3 (`.venv`, Chrome, 8 CPU / 8946 MiB) | `2026-12-27T00:16:48Z` | **PASS=15, FAIL=0, WARN=0, SKIP=0** | Environment, shell syntax (`bash -n`), capacity, security/redaction, read-only DB audit (`2306` offers), temp migration to `v0.103`, `pytest`, Auto-Run transitions, parsers/FX, ranking/history, CLI CZK format, live server `200`/`403`, headless UI smoke + 4 screenshots (`0` console/page errors). |
| **Real Browser UI Smoke (Isolated Check J)** | Headless Playwright on temp server | `2026-12-27T00:16:48Z` | **PASS** (4 screenshots captured, `0` CSP violations) | Verifies tabs 1–4 render cleanly under strict `style-src 'self'` CSP with 0 JS/console errors. Uses fresh temp DB (does NOT show populated FX/history or CAPTCHA modal). |
| **Real-World Provider Auto-Run (`PRG → IST`)** | Linux Mint 22.3, visible Chrome, 25 links | `2026-12-27` (`v0.103`) | **20/25 imported, 5 Skyscanner skipped, 0 failed, 183 offers** | Proves live visible Auto-Run, CAPTCHA detection + cooldown skipping, DB saving, and strict `v0.103` ranking (`cheapest=42`, `fastest=0`, `per_pax=9`, `needs_review=134`). Exposes Kiwi `0`-offer yield & high KAYAK/Expedia review rates. |
| **Real-World Provider Auto-Run (`PRG → LAS, SIN`)** | Linux Mint 22.3, visible Chrome, 100 links | Started `2026-12-27` (`v0.103`) | **IN PROGRESS / UNVERIFIED** | Multi-destination family mix (`2A, C6, 1L, 1S`, `1000 CZK/h`) captured in [`images/05-autorun-loading-v0103.png`](images/05-autorun-loading-v0103.png). Final results not yet analyzed. |
| **Manual End-to-End UAT** | Real desktop browser | Partial | **PARTIAL / UNVERIFIED** | Main Tab 1–3 flows observed in live runs; live `STOPPED_CAPTCHA` manual solve+resume, OS Desktop Notification firing after permission grant, and full Tab 2 manual upload/reconciliation editing on `v0.103` lack dedicated sign-off artifacts. |

---

## 2. Test Suite Inventory (`flight-scout/tests/`, 73 tests across 12 modules)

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
| `test_v103_acceptance.py` | 7 | `autorun_run_id` generation, `v0.102→v0.103` migration, strict 9-rule history guards, `Fastest=0` gate, duration status labels, `COV`/`ADA` guidance, alert toggle + strict CSP |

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

1. **No Live Provider DOM Regression Suite:** Real websites (`Kiwi`, `Expedia`, `KAYAK`, `Skyscanner`, `Google Flights`) change DOM structure frequently; unit tests rely on saved snapshots/fixtures and cannot detect live layout drift.
2. **Incomplete Check J Visual States:** Check J runs on a clean 1-offer DB, so populated FX rates, multi-offer history matches, `Exclusions Explained`, Import Reconciliation editing, and `STOPPED_CAPTCHA` overlays are not screenshot-tested automatically.
3. **No Automated Test for `round trip` Scope False Positives:** Current tests do not assert that `"round trip"` alone without explicit total/all-passengers wording stays `UNKNOWN`.
4. **No Automated Test for `cheapest_eligible` Currency/Quality Parity:** Current tests verify `fastest_eligible` rejects `UNVERIFIED` / invalid currency, but do not check `cheapest_eligible` for parity.
5. **No Automated Test for Large Multi-Destination Runs:** Results of the 100-link `PRG → LAS, SIN` run are not yet collected or analyzed.
6. **Deprecation Warning:** `python-multipart==0.0.20` emits 1 `PendingDeprecationWarning` under Starlette/FastAPI `0.115.6` during `pytest`.
