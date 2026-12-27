# Flight Scout — Project Status

> **Last verified:** `2026-12-27`
> **Application root:** `flight-scout/` (NOT the repository wrapper root)
> **Current version:** `0.103` (`app/__init__.py`, `app/config.py`, `static/index.html`)
> **Single entry point:** Start here (and then read [`HANDOVER.md`](HANDOVER.md)) for any new human or AI engineering session.

---

## 1. Executive Summary

**Flight Scout** (internal series name: *Option A+*) is a local-first, single-user family flight decision-support application built with **Python 3.12**, **FastAPI**, **SQLite (WAL mode)**, **visible Playwright (`headless=False`)**, and **vanilla HTML/CSS/JS**. It runs exclusively on `http://127.0.0.1:8000` with zero paid APIs, zero API keys, and zero CAPTCHA bypass.

Flight Scout helps a traveler or family:
1. Plan round-trip searches across 1–3 destinations with exact passenger compositions (adults, children ages 2–17, lap infants, seat infants) and generate prioritized single-date-pair deep links for 5 providers (**Google Flights**, **Skyscanner**, **KAYAK**, **Kiwi**, **Expedia**).
2. Collect offers either through a **visible, human-paced Chromium session** (1 window × up to 3 tabs, Login Assistant, cookie/CAPTCHA pause gates) or through **Smart Import** (copy-paste text, HTML, CSV, JSON up to `2 MiB`).
3. Convert foreign prices to **CZK** using keyless central-bank feeds (**CNB** primary, **ECB** fallback, local SQLite cache).
4. Compare flights fairly with strict **search/passenger isolation**, **`price_scope` safety**, **quality tiers**, **duplicate collapsing**, **explicit exclusions**, and **strict historical price deltas** (`autorun_run_id` session isolation added in `v0.103`).

---

## 2. Current State Snapshot (`v0.103`)

| Dimension | Current Verified State | Evidence Source |
| :--- | :--- | :--- |
| **Release Version** | `0.103` (incremental stabilization on top of `v0.102`) | `app/config.py:130`, `app/__init__.py` |
| **Automated Test Suite** | **73 tests, 0 failures** (`pytest`: 73 passed, 1 `python_multipart` deprecation warning in `11.24s` on Linux Mint 22.3; `unittest`: 73/73 in stdlib container) | Live Linux Mint diagnostics (`2026-12-27T00:16:48Z`) & local container |
| **Autonomous Diagnostics (A–J)** | **PASS=15, FAIL=0, WARN=0, SKIP=0** on Linux Mint 22.3 (Python `3.12.3`, `.venv`, Google Chrome, 8 CPU / 8946 MiB RAM, 3 max tabs) | User-submitted `diagnostics.json` / `FULL_DIAGNOSTIC_REPORT.pdf` (`2026-12-27`) |
| **Live Production DB (read-only audit)** | `flight_scout.db` in WAL mode, `0o600`, `quick_check=ok`, `offers=2306`, `searches=14`, `fx_rates=31`, `import_batches=282`, `offer_matches=2306`, v0.102 & v0.103 columns present | Diagnostics Check C (`2026-12-27`) |
| **Live Localhost Security** | `127.0.0.1:8000` GET=200, invalid Host/Origin & missing CSRF=403, strict CSP (`style-src 'self'`), 0 inline-style console errors | Diagnostics Check B, I, J (`2026-12-27`) |
| **Real-World Auto-Run (`PRG → IST`, v0.103)** | 20/25 links imported, 5 Skyscanner links skipped (1 CAPTCHA + 4 cooldown), 0 failed, 183 offers saved (`total=176`, `cheapest_eligible=42`, `fastest_eligible=0`, `per_passenger=9`, `needs_review=134`) | User Auto-Run summary (`2026-12-27`) |
| **In-Progress Real-World Run** | 100-link `PRG → LAS, SIN` run (`2 adults, child 6, 1 lap infant, 1 seat infant, 1000 CZK/h`) started on `v0.103`; results not yet analyzed | [`images/05-autorun-loading-v0103.png`](images/05-autorun-loading-v0103.png) |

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
- **Kiwi live capture yield:** In the real `PRG → IST` `v0.103` run, all 5 Kiwi links returned `offers=0` (`NEEDS_REVIEW`).
- **Expedia & KAYAK review rate:** High proportion of real-world captures require review (`15/16` Expedia, `65/65` KAYAK on link 1).
- **Skyscanner bot challenges:** Frequently triggers CAPTCHA/verification on live runs (handled honestly via pause or provider cooldown).
- **Parser heuristics to tighten (documented, NOT modified in docs task):**
  - `_parse_price_scope()` treats `"round trip"` / `"roundtrip"` / `"zpáteční"` as `TOTAL_ITINERARY` (`app/services/parsers.py:286`).
  - `_match_price_token()` infers bare `$` as `"USD"` specifically on Expedia (`app/services/parsers.py:163-165`).
  - `cheapest_eligible` in `app/services/ranking.py:661-665, 699-700` omits explicit `has_valid_currency` and `quality_level != "UNVERIFIED"` checks that `fastest_eligible` and `best_balance` enforce.
- **Cosmetic UI issue:** Narrow `Default Depart / Return` date inputs clip placeholder text in [`images/02-smart-import-v0103.png`](images/02-smart-import-v0103.png).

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
