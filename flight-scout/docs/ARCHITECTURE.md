# Flight Scout — Architecture

> **Version covered:** `0.103`
> **Last verified:** `2026-12-27`
> **Application root:** `flight-scout/` (The repository root contains a separate web wrapper shell and downloadable ZIP packaging; **the actual Python app lives inside `flight-scout/`**.)
> **Related docs:** [`DATA_MODEL.md`](DATA_MODEL.md) · [`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md) · [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md) · [`OPERATOR_GUIDE.md`](OPERATOR_GUIDE.md)

---

## 1. High-Level System Architecture

Flight Scout is a single-host, single-process Python web application (`uvicorn` + `FastAPI`) serving a static vanilla HTML/CSS/JS frontend exclusively over `127.0.0.1:8000`, backed by SQLite (WAL mode) and an optional visible Chromium/Chrome controller via Playwright.

```mermaid
flowchart TB
    User["User (Local Browser)"] -->|HTTP 127.0.0.1:8000 + CSRF| MW["Localhost Security Middleware\n(Host/Origin/CSRF/Strict CSP)"]
    MW --> API["FastAPI REST API\n(app/main.py)"]
    MW --> Static["Static UI\n(static/index.html, css, js)"]

    subgraph Core["Core Services (flight-scout/app/)"]
        Airports["airports.py\n(Multilingual IATA)"]
        Deeplinks["deeplinks.py\n(5 Providers, 3 Tiers)"]
        Parsers["parsers.py\n(Text/HTML/CSV/JSON)"]
        FX["fx.py\n(CNB/ECB Decimal Cache)"]
        Matching["matching.py\n(EXACT/APPROX/NON_COMP)"]
        Ranking["ranking.py\n(Isolation, Gates, History)"]
        Reporter["reporting/reporter.py\n(Atomic Logs & Redaction)"]
        Security["utils/security.py\n(Validators & Sanitizer)"]
    end

    API --> Airports
    API --> Deeplinks
    API --> Parsers
    API --> FX
    API --> Matching
    API --> Ranking
    API --> Reporter
    API --> Security

    API --> Runner["AutoRunner\n(app/services/auto_runner.py)"]
    Runner -->|subprocess.Popen\nno automation flags| LoginChrome["System Chrome\n(Login Assistant)"]
    Runner -->|Playwright async\nheadless=False, 1 win x <=3 tabs| AutoChrome["Visible Chrome/Chromium\n(Auto-Run Pool)"]
    AutoChrome -->|document.body.innerText| API

    API --> Repo["FlightScoutRepository\n(app/db.py)"]
    Repo --> DB[("SQLite WAL\n~/.local/share/flight-scout/\ndata/flight_scout.db (0o600)")]
    LoginChrome -.-> Profile[("Persistent Browser Profile\n.../data/browser_profile (0o700)")]
    AutoChrome -.-> Profile
    AutoChrome -.-> UBlock["Optional uBlock Rules\n.../data/extensions/ublock (0o700)"]

    FX -.->|Explicit Refresh Only\nallow_network=True| CentralBanks["CNB daily.txt (Primary)\nECB XML (Fallback)"]
    Reporter --> Reports[("Per-Run Reports\n.../reports/YYYY-MM-DD_HHMMSS/")]
```

---

## 2. Module Responsibilities

| Layer | Path | Key Responsibility |
| :--- | :--- | :--- |
| **Entry & API** | `app/main.py` | FastAPI lifespan, `localhost_security_middleware`, CSRF token, 25 HTTP endpoints, `_run_import_pipeline()`, `_auto_import_callback()`. |
| **Configuration** | `app/config.py` | `APP_VERSION = "0.103"`, `resolve_state_dir()` (XDG / `FLIGHT_SCOUT_HOME` / `FLIGHT_SCOUT_PORTABLE=1`), legacy state migration, limits, CNB/ECB URLs, uBlock launch args. |
| **Domain Models** | `app/models.py` | Enums (`PriceScope`, `FreshnessStatus`, `VerificationStatus`, `BaggageStatus`, `MatchType`, `RunStatus`, `SourceUrlType`, `QualityLevel`) and dataclasses (`SearchPlan`, `PassengerComposition`, `DeepLinkBatch`, `DeepLinkItem`, `FlightOffer`, `FxRateRecord`, `MatchResult`). |
| **Persistence** | `app/db.py` | `connect_db()`, `init_db()`, additive migrations (`OFFER_MATCHES_MIGRATIONS`, `IMPORT_BATCHES_MIGRATIONS`, `OFFERS_MIGRATIONS`), `FlightScoutRepository`. |
| **Airports** | `app/services/airports.py` | Multilingual city/airport search, IATA resolution, primary-airport ordering (e.g., `COV` primary, closed `ADA` non-primary with warning). |
| **Deep Links** | `app/services/deeplinks.py` | `ANCHOR` / `SHOULDER` / `EXTENDED` prioritized sampling, HTTPS deep-link builders for 5 providers, supported/unsupported parameter disclosure. |
| **Browser Runner** | `app/services/auto_runner.py` | System browser detection, capacity assessment (`/proc/meminfo`), non-automated Login Assistant, visible 1-window × ≤3-tab async Playwright pool, cookie/CAPTCHA pause gates, `autorun_run_id` generation. |
| **Parsers** | `app/services/parsers.py` | Source detection, multi-format extraction (`text`, `html`, `csv`, `json`), ad/noise stripping, leg-duration/scope parsing, `classify_offer_quality()`, airport mismatch checks. |
| **FX Conversion** | `app/services/fx.py` | Keyless CNB `daily.txt` primary + ECB XML fallback, `18h` TTL cache, exact `Decimal` conversion (`allow_network=False` during imports), manual override. |
| **History Matcher** | `app/services/matching.py` | Pairwise comparison (`compare_two_offers`, `match_offer_against_history`) classifying `EXACT`, `APPROXIMATE`, or `NON_COMPARABLE` with native-vs-FX delta separation. |
| **Ranking Engine** | `app/services/ranking.py` | Search/pax isolation, quality-first deduplication, `Cheapest` / `Fastest` / `Best Balance` / `per_passenger_only`, `summarize_exclusions()`, strict `_find_historical_comparison()`, display duration labels. |
| **Reporting** | `app/reporting/reporter.py` | Atomic `report.md` writer, allowlisted `environment.txt`, redacting log handler, capped diagnostic excerpts (`64 KiB`), pruning (`30` runs / `500 MiB`). |
| **Security Utils** | `app/utils/security.py` | IATA/date/HTTPS validators, `parse_decimal_safe()`, `strip_html_safely()`, `validate_host_and_origin()`, `sanitize_text_for_log()`. |
| **Diagnostics** | `app/diagnostics.py` | Autonomous QA runner (`Categories A–J`) producing JSON, HTML, PDF, and isolated headless Playwright UI screenshots without modifying the live DB. |
| **Frontend UI** | `static/index.html`, `static/css/`, `static/js/app.js` | 4-tab vanilla SPA with zero inline scripts/styles (strict CSP compliant), `createElement`/`textContent` DOM rendering, print-friendly CSS. |
| **Optional Extension** | `extensions/ublock/` | Lightweight bundled declarativeNetRequest ad-noise filter (`manifest.json`, `rules.json`) copied to `~/.local/share/flight-scout/data/extensions/ublock/`. Not a stealth or CAPTCHA-bypass tool. |

---

## 3. Runtime & Persistent State Layout

By default, runtime data is stored **outside the repository folder** so code upgrades never overwrite user data:

```text
~/.local/share/flight-scout/          (override: FLIGHT_SCOUT_HOME or FLIGHT_SCOUT_PORTABLE=1)
├── data/                             (0o700)
│   ├── flight_scout.db               (0o600, SQLite WAL + -wal/-shm sidecars)
│   ├── flight_scout.pid              (0o600, created by start.sh, removed on clean shutdown)
│   ├── browser_profile/              (0o700, shared Chrome/Chromium cookies & logins)
│   └── extensions/ublock/            (0o700, optional local ad-noise filter rules)
└── reports/                          (0o700, max 30 folders / 500 MiB)
    ├── YYYY-MM-DD_HHMMSS/            (per-server-run logs, report.md, environment.txt, diagnostics/)
    └── diagnostics/YYYY-MM-DD_HHMMSS/ (autonomous QA JSON, HTML, PDF, screenshots/)
```

`migrate_legacy_state()` runs automatically at startup (`app/main.py:85`) to copy any legacy in-folder `data/` and `reports/` cleanly using SQLite's online backup API.

---

## 4. Visible Browser Lifecycle & Auto-Run State Machine

- **Browser Detection Priority (`detect_browser_binary()`):** System Google Chrome → Microsoft Edge → Brave → System Chromium → Playwright Chromium cache.
- **Profile Sharing:** Both Login Assistant (`subprocess.Popen` without `--enable-automation`) and Auto-Run (`launch_persistent_context` with `headless=False`) share `browser_profile/` and pass `ignore_default_args=["--password-store=basic"]` for consistent Linux OS keyring cookie encryption.
- **Concurrency & Pacing:** `assess_parallel_capacity(requested_max=3)` inspects `/proc/meminfo` (`220 MiB`/tab, `1200 MiB` OS headroom) and CPU cores. At most **1 browser window × 3 tabs**, strictly **≤ 1 active tab per provider domain**.
  - `slow` (default): `90–180s` randomized same-provider cooldown
  - `moderate`: `40–80s`
  - `gentle`: `15–30s`
- **Challenge Detection:** `CAPTCHA_PATTERNS` (16 regex patterns covering EN/CS bot walls) and `CONSENT_PATTERNS` (15 regex patterns covering EN/CS/TR cookie walls).
- **Session Identity (`v0.103`):** Each Auto-Run generates a unique `run_id` (`autorun_run_id`) attached to every `AutoRunLinkTask`, propagated through `_auto_import_callback()` → `_run_import_pipeline()` → `import_batches.autorun_run_id` & `offers.autorun_run_id`.

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> STARTING: POST /api/auto/start
    STARTING --> LOADING: Browser pool ready (run_id created)
    STARTING --> FAILED: Launch error / Playwright missing

    LOADING --> WAITING_FOR_HUMAN: Cookie/consent wall detected
    LOADING --> STOPPED_CAPTCHA: CAPTCHA detected (stop_on_captcha=true)
    LOADING --> LOADING: AUTO_SKIPPED_CAPTCHA / AUTO_SKIPPED_COOLDOWN (stop_on_captcha=false)

    WAITING_FOR_HUMAN --> LOADING: resume / skip / skip-provider
    STOPPED_CAPTCHA --> LOADING: resume / skip / skip-provider
    WAITING_FOR_HUMAN --> STOPPED: POST /api/auto/stop
    STOPPED_CAPTCHA --> STOPPED: POST /api/auto/stop

    LOADING --> COMPLETED: Queue drained
    LOADING --> STOPPED: POST /api/auto/stop
    LOADING --> FAILED: Browser closed (__CLOSED__) or fatal error

    COMPLETED --> [*]
    STOPPED --> [*]
    FAILED --> [*]
```

---

## 5. Background Execution Model

- FastAPI handles HTTP requests on Uvicorn's main event loop (`127.0.0.1:8000`, `--no-access-log`).
- `AutoRunner.start()` launches a background daemon thread running an `asyncio` event loop (`_run_async_browser_pool`) so HTTP polling (`GET /api/auto/status`) and control actions (`resume`, `skip`, `skip-provider`, `stop`) remain non-blocking.
- Pause coordination uses `pause_gate` (`asyncio.Event` / thread-safe signaling) and `human_gate_lock` so all sibling tabs freeze immediately when one tab hits a consent/CAPTCHA wall.
- Database writes during Auto-Run execute inside `_do_import()` calling `_run_import_pipeline()` with SQLite `busy_timeout=5000` and WAL mode.

---

## 6. REST API Endpoint Inventory (`app/main.py`)

All mutating endpoints (`POST`, `PUT`, `PATCH`, `DELETE`) require header `X-CSRF-Token` matching the per-process token returned by `GET /api/bootstrap`. All requests enforce `validate_host_and_origin()`.

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/` | Serves `static/index.html` |
| `GET` | `/api/bootstrap` | Returns `version`, `csrf_token`, `sources`, `defaults`, `capacity`, `browser`, `state_dir`, latest search info |
| `GET` | `/api/airports` | Autocomplete search over multilingual airport catalog |
| `POST` | `/api/searches` | Validate inputs, resolve IATA codes, generate prioritized link batches, persist search |
| `GET` | `/api/searches` | List saved searches (newest first) |
| `GET` | `/api/searches/{search_id}` | Fetch single search with its batches and deep-link items |
| `POST` | `/api/links/{link_id}/status` | Toggle `opened_or_researched` flag and update counter |
| `POST` | `/api/imports` | Smart Import from pasted text/HTML/CSV/JSON |
| `POST` | `/api/imports/upload` | Smart Import from uploaded local file (`≤ 2 MiB`) |
| `PATCH` | `/api/offers/{offer_id}` | Inline confirmation/update of `price_scope`, leg durations, `layover_included`, baggage, etc. |
| `GET` | `/api/rankings` | Scope-isolated rankings (`search_id`, `value_per_hour`, `destination`, `route`, `source`, `pax_signature`, `include_all`) |
| `GET` | `/api/history` | Recent `import_batches`, `offer_matches`, and `source_verifications` |
| `GET` | `/api/fx` | List cached SQLite `fx_rates` |
| `POST` | `/api/fx/refresh` | Fetch CNB primary / ECB fallback exchange rates and store in SQLite |
| `POST` | `/api/fx/manual` | Save manual CZK exchange rate override |
| `GET` | `/api/auto/status` | Live snapshot of `AutoRunState` (state, counters, `results[]`, `run_id`, pause info) |
| `POST` | `/api/auto/start` | Start visible Playwright Auto-Run (`search_id`, optional `batch_id`, `pacing_mode`, `stop_on_captcha`, `skip_sources`, `max_links`) |
| `POST` | `/api/auto/resume` | Signal human solved cookie/CAPTCHA and capture current page |
| `POST` | `/api/auto/skip` | Skip only the current paused link |
| `POST` | `/api/auto/skip-provider` | Block current provider for this run (cooldown remaining links) and continue others |
| `POST` | `/api/auto/stop` | Stop Auto-Run and close automated browser cleanly |
| `GET` | `/api/browser/login-status` | Return Login Assistant running state & detected browser binary |
| `POST` | `/api/browser/open-login` | Spawn non-automated Chrome window with selected provider tabs |
| `POST` | `/api/browser/close-login` | Close Login Assistant window so cookies flush before Auto-Run |
| `POST` | `/api/shutdown` | Gracefully stop runner/login browser, finalize `report.md`, terminate Uvicorn |

> **FastAPI OpenAPI docs:** Interactive schema is available locally at `http://127.0.0.1:8000/api/docs` while running (`redoc_url=None`).
> **Note on legacy doc:** Older [`api-reference.md`](api-reference.md) omits the `v0.102`/`v0.103` query params on `GET /api/rankings` and `autorun_run_id` behavior. Use the table above as canonical.

---

## 7. Key Configuration Constants (`app/config.py`)

| Constant | Default Value | Notes |
| :--- | :--- | :--- |
| `APP_VERSION` | `"0.103"` | Mirrored in `app/__init__.py` & UI header |
| `BIND_HOST` / `BIND_PORT` | `"127.0.0.1"` / `8000` | Loopback only |
| `ALLOWED_HOSTS` | `{"127.0.0.1:8000", "localhost:8000", "127.0.0.1", "localhost"}` | DNS rebinding protection |
| `ALLOWED_ORIGINS` | `{"http://127.0.0.1:8000", "http://localhost:8000"}` | CSRF origin check |
| `DEFAULT_ORIGIN` / `DEFAULT_CURRENCY` | `"PRG"` / `"CZK"` | UI defaults |
| `DEFAULT_VALUE_PER_HOUR_CZK` | `400.0` | Configurable `0`–`10000` |
| `FX_CACHE_TTL_HOURS` / `FX_HTTP_TIMEOUT_SECONDS` | `18` / `8.0` | Keyless CNB/ECB feeds |
| `MAX_DESTINATIONS` / `MAX_WINDOW_DAYS` / `MAX_PASSENGERS_TOTAL` | `3` / `62` / `9` | Search bounds |
| `MAX_IMPORT_BYTES` | `2 MiB` | Paste & file upload cap |
| `MAX_DIAGNOSTIC_EXCERPT_BYTES` | `64 KiB` | Per-batch diagnostic cap |
| `MAX_REPORT_FOLDER_BYTES` / `MAX_REPORTS_KEEP_COUNT` / `MAX_REPORTS_TOTAL_BYTES` | `25 MiB` / `30` / `500 MiB` | Retention pruning |
| `DEFAULT_BATCH_SIZE` | `5` | Deep-link batch sizing |
