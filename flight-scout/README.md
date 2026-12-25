# Flight Scout — Option A (Max Automation, Min Manual Work)

Local-only flight decision-support web app built for a non-technical family member on Linux Mint 22.3 (`http://127.0.0.1:8000`).

**Zero API keys · Zero Playwright/Chromium scraping · Zero external AI · Zero Docker/Node/React inside Flight Scout**

## What Flight Scout Option A Does
1. **Prioritized Deep-Link Groups:** Computes theoretical round-trip combinations from origin (default `PRG`), 1–3 destinations, departure window (up to 62 days), stay + tolerance, and passenger composition (adults, children with ages, lap/seat infants). Groups links into `ANCHOR`, `SHOULDER`, and `EXTENDED` batches with **Copy Next Batch / Open Next** controls. Explicitly separates theoretical vs. link-represented vs. manually researched coverage and lists unsupported parameters per source.
2. **Smart Import with Reconciliation:** Paste raw text, upload/paste HTML snippets, CSV, or JSON (plus structured fallback). Parses multiple offers per import and reports exact reconciliation (`candidate blocks detected`, `parsed`, `needs review`). Never silently drops unparseable blocks.
3. **Keyless FX & Scope-Safe Ranking:** Uses CNB `daily.txt` (primary) and ECB `eurofxref-daily.xml` (fallback), cached in SQLite with rate date and manual override. Preserves `price_scope` (`TOTAL_ITINERARY`, `PER_PASSENGER`, `UNKNOWN`). Excludes `UNKNOWN` from Cheapest and Best Balance, keeps `PER_PASSENGER` separate (never invents family totals), and computes Best Balance = `price_czk + (duration_hours * value_per_hour)` only when both are verified.
4. **Comparable Price History:** Stores import-driven snapshots in SQLite (WAL) and compares against prior records as `EXACT`, `APPROXIMATE`, or `NON_COMPARABLE` with explicit reasons and deltas.
5. **Security & Atomic Reporting:** Binds strictly to `127.0.0.1:8000`; enforces `Host`/`Origin` and CSRF checks on mutations; escapes rendered data using `createElement` + `textContent`; allows only `https://` links; writes atomic `report.md` and redacted logs inside `reports/YYYY-MM-DD_HHMMSS/`.

## Install & Run (Linux Mint 22.3)

```bash
cd flight-scout
chmod +x kurulum.sh start.sh
./kurulum.sh
./start.sh
```

Then open `http://127.0.0.1:8000` in your browser. Press `Ctrl+C` in the terminal to stop cleanly.

## Smart Import Formats & Real-World Verification
- Supported inputs: plain text (Google Flights / Skyscanner / generic), HTML snippets (scripts/styles stripped safely), CSV, JSON, and manual structured fallback.
- **Important honesty note:** Offline fixtures under `tests/fixtures/` validate parser behavior only. Real-world source verification requires manually capturing genuine user-visible results from at least **two distinct sources** (e.g., Google Flights and Skyscanner) in the UI and checking "Record real-world source verification" on import.

## Offline Verification Commands

```bash
bash -n kurulum.sh && bash -n start.sh
python3 -m compileall -q app tests
.venv/bin/python -m pytest -q tests
# Or without pytest:
python3 -m unittest discover -s tests -t . -v
```

## Security & Operational Notes
- Never run `start.sh` as `root`.
- `kurulum.sh` prefers non-root execution and drops privileges to `SUDO_USER` if accidentally invoked via `sudo`.
- Local SQLite database lives at `data/flight_scout.db` (`chmod 600`), run reports live under `reports/` (capped at 25 MiB per folder, retaining last 30 runs / 500 MiB).
- Missing data is always kept as `Unknown` / `Unavailable` — never guessed or fabricated.

## Known Limitations
- Deep links cannot guarantee support for every parameter (for example, child ages, lap/seat infants, exact bag tiers, or fare conditions) across every flight site; unsupported parameters are listed explicitly in the UI.
- Third-party sites may change copy/paste or HTML layouts at any time; review unparsed blocks inline before confirming.
- Without live internet access, FX conversion falls back to cached SQLite rates or manual override.
