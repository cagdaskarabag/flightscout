# Flight Scout — Option A+ (v0.110)

> Local-only family flight decision-support system for Linux Mint (`http://127.0.0.1:8000`) featuring visible Playwright Chromium/Chrome automation, multi-provider prioritized deep links, Smart Import reconciliation, keyless CNB/ECB currency conversion, scope-safe CZK rankings, and autonomous QA diagnostics.

**Zero API keys · Visible browser (`headless=False`) · Zero stealth/proxy rotation · Zero CAPTCHA bypass · Strictly localhost-only**

---

## Key Features

- **Prioritized Deep-Link Batches (5 Providers):** Builds `ANCHOR`, `SHOULDER`, and `EXTENDED` round-trip link groups across **Google Flights**, **Skyscanner**, **KAYAK**, **Kiwi** *(unchecked by default since `v0.104` until live DOM capture is verified; still selectable manually)*, and **Expedia**. Tracks **theoretical combinations**, **link-represented date pairs**, and **manually researched links** separately with explicit disclosure of supported/unsupported URL parameters.
- **Browser Account & Login Assistant (`~/.local/share/flight-scout/data/browser_profile`):** Launches a plain, non-automated system Chrome/Chromium window (without Playwright WebDriver flags) with separate tabs per provider so you can sign in and clear cookie banners once before running automation.
- **1-Window × Up-to-3-Tab Assisted Runner:** Detects system CPU & RAM (`assess_parallel_capacity`) to run up to **3 distinct providers concurrently** in separate tabs inside one persistent browser window while enforcing per-provider human pacing (`90–180s` recommended default).
- **CAPTCHA Pause & Per-Provider Skip Controls:** Stops or pauses cleanly when a CAPTCHA/bot gate is detected (`STOPPED_CAPTCHA`), keeps the Chrome window open on screen, raises a sticky UI alert + optional desktop notification + audio beep, and lets you either solve it & continue or click **`Skip [Provider] & Continue Others`** without losing remaining providers. If a tab is closed accidentally, completed links remain saved and **`Auto-Run All Pending Links`** resumes remaining links (`v0.105`).
- **Smart Import, Data Quality & URL Attribution:** Parses plain text, sanitized HTML snippets, CSV, and JSON (plus manual structured fallback), classifies offers cleanly into `VERIFIED`, `PARTIALLY_VERIFIED`, and `UNVERIFIED`, tracks `DIRECT_URL` vs `SEARCH_URL` vs `NONE`, detects airport mismatches (`IST` vs `SAW`), rejects bare `$` currency guesses and `"round trip"`-only scope assumptions (`v0.104`), recognizes Skyscanner CZ `"Celková cena"` & GF `"1 adult"` headers, rejects KAYAK loading/header/paid-placement blocks, Expedia filter sidebars & count rows, and Kiwi guarantee/self-transfer badges (`v0.105`), and preserves `unparseable_blocks` honestly.
- **Keyless Central-Bank FX & Scope-Safe CZK Rankings:** Uses live Czech National Bank (`daily.txt`, primary) and European Central Bank (`eurofxref-daily.xml`, fallback) feeds cached in SQLite with `Decimal` precision and manual overrides. Strictly isolates `TOTAL_ITINERARY`, `PER_PASSENGER`, `UNKNOWN`, and `passenger_signature`, requires valid currency & non-`UNVERIFIED` quality for **Cheapest** (durations optional), requires both outbound & return leg durations for **Fastest**, and supports cross-search **Destination** filtering with strict passenger isolation.
- **Wave 1 Data & Decision Tools (`v0.106`):** Read-only **Tab 5 Data Explorer** (`mode=ro`, filters, KPIs, pagination, Parsed ↔ Sanitized Raw inspector), zero-API **AI Decision Assistant** (deterministic copy-ready prompt for ChatGPT/Gemini with anti-hallucination rules), and **Shareable Single-File HTML Export** (`GET /api/rankings/export`, `html.escape()`, zero scripts/CDNs).
- **Hardened Localhost Security & Persistent XDG State:** Strict `Host` / `Origin` + per-process CSRF validation, `X-Frame-Options: DENY`, strict CSP, XSS-safe DOM rendering (`createElement` + `textContent`), `0o600` SQLite WAL database, and runtime state stored under `~/.local/share/flight-scout/` so updating the code folder never deletes saved searches, offers, FX cache, or cookies.

