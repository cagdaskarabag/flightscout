# Flight Scout — Option A+ (v0.103)

> Local-only family flight decision-support system for Linux Mint (`http://127.0.0.1:8000`) featuring visible Playwright Chromium/Chrome automation, multi-provider prioritized deep links, Smart Import reconciliation, keyless CNB/ECB currency conversion, scope-safe CZK rankings, and autonomous QA diagnostics.

**Zero API keys · Visible browser (`headless=False`) · Zero stealth/proxy rotation · Zero CAPTCHA bypass · Strictly localhost-only**

---

## Key Features

- **Prioritized Deep-Link Batches (5 Providers):** Builds `ANCHOR`, `SHOULDER`, and `EXTENDED` round-trip link groups across **Google Flights**, **Skyscanner**, **KAYAK**, **Kiwi**, and **Expedia**. Tracks **theoretical combinations**, **link-represented date pairs**, and **manually researched links** separately with explicit disclosure of supported/unsupported URL parameters.
- **Browser Account & Login Assistant (`~/.local/share/flight-scout/data/browser_profile`):** Launches a plain, non-automated system Chrome/Chromium window (without Playwright WebDriver flags) with separate tabs per provider so you can sign in and clear cookie banners once before running automation.
- **1-Window × Up-to-3-Tab Assisted Runner:** Detects system CPU & RAM (`assess_parallel_capacity`) to run up to **3 distinct providers concurrently** in separate tabs inside one persistent browser window while enforcing per-provider human pacing (`90–180s` recommended default).
- **CAPTCHA Pause & Per-Provider Skip Controls:** Stops or pauses cleanly when a CAPTCHA/bot gate is detected (`STOPPED_CAPTCHA`), keeps the Chrome window open on screen, raises a sticky UI alert + optional desktop notification + audio beep, and lets you either solve it & continue or click **`Skip [Provider] & Continue Others`** without losing remaining providers.
- **Smart Import, Data Quality & URL Attribution:** Parses plain text, sanitized HTML snippets, CSV, and JSON (plus manual structured fallback), classifies offers cleanly into `VERIFIED`, `PARTIALLY_VERIFIED`, and `UNVERIFIED`, tracks `DIRECT_URL` vs `SEARCH_URL` vs `NONE`, detects airport mismatches (`IST` vs `SAW`), rejects ancillary bag/seat fees and sidebars/ads, and preserves `unparseable_blocks` honestly.
- **Keyless Central-Bank FX & Scope-Safe CZK Rankings:** Uses live Czech National Bank (`daily.txt`, primary) and European Central Bank (`eurofxref-daily.xml`, fallback) feeds cached in SQLite with `Decimal` precision and manual overrides. Strictly isolates `TOTAL_ITINERARY`, `PER_PASSENGER`, `UNKNOWN`, and `passenger_signature`, requires both outbound & return leg durations for **Fastest**, and supports cross-search **Destination** filtering with strict passenger isolation.
- **Import-Driven Price History:** Enriches Compare & Rankings rows with capture date, origin search label, and strictly comparable historical price deltas (`price_history`) or explicit `"No comparable price history"`, while keeping `EXACT` / `APPROXIMATE` / `NON_COMPARABLE` match logs in History.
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
- **Upgrading from an older release that stored `data/` inside `flight-scout/`:** Extract the new ZIP over your existing folder once (`unzip -o flight-scout-option-a.zip`) and run `./kurulum.sh` — Flight Scout automatically migrates your WAL database, cookies, and reports into `~/.local/share/flight-scout/` cleanly.

### 3. First-Time Login & Automated Test Search (`PRG -> IST`)

```bash
# Terminal 2 — opens a clean non-automated browser first so you can sign in & accept cookies:
.venv/bin/python run_prg_ist_test_search.py --open-login
```

### 4. Audit Real Imported Offers (`spot_check.py`)

```bash
.venv/bin/python spot_check.py --per-source 3 --total 10
```

