# Flight Scout — Project Status

> **Last verified:** `2026-12-29`
> **Application root:** `flight-scout/` (NOT the repository wrapper root)
> **Current version:** `0.110` (`app/__init__.py`, `app/config.py`, `app/diagnostics.py`, `start.sh`, `static/index.html`)
> **Single entry point:** Start here (and then read [`HANDOVER.md`](HANDOVER.md)) for any new human or AI engineering session.

---

## 1. Executive Summary

**Flight Scout** (internal series name: *Option A+*) is a local-first, single-user family flight decision-support application built with **Python 3.12**, **FastAPI**, **SQLite (WAL mode)**, **visible Playwright (`headless=False`)**, and **vanilla HTML/CSS/JS**. It runs exclusively on `http://127.0.0.1:8000` with zero paid APIs, zero API keys, and zero CAPTCHA bypass.

Flight Scout helps a traveler or family:
1. Plan round-trip searches across 1–3 destinations with exact passenger compositions (adults, children ages 2–17, lap infants, seat infants) and generate prioritized single-date-pair deep links for 5 providers (**Google Flights**, **Skyscanner**, **KAYAK**, **Kiwi**, **Expedia**).
2. Collect offers either through a **visible, human-paced Chromium session** (1 window × up to 3 tabs, Login Assistant, cookie/CAPTCHA pause gates) or through **Smart Import** (copy-paste text, HTML, CSV, JSON up to `2 MiB`).
3. Convert foreign prices to **CZK** using keyless central-bank feeds (**CNB** primary, **ECB** fallback, local SQLite cache).
4. Compare flights fairly with strict **search/passenger isolation**, **`price_scope` safety**, **quality tiers**, **duplicate collapsing**, **explicit exclusions**, **strict historical price deltas** (`autorun_run_id` session isolation), plus **read-only Data Explorer (`Tab 5`)**, **zero-API copyable AI Decision Prompt**, and **self-contained shareable HTML export**.

---

## 2. Current State Snapshot (`v0.110`)

| Dimension | Current Verified State | Evidence Source |
| :--- | :--- | :--- |
| **Release Version** | `0.110` (JFK→LAS stabilization: cross-line/overlap `10 CZK` fix, US carriers, export durations/leg times, compact print CSS) | `app/config.py`, `app/__init__.py` |
| **Automated Test Suite** | **110 tests, 0 failures** (`unittest`: 110/110 in `10.435s` offline container; `v0.109` Mint `pytest`: `106 passed, 1 warning in 10.91s`) | Offline run & Mint PDF (`2026-12-29`) |
| **Autonomous Diagnostics (A–J)** | `v0.110` offline `DiagnosticsRunner`: `PASS=10, FAIL=0, WARN=1, SKIP=4`. Last full Linux Mint run (`v0.109`, `2026-12-29T22:21:27Z`): **PASS=15, FAIL=0, WARN=0, SKIP=0** | Container & Mint PDF (`2026-12-29`) |
| **Live Production DB (read-only audit, `v0.109`)** | `flight_scout.db` WAL, `0o600`, `quick_check=ok`, `offers=1056` *(untouched by `v0.110`)* | Diagnostics Check C (`2026-12-29`) |
| **Real-World `v0.109` Checks** | `PRG → IST`: `20/25` links imported (`5` Skyscanner CAPTCHA/cooldown skipped, `0` failed), **`428` offers** (Expedia reached `125` offers, up from `5` in `v0.106` & `45` in `v0.108`); AI Prompt & Shareable HTML Export verified live. `JFK → LAS` exposed 4 bugs fixed in `v0.110`. | Mint Auto-Run summaries & exports (`2026-12-29`) |
| **Next Live Check** | Install `flight-scout-v0.110.zip`, run `./run_full_diagnostics.sh`, and run a fresh `JFK → LAS` search (checking `10 CZK`, US carrier names, AI Prompt/HTML durations & clock times, and compact PDF printing) | Pending on Linux Mint |

---

## 3. What Works Well Today vs. Active Gaps