---

## System Architecture

```text
+-----------------------------------------------------------------------+
|  User Interfaces (http://127.0.0.1:8000 & CLI Scripts)                |
|  - Web SPA (static/index.html + static/js/app.js)                     |
|  - run_prg_ist_test_search.py  |  run_local_verification.py           |
+-----------------------------------+-----------------------------------+
                                    |  Host / Origin + X-CSRF-Token
                                    v
+-----------------------------------------------------------------------+
|  FastAPI Backend (app/main.py)                                        |
|  - Localhost security middleware & security headers                   |
|  - REST endpoints (/api/searches, /api/imports, /api/auto/*, /api/fx) |
+-------+--------------------+---------------------+--------------------+
        |                    |                     |
        v                    v                     v
+---------------+   +--------------------+   +--------------------------+
| Link Planner  |   | Visible Browser    |   | Import, FX & Analytics   |
| - airports.py |   | - auto_runner.py   |   | - parsers.py             |
| - deeplinks.py|   | - 1 win × ≤3 tabs  |   | - fx.py (CNB -> ECB)     |
|               |   | - pause/skip gates |   | - ranking.py / matching  |
+-------+-------+   +---------+----------+   +------------+-------------+
        |                     |                           |
        v                     v                           v
+-----------------------------------------------------------------------+
|  Local Persistence & Audit (~/.local/share/flight-scout/, 0o600/0o700)   |
|  - data/flight_scout.db (SQLite WAL mode — survives code upgrades!)   |
|  - data/browser_profile/ (persistent cookies & consent state)         |
|  - reports/YYYY-MM-DD_HHMMSS/ (atomic report.md, redacted logs)       |
+-----------------------------------------------------------------------+
```

---

## Quick Start (Linux Mint 22.3)

### 1. Install into isolated `.venv`

```bash
cd flight-scout
chmod +x kurulum.sh start.sh
./kurulum.sh
```

> If Playwright asks for OS-level shared libraries for Chromium, run:
> ```bash
> sudo .venv/bin/python -m playwright install-deps chromium
> ```

### 2. Start the Local Server (`127.0.0.1:8000`)

```bash
./start.sh
```

`./start.sh` frees any stale `127.0.0.1:8000` listener, starts Uvicorn in the background, writes `flight_scout.pid` inside `~/.local/share/flight-scout/data/`, and leaves your terminal free. Pass `--foreground` to keep logs attached (`Ctrl+C` to stop), or click **Terminate Flight Scout** in the top bar of `http://127.0.0.1:8000`.

### Upgrading Without Losing Saved Data

All runtime state (`flight_scout.db`, `browser_profile/`, `reports/`, `flight_scout.pid`) is stored outside the code folder at `~/.local/share/flight-scout/` (override with `FLIGHT_SCOUT_HOME=/path` or set `FLIGHT_SCOUT_PORTABLE=1` to keep everything inside the folder).
- **Normal updates (once on `~/.local/share/flight-scout/`):** You can safely delete the old `flight-scout/` code folder, unzip the new release, and run `./kurulum.sh && ./start.sh` — all saved offers, FX cache, and logins remain intact.
- **Upgrading from an older release that stored `data/` inside `flight-scout/`:** Extract the new ZIP over your existing folder once (`unzip -o flight-scout-v0.110.zip`) and run `./kurulum.sh` — Flight Scout automatically migrates your WAL database, cookies, and reports into `~/.local/share/flight-scout/` cleanly.

### 3. First-Time Login & Automated Test Search (`PRG -> IST`)

```bash
# Terminal 2 — opens a clean non-automated browser first so you can sign in & accept cookies:
.venv/bin/python run_prg_ist_test_search.py --open-login
```

### 4. Audit Real Imported Offers (`spot_check.py`)

```bash
.venv/bin/python spot_check.py --cheapest-eligible --per-source 3 --total 10
```