Randomly samples offers across every provider in `~/.local/share/flight-scout/data/flight_scout.db` (read-only), prints extracted prices, scopes, durations, stops, excerpts, and clickable verification links so you can spot-check accuracy against the live sites.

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
| [**Architecture & Data Model**](docs/architecture.md) | Module layout, SQLite WAL schema, request lifecycle, single-window tab pool, and reporting retention. |
| [**Setup, Launchers & CLI**](docs/setup-and-cli.md) | `kurulum.sh` / `start.sh` behavior, Google Chrome vs Playwright Chromium keyring handling, and CLI flags. |
| [**Providers & Smart Import**](docs/providers-and-smart-import.md) | 5 deep-link URL formats, honest parameter caveats, multi-format parsing, airport mismatch flags, and reconciliation. |
| [**Visible Automation & CAPTCHA Handling**](docs/automation-and-captcha.md) | Pacing presets, consent/login workflow, `STOPPED_CAPTCHA` pause gate, Skip Provider controls, and 3-layer alerts. |
| [**FX Conversion, Ranking & History**](docs/ranking-fx-and-history.md) | CNB/ECB parsing, `Decimal` arithmetic, `price_scope` isolation, `Best Balance` formula, and `EXACT`/`APPROXIMATE` matching. |
| [**Localhost HTTP API Reference**](docs/api-reference.md) | All GET/POST/PATCH endpoints, CSRF & Host/Origin headers, request schemas, and response shapes. |
| [**Security & Troubleshooting**](docs/security-and-troubleshooting.md) | Security controls, atomic reporting, log redaction, and fixes for common runtime issues. |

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
│   │   ├── fx.py                # Keyless CNB/ECB parser, SQLite FX cache & manual override
│   │   ├── matching.py          # Comparable itinerary snapshot matcher
│   │   ├── parsers.py           # Source-aware text/HTML/CSV/JSON parsers + quality scoring
│   │   └── ranking.py           # Scope-safe Cheapest, Fastest, Best Balance, Destination & History
│   └── utils/
│       └── security.py          # Validators, safe Decimal parser, HTML sanitizer, secret redactor
├── static/
│   ├── index.html               # 4-tab responsive localhost web console
│   ├── css/styles.css           # Stylesheet
│   └── js/app.js                # Vanilla JS frontend (DOM-safe createElement/textContent)
└── tests/                       # Offline unit tests + v0.101–v0.103 acceptance tests + sample fixtures
```

---

## Verification Status

Verified on Python 3.11+ offline test suite (`test_airports`, `test_auto_runner`, `test_deeplinks`, `test_fx`, `test_matching`, `test_parsers`, `test_ranking`, `test_security_reporting`, `test_v101_acceptance`, `test_v102_acceptance`):

- **Offline Test Suite & Autonomous QA (`run_full_diagnostics.sh`):** All unit & acceptance tests passing, covering Auto-Run pause/skip synchronization, destination + pax isolation, Fastest leg-duration enforcement, granular quality tiers, Skyscanner/KAYAK/Kiwi/Expedia parsing, source URL distinction, historical price comparisons, CLI CZK display fix, and HTML/PDF/JSON/manifest diagnostics generation.
- **Security Controls:** Verified `403` rejections for bad `Host`, bad `Origin`, and missing `X-CSRF-Token`, plus CSP/nosniff/DENY headers, secret redaction, and `0o600` SQLite WAL database.

---

## Limitations & Responsible Use

- **Personal Use & Provider Terms:** Third-party flight portals may restrict automated access in their Terms of Service. Flight Scout is strictly intended for personal, human-paced, visible-browser decision support — never for bulk collection, commercial use, or unattended crawling.
- Flight Scout does **not** bypass CAPTCHAs, rotate proxies, or use stealth plugins. Sites protected by PerimeterX/anti-bot walls (commonly Skyscanner or high-frequency Expedia/KAYAK queries) may prompt for human verification; use `Slow Human Pace` and **Skip Provider & Continue Others** when needed.
- Deep links encode one `(origin, destination, departure_date, return_date)` pair per URL. Unsupported provider filters (such as stay tolerance sweeps or checked baggage filters) are always disclosed per link card.
- Currency conversions rely strictly on cached CNB, ECB, or manual user rates — missing rates are never estimated.
