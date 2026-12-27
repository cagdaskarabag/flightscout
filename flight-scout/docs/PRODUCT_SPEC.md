# Flight Scout — Product Specification

> **Version covered:** `0.103`
> **Last verified:** `2026-12-27`
> **Related docs:** [`PROJECT_STATUS.md`](PROJECT_STATUS.md) · [`ARCHITECTURE.md`](ARCHITECTURE.md) · [`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md) · [`ROADMAP.md`](ROADMAP.md)

---

## 1. Product Vision & Purpose

**Flight Scout** is a private, local-only family flight decision-support tool. It exists to eliminate error-prone spreadsheet work when comparing round-trip flights across multiple travel sites, dates, destinations, currencies, and family passenger mixes—without paying for commercial flight APIs or violating website anti-bot controls.

Its core promise is **radical honesty**: every displayed number must come from an observed browser capture or explicit user input, every uncertainty must be surfaced, and incomparable offers must never be silently blended together.

---

## 2. Target User & Operating Context

- **Primary User:** Individual traveler or family organizer running Flight Scout on a personal Linux desktop (reference environment: **Linux Mint 22.3**, Python `3.12.3`, system **Google Chrome**).
- **Primary Trip Type:** Round-trip itineraries departing from a home airport (default `PRG` Prague) to 1–3 destination airports/cities across a flexible departure window with stay-length tolerance.
- **Currency Context:** Base comparison currency is **CZK** (Czech koruna), while retaining original currency and price verbatim.
- **Technical Skill Required (End User):** None for normal browser UI operation; basic terminal usage only for initial setup (`./kurulum.sh`) and launching (`./start.sh`).

---

## 3. Core User Journeys

1. **Plan a Family Search (Tab 1):** Enter origin, 1–3 destinations, departure window, target stay ± tolerance, exact passengers (adults, child ages 2–17, lap infants, seat infants), `CZK/hour` time value, and providers. Generate prioritized single-date-pair link batches (`ANCHOR`, `SHOULDER`, `EXTENDED`) with honest coverage metrics.
2. **Sign In & Accept Cookies Once (Tab 1 — Login Assistant):** Open a normal, non-automated Chrome window using the persistent profile to accept cookie walls or sign into accounts (e.g., Google), then close it before running Auto-Run.
3. **Collect Offers (Tab 1 Auto-Run OR Tab 2 Smart Import):**
   - *Assisted Auto-Run:* Run pending links in 1 visible Chrome window (≤3 tabs, max 1 tab per provider, default `90–180s` pacing). If a cookie banner or CAPTCHA appears, pause for human action or skip the link/provider cleanly.
   - *Smart Import:* Paste raw text/HTML or upload `.txt`, `.html`, `.csv`, `.json` (≤ `2 MiB`) and review flagged fields in **Import Reconciliation**.
4. **Refresh Exchange Rates (Tab 4):** Click **Refresh CNB/ECB Rates** (or enter a manual override) so foreign-currency offers convert accurately into CZK using cached `Decimal` rates.
5. **Compare & Decide (Tab 3):** View scope-isolated rankings (**Cheapest**, **Fastest**, **Best Balance**), separate **Per-Passenger Offers**, grouped **Exclusions Explained**, and strict historical price deltas (or `No comparable price history`). Print/save to PDF cleanly from the browser if needed.
6. **Review History & Audit Quality (Tab 4):** Inspect cached FX rates, comparable itinerary matches (`EXACT` / `APPROXIMATE`), and opted-in real-world source verification logs.
7. **Safely Shut Down:** Click **Terminate Flight Scout** → **Yes, Terminate** to close any browser runner cleanly, remove the PID file, and finalize `report.md`.

---

## 4. Functional Requirements (FR)

| ID | Requirement | Current Implementation Status |
| :--- | :--- | :--- |
| **FR-01** | Resolve multilingual city/airport inputs to IATA codes with primary-airport ordering and closed-airport warnings (e.g., `COV` vs `ADA`). | Implemented (`app/services/airports.py`) |
| **FR-02** | Cap searches safely (`MAX_DESTINATIONS=3`, `MAX_WINDOW_DAYS=62`, `MAX_PASSENGERS_TOTAL=9`) and disclose theoretical vs sampled vs researched counts. | Implemented (`app/config.py`, `app/services/deeplinks.py`) |
| **FR-03** | Build HTTPS-only deep links for 5 providers (**Google Flights**, **Skyscanner**, **KAYAK**, **Kiwi**, **Expedia**), each encoding 1 exact date pair with explicit supported/unsupported parameter disclosures. | Implemented (`app/services/deeplinks.py`) |
| **FR-04** | Provide a non-automated Login Assistant browser launcher sharing the persistent user profile. | Implemented (`app/services/auto_runner.py`) |
| **FR-05** | Automate multi-link capture **only** in a visible browser (`headless=False`) with per-provider pacing, cookie/CAPTCHA pause, skip link, skip provider, and stop controls. | Implemented (`app/services/auto_runner.py`) |
| **FR-06** | Parse multi-offer `text`, `html`, `csv`, and `json` imports up to `2 MiB`, strip scripts/tags safely, never drop unparseable blocks, and save redacted reconciliation diagnostics. | Implemented (`app/services/parsers.py`, `app/reporting/reporter.py`) |
| **FR-07** | Convert currencies using keyless CNB primary / ECB fallback feeds cached in SQLite (`18h` TTL) plus manual override; never perform network calls during import parsing. | Implemented (`app/services/fx.py`) |
| **FR-08** | Isolate rankings by search and passenger composition by default; allow explicit `All Saved Searches` view with destination/route/source/pax filters. | Implemented (`app/services/ranking.py`, `app/main.py`) |
| **FR-09** | Enforce quality & scope gates on **Fastest** and **Best Balance**; surface `PER_PASSENGER` separately without fabricating family totals; explain all exclusions. | Implemented (`app/services/ranking.py`) |
| **FR-10** | Compare historical prices strictly across separate Auto-Run sessions (`autorun_run_id`) and compatible flight metadata; show `No comparable price history` when uncertain. | Implemented in `v0.103` (`app/services/ranking.py`, `app/db.py`) |
| **FR-11** | Persist all runtime data outside the code folder (`~/.local/share/flight-scout/`) with backward-compatible SQLite migrations. | Implemented (`app/config.py`, `app/db.py`) |
| **FR-12** | Provide autonomous QA/diagnostics script generating JSON, HTML, PDF, and isolated Playwright UI screenshots without mutating the real database. | Implemented (`app/diagnostics.py`, `run_full_diagnostics.sh`) |

---

## 5. Non-Functional Requirements (NFR)

- **Cost Policy:** Zero paid APIs, zero subscriptions, zero API keys, zero external backend servers.
- **Privacy & Local-Only Security:** Loopback bind `127.0.0.1:8000` only; Host/Origin validation; per-process CSRF token; strict CSP without `unsafe-inline`; `0o600` DB & logs; `0o700` browser profile & reports; automatic log/diagnostic redaction.
- **Data Safety & Durability:** SQLite WAL mode, `PRAGMA foreign_keys=ON`, `busy_timeout=5000`, atomic file writes (`temp -> flush -> fsync -> chmod -> os.replace -> dir fsync`), non-destructive additive migrations only.
- **Ethical Automation:** Hardcoded `headless=False`, zero stealth plugins, zero webdriver spoofing, zero proxy rotation, zero CAPTCHA bypass, zero private XHR sniffing.
- **Resource Safety:** Inspect `/proc/meminfo` (`220 MiB`/tab, `1200 MiB` OS headroom) and CPU count before sizing the tab pool (max 3 tabs, 1 per provider).
- **Retention & Disk Bounds:** `MAX_IMPORT_BYTES=2 MiB`, `MAX_DIAGNOSTIC_EXCERPT_BYTES=64 KiB`, `MAX_REPORT_FOLDER_BYTES=25 MiB`, `MAX_REPORTS_KEEP_COUNT=30`, `MAX_REPORTS_TOTAL_BYTES=500 MiB`.

---

## 6. In-Scope vs. Out-of-Scope / Deferred

### In Scope (`v0.103`)
- Local round-trip search planning, prioritized sampling, visible assisted browsing, manual Smart Import, CNB/ECB FX caching, CZK rankings, strict historical comparison, autonomous diagnostics.

### Explicitly Out of Scope (Architectural Boundaries)
- Multi-user accounts, cloud hosting, remote access, or mobile apps.
- Automatic ticket booking or checkout automation.
- Background scraping, headless crawling, proxy rotation, or CAPTCHA solving services.
- Exhaustive brute-force scanning of all date combinations.
- Paid airline/GDS APIs (Amadeus, Duffel, Kiwi Tequila API keys, etc.).

### Deferred Product Features (Per `v0.103` Scope Rules)
- Dedicated **History / Data Explorer** tab with advanced search/sort/charts.
- **AI Decision Assistant** (explicitly excluded from current scope).
- **UI Language Selection** (e.g., EN/TR/CS switcher; UI currently English with multilingual parser support).
- **Contextual Tooltips / Guided Glossary** across technical controls.

---

## 7. Acceptance Criteria Summary (`v0.103`)

1. Every Auto-Run session assigns a unique `autorun_run_id` attached to its `import_batches` and `offers` rows.
2. Same-session offers never produce inline historical price deltas; legacy rows without `autorun_run_id` enforce a conservative same-`search_id` 6-hour / same-UTC-date guard.
3. **Fastest** requires `TOTAL_ITINERARY`, valid currency, verified `price_czk`, `quality_level != "UNVERIFIED"`, both outbound & return durations (`> 0`), total journey duration (`> 0`), layovers included (`!= "NO"`), and no airport mismatch. Returning `0` eligible rows is the expected honest outcome when only `PER_PASSENGER` or incomplete offers exist.
4. Single-leg durations render explicitly as `<dur> (Outbound only)` or `<dur> (Return only)` without fabricating the missing leg or attributing ambiguous times to the wrong leg.
5. `COV` (Çukurova International Airport) is primary for Adana/Mersin queries, and closed `ADA` carries an explicit warning.
6. All 73 automated tests and all 15 autonomous diagnostics checks pass with zero modifications to existing user database records.
