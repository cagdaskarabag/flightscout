# Architecture & Data Model

Flight Scout Option A+ is structured as a single-host Python 3.12 application running exclusively on `127.0.0.1:8000` with a vanilla HTML/CSS/JS frontend and SQLite (WAL mode) persistence.

---

## 1. Module Responsibilities

| Layer | Module | Responsibility |
| :--- | :--- | :--- |
| **Entry & API** | `app/main.py` | FastAPI app lifecycle, localhost Host/Origin + CSRF middleware, static asset serving, REST endpoints, `_run_import_pipeline`. |
| **Config** | `app/config.py` | Persistent state path resolution (`~/.local/share/flight-scout/` via `resolve_state_dir`), legacy state migration (`migrate_legacy_state`), `DATA_DIR`, `DB_PATH`, `REPORTS_DIR`, bind rules, CNB/ECB URLs, byte/retention limits. |
| **Domain Models** | `app/models.py` | Dataclasses and enums (`PriceScope`, `FreshnessStatus`, `VerificationStatus`, `BaggageStatus`, `MatchType`, `RunStatus`). |
| **Persistence** | `app/db.py` | `FlightScoutRepository` managing SQLite WAL connections (`0o600`), transactional batch saves, FX cache, offers, and matches. |
| **Airports** | `app/services/airports.py` | Multilingual city/airport search and IATA resolution with primary-airport ordering. |
| **Deep Links** | `app/services/deeplinks.py` | `ANCHOR` / `SHOULDER` / `EXTENDED` date-pair selection, HTTPS URL builders for 5 providers, parameter disclosure. |
| **Browser Runner** | `app/services/auto_runner.py` | System browser detection, non-automated Login Assistant launcher, visible 1-window × ≤3-tab async Playwright pool, pause/skip gates. |
| **Parsers** | `app/services/parsers.py` | Multi-format extraction (`text`, `html`, `csv`, `json`, `manual`), source detection, reconciliation, airport mismatch checks. |
| **FX Conversion** | `app/services/fx.py` | Keyless CNB daily.txt primary + ECB XML fallback parsers, 18h cache TTL, `Decimal` conversion, manual rate override. |
| **Ranking** | `app/services/ranking.py` | Scope-isolated `Cheapest`, `Fastest`, `Best Balance`, separate `per_passenger_separate`, and explicit exclusion reasons. |
| **History Matcher** | `app/services/matching.py` | Classifies incoming offers against historical rows as `EXACT`, `APPROXIMATE`, or `NON_COMPARABLE`. |
| **Reporting** | `app/reporting/reporter.py` | Atomic `report.md` writer (`temp -> fsync -> os.replace -> dir fsync`), allowlisted `environment.txt`, redacting logger, 30-run / 500 MiB pruning. |
| **Security Utils** | `app/utils/security.py` | IATA/date/HTTPS validators, conservative `parse_decimal_safe`, HTML stripper, token/cookie/email log redactor. |

---

## 2. End-to-End Request & Data Flow

```text
  [1. Search & Batches]
    POST /api/searches
      -> airports.resolve_airport_input()
      -> deeplinks.generate_prioritized_batches()
      -> db.save_search_with_batches()   (searches, deep_link_batches, deep_link_items)

  [2. Visible Browser Auto-Run  OR  Manual Smart Import]
    POST /api/auto/start                POST /api/imports  (/upload)
      -> AutoRunner 1-window ≤3-tab pool   |
      -> waits for card readiness / human  |
      -> reads document.body.innerText     |
      +-------------------+----------------+
                          v
                _run_import_pipeline()
                  -> parsers.parse_smart_import()
                  -> fx.convert_to_czk(allow_network=False)
                  -> matching.match_offer_against_history()
                  -> db.save_import_batch()
                  -> reporter.write_diagnostic() (if unparseable/review/0 offers)

  [3. Compare & History]
    GET /api/rankings -> ranking.rank_offers(value_per_hour_czk)
    GET /api/history  -> import_batches + offer_matches + source_verifications
```

---

## 3. SQLite WAL Schema (`~/.local/share/flight-scout/data/flight_scout.db`)

Database connections enable `PRAGMA journal_mode=WAL;`, `PRAGMA foreign_keys=ON;`, `PRAGMA busy_timeout=5000;`, and enforce `0o600` file permissions.

| Table | Purpose | Key Columns / Indexes |
| :--- | :--- | :--- |
| `searches` | Saved round-trip search parameters & coverage counters | `search_id` (PK), `origin`, `destinations_json`, `theoretical_combinations`, `link_represented_combinations`, `manual_researched_combinations` |
| `deep_link_batches` | Prioritized groups (`ANCHOR`, `SHOULDER`, `EXTENDED`) | `batch_id` (PK), `search_id` (FK CASCADE), `batch_index`, `priority_tier` |
| `deep_link_items` | Individual single-date-pair provider URLs | `link_id` (PK), `batch_id` (FK), `search_id` (FK, `idx_links_search`), `source`, `url`, `opened_or_researched` |
| `fx_rates` | Cached CNB / ECB / Manual CZK exchange rates | `currency` (PK), `czk_per_unit`, `source`, `rate_date`, `fetched_at` |
| `import_batches` | Import reconciliation metadata & unparseable excerpts | `import_batch_id` (PK), `source_name`, `candidate_blocks_detected`, `parsed_offers_count`, `unparseable_blocks_json`, `warnings_json` |
| `offers` | Normalized flight offers & FX snapshot metadata | `offer_id` (PK), `import_batch_id` (FK), `idx_offers_route_dates`, `idx_offers_search`, `price_scope`, `price_czk`, `uncertain_fields_json` |
| `offer_matches` | Historical comparison records per imported offer | `id` (PK), `new_offer_id` (FK CASCADE), `previous_offer_id`, `match_type`, `price_delta_czk`, `original_price_delta`, `fx_changed`, `price_change_note`, `duration_delta_min`, `reasons_json` |
| `source_verifications` | Audit log of real-world source captures | `verification_id` (PK), `source_name`, `capture_date`, `input_format`, `parsed_count`, `unresolved_fields_json` |

---

## 4. Persistent Runtime Directories (Stored Outside Code Folder by Default)

By default, runtime data lives under `$XDG_DATA_HOME/flight-scout/` (usually `~/.local/share/flight-scout/`) so deleting and replacing `flight-scout/` on updates preserves all user data. Override with `FLIGHT_SCOUT_HOME=/custom/path` or set `FLIGHT_SCOUT_PORTABLE=1` to use the code directory.

- **`~/.local/share/flight-scout/data/flight_scout.db` (`0o600`):** Local SQLite database + `-wal` / `-shm` sidecar files.
- **`~/.local/share/flight-scout/data/flight_scout.pid` (`0o600`):** PID file created by `start.sh` and cleaned up on clean shutdown.
- **`~/.local/share/flight-scout/data/browser_profile/` (`0o700`):** Shared Chrome/Chromium persistent user data directory preserving cookie consents and provider logins across Login Assistant and Auto-Run sessions.
- **`~/.local/share/flight-scout/reports/YYYY-MM-DD_HHMMSS/` (`0o700`):** Per-run folder created on startup containing `report.md`, `environment.txt`, `application.log`, `errors.log`, `startup.log`, `server.log`, `test-results.txt`, and `diagnostics/`.
