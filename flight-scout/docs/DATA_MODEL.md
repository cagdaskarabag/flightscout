# Flight Scout — Data Model & SQLite Schema

> **Version covered:** `0.103`
> **Last verified:** `2026-12-27`
> **Source of truth:** `flight-scout/app/db.py`
> **Database file:** `~/.local/share/flight-scout/data/flight_scout.db` (`chmod 0o600`, SQLite WAL mode)

---

## 1. SQLite Runtime Settings

Every connection opened via `connect_db()` (`app/db.py:197-209`) applies:
- `PRAGMA journal_mode=WAL;`
- `PRAGMA foreign_keys=ON;`
- `PRAGMA busy_timeout=5000;`
- `isolation_level=None` (explicit transaction handling)
- File mode enforced to `0o600` whenever the DB file exists.

Numeric prices and FX rates are stored as **`TEXT`** strings (preserving exact `Decimal` precision without IEEE-754 floating-point drift).

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    SEARCHES ||--o{ DEEP_LINK_BATCHES : "contains (CASCADE)"
    DEEP_LINK_BATCHES ||--o{ DEEP_LINK_ITEMS : "groups (CASCADE)"
    SEARCHES ||--o{ DEEP_LINK_ITEMS : "scoped by search_id"
    SEARCHES ||--o{ IMPORT_BATCHES : "optional search_id"
    SEARCHES ||--o{ OFFERS : "optional search_id"
    IMPORT_BATCHES ||--o{ OFFERS : "owns (CASCADE)"
    OFFERS ||--o{ OFFER_MATCHES : "new_offer_id (CASCADE)"
    OFFERS ||--o{ OFFER_MATCHES : "previous_offer_id (soft ref)"

    SEARCHES {
        TEXT search_id PK
        TEXT origin
        TEXT destinations_json
        TEXT window_start
        TEXT window_end
        INTEGER target_stay_days
        INTEGER stay_tolerance_days
        TEXT passengers_json
        REAL value_per_hour_czk
        INTEGER theoretical_combinations
        INTEGER link_represented_combinations
        INTEGER manual_researched_combinations
        TEXT notes
        TEXT created_at
    }

    DEEP_LINK_BATCHES {
        TEXT batch_id PK
        TEXT search_id FK
        INTEGER batch_index
        TEXT priority_tier
        TEXT label
        TEXT description
        INTEGER covered_combinations
    }

    DEEP_LINK_ITEMS {
        TEXT link_id PK
        TEXT batch_id FK
        TEXT search_id
        TEXT source
        TEXT destination
        TEXT departure_date
        TEXT return_date
        INTEGER stay_days
        TEXT priority_tier
        TEXT url
        TEXT supported_params_json
        TEXT unsupported_params_json
        INTEGER covered_combinations
        INTEGER omitted_combinations
        TEXT caveat
        INTEGER opened_or_researched
    }

    FX_RATES {
        TEXT currency PK
        TEXT czk_per_unit
        TEXT source
        TEXT rate_date
        TEXT fetched_at
    }

    IMPORT_BATCHES {
        TEXT import_batch_id PK
        TEXT search_id
        TEXT autorun_run_id
        TEXT source_name
        TEXT capture_date
        TEXT input_format
        TEXT verification_status
        INTEGER candidate_blocks_detected
        INTEGER parsed_offers_count
        INTEGER needs_review_count
        TEXT unparseable_blocks_json
        TEXT warnings_json
        TEXT created_at
    }

    OFFERS {
        TEXT offer_id PK
        TEXT search_id
        TEXT import_batch_id FK
        TEXT autorun_run_id
        TEXT source_name
        TEXT capture_date
        TEXT input_format
        TEXT verification_status
        TEXT origin_requested
        TEXT destination_requested
        TEXT origin_actual
        TEXT destination_actual
        INTEGER airport_mismatch
        TEXT airport_mismatch_reason
        TEXT departure_date
        TEXT return_date
        TEXT price_original
        TEXT currency_original
        TEXT price_scope
        TEXT price_czk
        TEXT quality_level
        TEXT source_url_type
        INTEGER needs_review
        TEXT imported_at
    }

    OFFER_MATCHES {
        INTEGER id PK
        TEXT new_offer_id FK
        TEXT previous_offer_id
        TEXT match_type
        TEXT previous_price_czk
        TEXT new_price_czk
        TEXT price_delta_czk
        TEXT currency_original
        TEXT original_price_delta
        INTEGER fx_changed
        TEXT price_change_note
        INTEGER duration_delta_min
        TEXT reasons_json
        TEXT created_at
    }

    SOURCE_VERIFICATIONS {
        INTEGER verification_id PK
        TEXT source_name
        TEXT capture_date
        TEXT input_format
        INTEGER parsed_count
        TEXT unresolved_fields_json
        TEXT verification_status
        TEXT notes
        TEXT recorded_at
    }
```

*(Note: `OFFERS` diagram abbreviates non-key columns; exact full 47-column table definition is listed below.)*

---

## 3. Exact Table Definitions (8 Tables)

### 3.1 `searches` (14 columns)
| Column | Type | Constraints / Default | Notes |
| :--- | :--- | :--- | :--- |
| `search_id` | `TEXT` | `PRIMARY KEY` | Unique search ID |
| `origin` | `TEXT` | `NOT NULL` | Resolved IATA code |
| `destinations_json` | `TEXT` | `NOT NULL` | JSON array of 1–3 IATA codes |
| `window_start` | `TEXT` | `NOT NULL` | ISO date `YYYY-MM-DD` |
| `window_end` | `TEXT` | `NOT NULL` | ISO date `YYYY-MM-DD` |
| `target_stay_days` | `INTEGER` | `NOT NULL` | `1..60` |
| `stay_tolerance_days` | `INTEGER` | `NOT NULL` | `0..10` |
| `passengers_json` | `TEXT` | `NOT NULL` | Serialized `PassengerComposition` |
| `value_per_hour_czk` | `REAL` | `NOT NULL` | Default `400.0` |
| `theoretical_combinations` | `INTEGER` | `NOT NULL` | All possible date pairs |
| `link_represented_combinations` | `INTEGER` | `NOT NULL` | Sampled unique date pairs |
| `manual_researched_combinations` | `INTEGER` | `NOT NULL DEFAULT 0` | Count of researched pairs |
| `notes` | `TEXT` | `NOT NULL DEFAULT ''` | Optional user notes |
| `created_at` | `TEXT` | `NOT NULL` | UTC ISO timestamp |

### 3.2 `deep_link_batches` (7 columns)
- `batch_id TEXT PRIMARY KEY`
- `search_id TEXT NOT NULL` (`FK -> searches(search_id) ON DELETE CASCADE`)
- `batch_index INTEGER NOT NULL`
- `priority_tier TEXT NOT NULL` (`ANCHOR`, `SHOULDER`, `EXTENDED`)
- `label TEXT NOT NULL`
- `description TEXT NOT NULL`
- `covered_combinations INTEGER NOT NULL`

### 3.3 `deep_link_items` (16 columns)
- `link_id TEXT PRIMARY KEY`
- `batch_id TEXT NOT NULL` (`FK -> deep_link_batches(batch_id) ON DELETE CASCADE`)
- `search_id TEXT NOT NULL` (indexed by `idx_links_search`)
- `source TEXT NOT NULL`, `destination TEXT NOT NULL`
- `departure_date TEXT NOT NULL`, `return_date TEXT NOT NULL`, `stay_days INTEGER NOT NULL`
- `priority_tier TEXT NOT NULL`, `url TEXT NOT NULL`
- `supported_params_json TEXT NOT NULL`, `unsupported_params_json TEXT NOT NULL`
- `covered_combinations INTEGER NOT NULL`, `omitted_combinations INTEGER NOT NULL`
- `caveat TEXT NOT NULL`, `opened_or_researched INTEGER NOT NULL DEFAULT 0`

### 3.4 `fx_rates` (5 columns)
- `currency TEXT PRIMARY KEY` (3-letter ISO code, e.g., `EUR`, `USD`, `GBP`)
- `czk_per_unit TEXT NOT NULL` (`Decimal`, quantized to `0.000001`)
- `source TEXT NOT NULL` (`CNB`, `ECB`, or `MANUAL`)
- `rate_date TEXT NOT NULL`, `fetched_at TEXT NOT NULL`

### 3.5 `import_batches` (13 columns)
- `import_batch_id TEXT PRIMARY KEY`
- `search_id TEXT` (nullable for standalone manual imports)
- `autorun_run_id TEXT` *(added in `v0.103`; links all batches from one Auto-Run session)*
- `source_name TEXT NOT NULL`, `capture_date TEXT NOT NULL`, `input_format TEXT NOT NULL`
- `verification_status TEXT NOT NULL`
- `candidate_blocks_detected INTEGER NOT NULL`, `parsed_offers_count INTEGER NOT NULL`, `needs_review_count INTEGER NOT NULL`
- `unparseable_blocks_json TEXT NOT NULL`, `warnings_json TEXT NOT NULL`, `created_at TEXT NOT NULL`

### 3.6 `offers` (47 columns)
| Group | Columns |
| :--- | :--- |
| **Identity & Session** | `offer_id TEXT PRIMARY KEY`, `search_id TEXT`, `import_batch_id TEXT NOT NULL` (`FK CASCADE`), `autorun_run_id TEXT` *(v0.103)*, `source_name TEXT NOT NULL`, `capture_date TEXT NOT NULL`, `input_format TEXT NOT NULL`, `verification_status TEXT NOT NULL`, `imported_at TEXT NOT NULL` |
| **Route & Mismatch** | `origin_requested TEXT NOT NULL`, `destination_requested TEXT`, `origin_actual TEXT`, `destination_actual TEXT`, `airport_mismatch INTEGER NOT NULL DEFAULT 0`, `airport_mismatch_reason TEXT`, `departure_date TEXT`, `return_date TEXT` |
| **Flight Metadata** | `outbound_airline TEXT NOT NULL`, `return_airline TEXT NOT NULL`, `operating_airline TEXT NOT NULL`, `outbound_flight_numbers_json TEXT NOT NULL`, `return_flight_numbers_json TEXT NOT NULL`, `outbound_stops INTEGER`, `return_stops INTEGER`, `baggage_info TEXT NOT NULL`, `fare_conditions TEXT NOT NULL` |
| **Durations** | `outbound_duration_min INTEGER`, `return_duration_min INTEGER`, `layover_included TEXT NOT NULL`, `total_journey_duration_min INTEGER` |
| **Passengers & Pricing** | `passenger_signature TEXT NOT NULL`, `price_original TEXT`, `currency_original TEXT`, `price_scope TEXT NOT NULL`, `price_czk TEXT`, `fx_source TEXT`, `fx_rate_date TEXT`, `fx_rate_used TEXT`, `fx_fetched_at TEXT` |
| **Freshness & URL** | `freshness TEXT NOT NULL`, `source_url TEXT`, `source_url_type TEXT NOT NULL DEFAULT 'NONE'` *(v0.102)* |
| **Quality & Audit** | `uncertain_fields_json TEXT NOT NULL`, `needs_review INTEGER NOT NULL DEFAULT 0`, `quality_level TEXT NOT NULL DEFAULT 'UNVERIFIED'` *(v0.102)*, `quality_reasons_json TEXT NOT NULL DEFAULT '[]'` *(v0.102)*, `raw_excerpt TEXT NOT NULL` |

### 3.7 `offer_matches` (21 columns)
- `id INTEGER PRIMARY KEY AUTOINCREMENT`
- `new_offer_id TEXT NOT NULL` (`FK -> offers(offer_id) ON DELETE CASCADE`)
- `previous_offer_id TEXT`, `match_type TEXT NOT NULL` (`EXACT`, `APPROXIMATE`, `NON_COMPARABLE`)
- CZK comparison: `previous_price_czk TEXT`, `new_price_czk TEXT`, `price_delta_czk TEXT`
- Native currency & FX split *(added via `OFFER_MATCHES_MIGRATIONS`)*: `currency_original TEXT`, `previous_price_original TEXT`, `new_price_original TEXT`, `original_price_delta TEXT`, `previous_fx_rate TEXT`, `new_fx_rate TEXT`, `fx_changed INTEGER`, `price_change_note TEXT`
- Duration & audit: `previous_duration_min INTEGER`, `new_duration_min INTEGER`, `duration_delta_min INTEGER`, `previous_captured_at TEXT`, `reasons_json TEXT NOT NULL`, `created_at TEXT NOT NULL`

### 3.8 `source_verifications` (9 columns)
- `verification_id INTEGER PRIMARY KEY AUTOINCREMENT`
- `source_name TEXT NOT NULL`, `capture_date TEXT NOT NULL`, `input_format TEXT NOT NULL`
- `parsed_count INTEGER NOT NULL`, `unresolved_fields_json TEXT NOT NULL`
- `verification_status TEXT NOT NULL`, `notes TEXT NOT NULL DEFAULT ''`, `recorded_at TEXT NOT NULL`

---

## 4. Indexes (4 Indexes)

| Index | Table | Columns | Purpose |
| :--- | :--- | :--- | :--- |
| `idx_offers_route_dates` | `offers` | `(origin_actual, destination_actual, departure_date, return_date)` | Route/date lookups & history matching |
| `idx_offers_search` | `offers` | `(search_id)` | Search-scoped isolation queries |
| `idx_links_search` | `deep_link_items` | `(search_id)` | Fast batch/link retrieval per search |
| `idx_offers_autorun` | `offers` | `(autorun_run_id)` *(v0.103)* | Fast same-session exclusion checks |

---

## 5. Backward-Compatible Migrations (`init_db()` in `app/db.py:237-278`)

All migrations are **additive and idempotent** using `PRAGMA table_info(...)` before issuing `ALTER TABLE ... ADD COLUMN`. Existing rows are never dropped or truncated.

| Migration Tuple | Target Table | Columns Added | Backfill Behavior |
| :--- | :--- | :--- | :--- |
| `OFFER_MATCHES_MIGRATIONS` | `offer_matches` | `currency_original`, `previous_price_original`, `new_price_original`, `original_price_delta`, `previous_fx_rate`, `new_fx_rate`, `fx_changed`, `price_change_note` | Left `NULL` for historical rows |
| `OFFERS_MIGRATIONS` *(v0.102)* | `offers` | `source_url_type`, `quality_level`, `quality_reasons_json` | `source_url_type='SEARCH_URL'` if `source_url` non-empty; `quality_level='VERIFIED'` if `needs_review=0` else `'UNVERIFIED'` |
| `IMPORT_BATCHES_MIGRATIONS` *(v0.103)* | `import_batches` | `autorun_run_id` | Left `NULL` for legacy rows (triggers conservative 6h/same-UTC-date guard) |
| `OFFERS_MIGRATIONS` *(v0.103)* | `offers` | `autorun_run_id` + `idx_offers_autorun` | Left `NULL` for legacy rows |

---

## 6. Key Isolation & Lifecycle Semantics

- **Passenger Signature (`passenger_signature`):** Canonical string encoding adults, child ages, lap infants, and seat infants (e.g., `A2|C1[6]|IL1|IS1` or `A3|C0[none]|IL0|IS0`). Prevents mixing family fares with solo or 2-adult fares.
- **Import Batch vs. Auto-Run Session:**
  - `import_batch_id` identifies **one provider link capture** or **one manual paste/upload**.
  - `autorun_run_id` (`v0.103`) groups **all import batches produced during one Auto-Run execution**, even if the run spans midnight UTC.
- **Raw History Preservation:** Ranking deduplication collapses duplicate captures only in the returned ranking payload; **raw rows in `offers`, `import_batches`, and `offer_matches` are never deleted**.
- **Snapshot-Based Verification (Live DB Audit, `2026-12-27`):** `offers=2306`, `searches=14`, `fx_rates=31`, `import_batches=282`, `offer_matches=2306`, `quick_check=ok`, `wal=wal`, `perms=0o600`.
