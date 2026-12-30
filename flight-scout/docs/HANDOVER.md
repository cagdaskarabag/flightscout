# Flight Scout — Developer & AI Session Handover

> **Last verified:** `2026-12-29`
> **Current version:** `0.110`
> **Application root:** `flight-scout/` (**NOT** the wrapper root `/`)

---

## 1. Recommended Reading Order (New Session Onboarding)

Read these documents **in order** before making any code or architecture change:

1. **[`PROJECT_STATUS.md`](PROJECT_STATUS.md)** — Current verified state, evidence summary, non-negotiable rules.
2. **[`ARCHITECTURE.md`](ARCHITECTURE.md)** — Module map, runtime paths, Auto-Run state machine, exact REST endpoints.
3. **[`DATA_MODEL.md`](DATA_MODEL.md)** — Exact 8-table SQLite schema, 4 indexes, additive migration pattern.
4. **[`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md)** — Parsing rules, FX feeds, strict `Fastest` gate, 9-rule history guards, known heuristics.
5. **[`KNOWN_ISSUES.md`](KNOWN_ISSUES.md)** — Active defects (`KI-001`–`KI-015`) and discrepancies.
6. **[`DECISIONS.md`](DECISIONS.md)** — ADRs explaining *why* constraints exist (do not accidentally undo them).
7. **[`TESTING_AND_VALIDATION.md`](TESTING_AND_VALIDATION.md)** — What is proven offline vs Linux Mint vs real browser vs live providers.
8. **[`ROADMAP.md`](ROADMAP.md)** — Next verification steps and deferred features.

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
5. **Known Discrepancies & `v0.105` Status:**
   - `KI-001`: Kiwi live `PRG → IST` returned `0` offers on `5/5` links — unchecked by default since `v0.104` (code retained); `v0.105` filters guarantee/self-transfer noise.
   - `KI-002`: **Fixed & live-verified (`v0.104`)**; `v0.105` adds singular GF `"1 adult"` header (matching `passenger_signature` required).
   - `KI-003`: **Fixed & live-verified (`v0.104`)** — bare `$` is never guessed as `USD`.
   - `KI-004`: **Fixed & live-verified (`v0.104`)** — `cheapest_eligible` enforces valid currency & `quality_level != "UNVERIFIED"` (durations optional).
   - `KI-005`: `run_prg_ist_test_search.py` omits leg times/stops/durations/flight numbers from CLI `Top Cheapest` (open).
   - `KI-006`: **Fixed in `v0.105` (offline CSS verified)** via `.date-pair-field` (`style-src 'self'`); live Check J screenshot pending.
   - `KI-008`: **Improved in `v0.105` (offline-tested `86/86`)** — KAYAK loading/header/paid-placement filter + readiness wait, Expedia sidebar/count filter, Skyscanner CZ `"Celková cena"`.

---

## 3. Safe Change & Validation Loop

1. **Confirm scope & constraints** — Check whether the user requested code edits or docs/analysis only.
2. **Keep migrations additive** — In `app/db.py`, always check `PRAGMA table_info(...)` before `ALTER TABLE ... ADD COLUMN`; test migration on a temporary legacy DB copy.
3. **Preserve strict CSP** — Never add inline `style=` or `<script>` blocks to `static/index.html` or `static/js/app.js`; use CSS classes and `createElement` / `textContent`.
4. **Run targeted + full tests:**
   - Inside Linux Mint `.venv`: `.venv/bin/pytest -q` (expect `110+` passed).
   - In stdlib-only containers: `python3 -m unittest discover -s flight-scout/tests -t flight-scout`.
5. **Run autonomous diagnostics on target machine:** `./run_full_diagnostics.sh` (verifies read-only real DB untouched, temp migration, live `403`s, Check J CSP/screenshots) and `.venv/bin/python spot_check.py --cheapest-eligible --total 10`.
6. **Mandatory `vXXX` Documentation Update (BEFORE cutting any ZIP):** Every new version `vXXX` **must** update `docs/CHANGELOG.md`, `docs/PROJECT_STATUS.md`, `docs/TESTING_AND_VALIDATION.md`, `docs/DOCUMENTATION_STATUS.md`, `docs/HANDOVER.md`, and `README.md` (plus `DATA_QUALITY_AND_RANKING.md`, `FEATURE_STATUS.md`, `KNOWN_ISSUES.md`, `ROADMAP.md`, `USER_GUIDE.md`, `ARCHITECTURE.md`, or `DATA_MODEL.md` whenever touched).

---

## 4. What Is Currently Pending From Live Testing (`v0.110`)

- **Linux Mint `v0.110` verification:** Install `flight-scout-v0.110.zip`, run `.venv/bin/pytest -q` (expect `110` passed) and `./run_full_diagnostics.sh`.
- **Fresh `JFK → LAS` verification:** Confirm zero new bogus `10 CZK` rows (share 1 raw Tab 5 excerpt if any still appear), US carriers identified cleanly (no `Unknown` / `United States` false matches), AI Prompt & Shareable HTML showing real durations + `Out`/`Ret` clock times, and compact PDF printing.
- **Wave 2 (`F-05` UX simplification + `F-04` tooltips):** Planned after `v0.110` stabilization is verified live.