Randomly samples offers across every provider in `~/.local/share/flight-scout/data/flight_scout.db` (read-only `mode=ro`), optionally scoped via `--search-id` and `--cheapest-eligible`, prints extracted prices, scopes, separate `OutDur` / `RetDur` leg durations, stops, excerpts, and clickable verification links so you can spot-check accuracy against the live sites.

### 5. Autonomous Full QA & Diagnostics Suite

```bash
./run_full_diagnostics.sh
```

Safely executes Categories **A–J** (environment, security, read-only SQLite audit, offline tests, Auto-Run state transitions, parsers/FX/quality, ranking/history, CLI formatting, read-only live server probe, and isolated headless UI screenshot capture when Playwright is installed) and writes `FULL_DIAGNOSTIC_REPORT.html`, `FULL_DIAGNOSTIC_REPORT.pdf`, `diagnostics.json`, `diagnostics.log`, `screenshots/`, and `manifest.json` inside `~/.local/share/flight-scout/reports/diagnostics/YYYY-MM-DD_HHMMSS/`.

You can also run the standalone text verification bundle:

```bash
.venv/bin/python run_local_verification.py
```

> **Tip after first run:** Visit Tab **4. History & Sources** and click **Refresh CNB/ECB Rates** so `EUR`/`USD`/`GBP` offers imported from KAYAK, Expedia, or Kiwi are converted into CZK for **Cheapest** and **Best Balance** rankings.

---

## Documentation (`docs/`)

| Guide | Contents |
| :--- | :--- |
| [**Project Status**](docs/PROJECT_STATUS.md) | Current `v0.110` snapshot, verified evidence summary, and non-negotiable constraints. |
| [**Developer Handover**](docs/HANDOVER.md) | Recommended reading order, active gaps, and mandatory `vXXX` release docs checklist. |
| [**Architecture & API**](docs/ARCHITECTURE.md) | Module layout, runtime paths, Auto-Run state machine, and REST endpoints. |
| [**Data Model & Migrations**](docs/DATA_MODEL.md) | Exact 8-table SQLite WAL schema, indexes, ER diagram, and additive migrations. |
| [**Data Quality, FX & Ranking**](docs/DATA_QUALITY_AND_RANKING.md) | `v0.104`–`v0.110` price regex/overlap fix, US carriers, strict `price_scope`, CNB/ECB FX, and 9-rule history guards. |
| [**End-User Guide**](docs/USER_GUIDE.md) | Plain-language walkthrough of all 5 tabs, exports, and compact PDF printing. |
| [**Operator Guide**](docs/OPERATOR_GUIDE.md) | Installation, upgrades, backup/restore, `spot_check.py`, diagnostics, and recovery. |
| [**Testing & Validation**](docs/TESTING_AND_VALIDATION.md) | Offline vs Linux Mint vs live-site verification matrix (`110` tests). |
| [**Security & Privacy**](docs/SECURITY_AND_PRIVACY.md) | Localhost security controls, strict CSP, secret redaction, and trust boundaries. |
| [**Known Issues**](docs/KNOWN_ISSUES.md) & [**Changelog**](docs/CHANGELOG.md) | Issues (`KI-001`–`KI-015`), `v0.107`–`v0.110` fixes, and release history. |
| [**Documentation Inventory**](docs/DOCUMENTATION_STATUS.md) | Full index of canonical docs, legacy references, and mandatory release sync rules. |

---

## Repository Structure

