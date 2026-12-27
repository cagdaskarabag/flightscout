# Flight Scout — Developer & AI Session Handover

> **Last verified:** `2026-12-27`
> **Current version:** `0.103`
> **Application root:** `flight-scout/` (**NOT** the wrapper root `/`)

---

## 1. Recommended Reading Order (New Session Onboarding)

Read these documents **in order** before making any code or architecture change:

1. **[`PROJECT_STATUS.md`](PROJECT_STATUS.md)** — Current verified state, evidence summary, non-negotiable rules.
2. **[`ARCHITECTURE.md`](ARCHITECTURE.md)** — Module map, runtime paths, Auto-Run state machine, exact 25 REST endpoints.
3. **[`DATA_MODEL.md`](DATA_MODEL.md)** — Exact 8-table SQLite schema, 4 indexes, additive migration pattern.
4. **[`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md)** — Parsing rules, FX feeds, strict `Fastest` gate, 9-rule history guards, known heuristics.
5. **[`KNOWN_ISSUES.md`](KNOWN_ISSUES.md)** — Active defects (`KI-001`–`KI-011`) and discrepancies NOT yet fixed.
6. **[`DECISIONS.md`](DECISIONS.md)** — ADRs explaining *why* constraints exist (do not accidentally undo them).
7. **[`TESTING_AND_VALIDATION.md`](TESTING_AND_VALIDATION.md)** — What is proven offline vs Linux Mint vs real browser vs live providers.
8. **[`ROADMAP.md`](ROADMAP.md)** — Next milestone candidates (`v0.104`) and deferred features.

---

## 2. Critical Facts Every Developer / AI Must Remember

1. **Application Root:** Work strictly inside `flight-scout/`. The parent repository root hosts a separate React/Vite download wrapper and archive packaging.
2. **User Data Lives Outside Code:** Runtime state is in `~/.local/share/flight-scout/` (`data/flight_scout.db` WAL `0o600`, `browser_profile/` `0o700`, `reports/` `0o700`). Never reset, truncate, or delete this database.
3. **Hard Ethical & Security Boundaries:**
   - Loopback only (`127.0.0.1:8000`), Host/Origin + CSRF token + strict CSP (`style-src 'self'`, zero inline styles/scripts).
   - Hardcoded `headless=False`. Zero stealth plugins, zero webdriver spoofing, zero proxy rotation, zero CAPTCHA bypass, zero hidden XHR sniffing.
   - Zero paid APIs or API keys.
   - Do NOT auto-commit or push to GitHub.
4. **Honesty Rules:**
   - Never fabricate family totals from `PER_PASSENGER` fares.
   - Never fabricate missing leg durations (`Fastest Eligible = 0` is a correct honest result).
   - Never compare offers from the same `autorun_run_id` session (or same-`search_id` within 6h / same UTC date for legacy rows).
5. **Known Discrepancies Already Discovered (Do Not Miss):**
   - `KI-001`: Kiwi live `PRG → IST` returned `0` offers on `5/5` links.
   - `KI-002`: `app/services/parsers.py:286` treats `"round trip"` / `"roundtrip"` / `"zpáteční"` as `TOTAL_ITINERARY`.
   - `KI-003`: `app/services/parsers.py:163-165` infers bare `$` as `USD` specifically on Expedia.
   - `KI-004`: `app/services/ranking.py:661-665, 699-700` omits `has_valid_currency` and `quality_level != "UNVERIFIED"` on `cheapest_eligible`.
   - `KI-005`: `run_prg_ist_test_search.py:185-205` omits leg times/stops/durations/flight numbers from CLI `Top Cheapest`.
   - `KI-006`: Narrow `Default Depart / Return` date inputs in Smart Import CSS.

---

## 3. Safe Change & Validation Loop

1. **Confirm scope & constraints** — Check whether the user requested code edits or docs/analysis only.
2. **Keep migrations additive** — In `app/db.py`, always check `PRAGMA table_info(...)` before `ALTER TABLE ... ADD COLUMN`; test migration on a temporary legacy DB copy.
3. **Preserve strict CSP** — Never add inline `style=` or `<script>` blocks to `static/index.html` or `static/js/app.js`; use CSS classes and `createElement` / `textContent`.
4. **Run targeted + full tests:**
   - Inside Linux Mint `.venv`: `.venv/bin/pytest -q` (expect `73+` passed).
   - In stdlib-only containers: `python3 -m unittest discover -s tests -t .`.
5. **Run autonomous diagnostics on target machine:** `./run_full_diagnostics.sh` (verifies read-only real DB untouched, temp migration, live `403`s, Check J CSP/screenshots).
6. **Update canonical docs** — Update `CHANGELOG.md`, `FEATURE_STATUS.md`, `KNOWN_ISSUES.md`, `PROJECT_STATUS.md`, and `DOCUMENTATION_STATUS.md` whenever behavior changes.

---

## 4. What Is Currently Pending From the User / Live Testing

- **Active 100-link `PRG → LAS, SIN` run** (`2 adults, child age 6, 1 lap infant, 1 seat infant, 1000 CZK/h`) started on `v0.103` ([`images/05-autorun-loading-v0103.png`](images/05-autorun-loading-v0103.png)) — awaiting final summary & exported PDFs to plan `v0.104`.
- **Sanitized live HTML/text excerpts** for Kiwi (`0` offers), Expedia (`needs_review`), and KAYAK (`needs_review`) to build real DOM regression tests.
- **Missing real screenshots** listed in [`images/README.md`](images/README.md) (CAPTCHA pause, populated FX/history, Reconciliation review, populated Exclusions).