### Working (Verified)
- Localhost-only FastAPI backend with Host/Origin validation, per-process CSRF token, strict CSP (`style-src 'self'`), HTML stripping, HTTPS-only URL validation, and log/report redaction.
- Persistent XDG data storage (`~/.local/share/flight-scout/`), SQLite WAL mode, backward-compatible migrations through `v0.103` (`autorun_run_id` + `idx_offers_autorun`).
- Search planning, multilingual airport resolution (incl. `COV` vs closed `ADA` guidance), prioritized deep-link batching, and Login Assistant (non-automated Chrome).
- Visible Auto-Run state machine (`IDLE` → `STARTING` → `LOADING` ↔ `WAITING_FOR_HUMAN` / `STOPPED_CAPTCHA` → `COMPLETED` / `STOPPED` / `FAILED`), per-provider cooldown skipping, and `autorun_run_id` attachment.
- Scope-safe `Fastest` & `Best Balance` gates (rejecting `PER_PASSENGER`, `UNKNOWN`, single-leg, `UNVERIFIED`, invalid currency, and airport-mismatched rows).
- Strict historical price comparison rules blocking same-run (`autorun_run_id`) and legacy same-session (`6h` / same UTC date) self-comparisons.

### Key Limitations & Open Issues (See [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md))
- **Kiwi live capture yield (`KI-001`):** `5/5` live `PRG → IST` links returned `offers=0` (`NEEDS_REVIEW`). Unchecked by default in `v0.104` until a real capture arrives; code retained for manual use.
- **Expedia & KAYAK review rate (`KI-008`):** High proportion of real-world captures require review (`15/16` Expedia, `65/65` KAYAK link 1).
- **Skyscanner bot challenges (`KI-007`):** Frequently triggers CAPTCHA/verification on live runs (handled honestly via pause or provider cooldown).
- **Fixed / improved in `v0.105` (offline-tested `86/86`; live Mint re-check pending):** KAYAK loading/header/paid-placement filter + readiness wait (`<100% complete`), Expedia sidebar/count filter, Skyscanner CZ `"Celková cena"`, Kiwi guarantee/self-transfer badge filter, Google Flights singular `"1 adult"` header, Chromium `__CLOSED__` recovery guidance (`Auto-Run All Pending Links`), and `KI-006` `.date-pair-field` CSS fix.
- **Verified live in `v0.104` (`PASS=15`, `80/80 pytest`, `ATH -> FCO`):** `KI-002` (`round trip` wording vs matching GF header), `KI-003` (bare `$` never guessed as `USD`), `KI-004` (`cheapest_eligible` currency & non-`UNVERIFIED` gate with durations optional), Kiwi default-off (`KI-001` mitigated), and `spot_check.py --cheapest-eligible`.

---

## 4. Non-Negotiable Constraints

1. **Local-only:** Bind strictly to `127.0.0.1:8000`; never expose externally.
2. **Zero paid APIs / keys:** Rely only on keyless CNB/ECB feeds and visible user browser sessions.
3. **No stealth / no CAPTCHA bypass:** `headless=False` is hardcoded; pause or skip cleanly on bot walls.
4. **Never wipe user SQLite data:** Migrations must remain backward-compatible and preserve history.
5. **Honesty over fabrication:** Never invent family totals from `PER_PASSENGER` fares, never fabricate missing leg durations, and show `No comparable price history` when uncertain.

---

## 5. Documentation Map

| Document | Purpose |
| :--- | :--- |
| [`HANDOVER.md`](HANDOVER.md) | Recommended reading order & safe developer/AI workflow |
| [`PRODUCT_SPEC.md`](PRODUCT_SPEC.md) | Vision, user journeys, FR/NFR, scope, deferred features |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | System components, runtime, API endpoints, Mermaid diagrams |
| [`DATA_MODEL.md`](DATA_MODEL.md) | Exact 8-table SQLite schema, migrations, ER diagram |
| [`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md) | Parsing, quality tiers, FX, ranking gates, 9 history rules |
| [`DECISIONS.md`](DECISIONS.md) | Architecture Decision Records (ADRs) |
| [`FEATURE_STATUS.md`](FEATURE_STATUS.md) | Evidence-based feature matrix |
| [`USER_GUIDE.md`](USER_GUIDE.md) | Non-technical end-user guide with real `v0.103` screenshots |
| [`OPERATOR_GUIDE.md`](OPERATOR_GUIDE.md) | Setup, maintenance, backup/restore, diagnostics, recovery |
| [`TESTING_AND_VALIDATION.md`](TESTING_AND_VALIDATION.md) | Validation matrix separating offline, Mint, browser, and live checks |
| [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md) | Threat model, controls, redaction, privacy boundaries |
| [`ROADMAP.md`](ROADMAP.md) | Stabilization priorities, planned vs deferred scope |
| [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md) | Active bugs, discrepancies, workarounds, evidence |
| [`CHANGELOG.md`](CHANGELOG.md) | Evidence-backed chronological release history |
| [`DOCUMENTATION_STATUS.md`](DOCUMENTATION_STATUS.md) | Full inventory of new + legacy docs & maintenance rules |