```text
flight-scout/
├── README.md
├── CONTRIBUTING.md
├── .gitignore
├── kurulum.sh                   # Idempotent Linux Mint .venv installer & test check
├── start.sh                     # Non-root localhost:8000 launcher (background / --foreground)
├── requirements.txt             # Pinned Python dependencies (FastAPI, Uvicorn, Playwright, pytest)
├── run_full_diagnostics.sh      # Autonomous QA & diagnostics runner (HTML/PDF/JSON/log/screenshots)
├── run_prg_ist_test_search.py   # End-to-end PRG -> IST CLI runner with login & CAPTCHA controls
├── run_local_verification.py    # 8-section diagnostic, security & spot-check script
├── spot_check.py                # Read-only random offer sampler for live accuracy checks
├── docs/                        # Detailed technical documentation
├── app/
│   ├── config.py                # Paths, 127.0.0.1:8000 bind rules, CNB/ECB URLs, size caps
│   ├── db.py                    # SQLite WAL repository & schema initialization
│   ├── diagnostics.py           # Categories A-J QA suite & PDF/HTML/JSON artifact generator
│   ├── main.py                  # FastAPI server, middleware, API endpoints
│   ├── models.py                # Dataclasses & enums (PriceScope, QualityLevel, SourceUrlType, ...)
│   ├── reporting/
│   │   └── reporter.py          # Atomic report.md writer, redaction, 30-run / 500 MiB pruning
│   ├── services/
│   │   ├── airports.py          # Multilingual city/IATA resolution & primary airport ranking
│   │   ├── auto_runner.py       # Visible Playwright 1-window × ≤3-tab runner & Login Assistant
│   │   ├── deeplinks.py         # Prioritized ANCHOR/SHOULDER/EXTENDED batch & URL builders
│   │   ├── export_report.py     # Copyable AI decision prompt & single-file HTML report builder
│   │   ├── fx.py                # Keyless CNB/ECB parser, SQLite FX cache & manual override
│   │   ├── matching.py          # Comparable itinerary snapshot matcher
│   │   ├── parsers.py           # Source-aware text/HTML/CSV/JSON parsers + quality scoring
│   │   └── ranking.py           # Scope-safe Cheapest, Fastest, Best Balance, Destination & History
│   └── utils/
│       └── security.py          # Validators, safe Decimal parser, HTML sanitizer, secret redactor
├── static/
│   ├── index.html               # 5-tab responsive localhost web console
│   ├── css/styles.css           # Stylesheet
│   └── js/app.js                # Vanilla JS frontend (DOM-safe createElement/textContent)
└── tests/                       # Offline unit tests + v0.101–v0.110 acceptance tests + sample fixtures
```

---

## Verification Status

Verified on Python 3.11+ offline test suite across all 18 modules (`test_airports`, `test_auto_runner`, `test_deeplinks`, `test_fx`, `test_matching`, `test_parsers`, `test_ranking`, `test_security_reporting`, `test_v101_acceptance`–`test_v106_acceptance`, `test_v107_live_captures`, `test_v108_real_fixes`, `test_v109_export_ui`, `test_v110_jfk_las_fixes`):

- **Offline Test Suite (`v0.110`):** **110/110 tests passing** (`unittest`, `10.435s`), covering cross-line/overlap `10 CZK` fix (`\u202f`), US domestic carriers + country-name guards, AI Prompt & HTML export durations/leg times, and compact `@media print` CSS.
- **Live Linux Mint Verification:** Last full **Diagnostics A–J** run (`PASS=15, FAIL=0, WARN=0, SKIP=0`, `106` `pytest` passed, `PRG → IST` `428` offers / Expedia `125`, AI Prompt & Shareable HTML working) was executed on `v0.109` (`2026-12-29T22:21:27Z`); re-run `./run_full_diagnostics.sh` and a fresh `JFK → LAS` check after upgrading to `v0.110`.
- **Security Controls:** Verified `403` rejections for bad `Host`, bad `Origin`, and missing `X-CSRF-Token`, plus strict CSP (`style-src 'self'`), nosniff/DENY headers, secret redaction, and `0o600` SQLite WAL database.

---

## Limitations & Responsible Use

- **Personal Use & Provider Terms:** Third-party flight portals may restrict automated access in their Terms of Service. Flight Scout is strictly intended for personal, human-paced, visible-browser decision support — never for bulk collection, commercial use, or unattended crawling.
- Flight Scout does **not** bypass CAPTCHAs, rotate proxies, or use stealth plugins. Sites protected by PerimeterX/anti-bot walls (commonly Skyscanner or high-frequency Expedia/KAYAK queries) may prompt for human verification; use `Slow Human Pace` and **Skip Provider & Continue Others** when needed.
- Deep links encode one `(origin, destination, departure_date, return_date)` pair per URL. Unsupported provider filters (such as stay tolerance sweeps or checked baggage filters) are always disclosed per link card.
- Currency conversions rely strictly on cached CNB, ECB, or manual user rates — missing rates are never estimated.
