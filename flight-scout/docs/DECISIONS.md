# Flight Scout — Architecture Decision Records (ADRs)

> **Last verified:** `2026-12-28`
> **Policy:** Only record decisions supported by repository code, tests, docs, or verified user scope notes. Do NOT fabricate dates or alternatives when not documented.

---

## ADR Index

| ID | Title | Status | Version |
| :--- | :--- | :--- | :--- |
| [ADR-001](#adr-001-local-only-single-host-architecture) | Local-Only Single-Host Architecture | Accepted | Early / `0.100+` |
| [ADR-002](#adr-002-sqlite-wal-mode-with-text-decimal-prices) | SQLite WAL Mode with TEXT Decimal Prices | Accepted | Early / `0.100+` |
| [ADR-003](#adr-003-xdg-persistent-state-outside-code-folder) | XDG Persistent State Outside Code Folder | Accepted | `0.100`–`0.101` |
| [ADR-004](#adr-004-visible-browser-only-headlessfalse-no-bypass) | Visible Browser Only (`headless=False`), No Bypass | Accepted | Early / `0.100+` |
| [ADR-005](#adr-005-non-automated-login-assistant-sharing-persistent-profile) | Non-Automated Login Assistant Sharing Persistent Profile | Accepted | `0.100+` |
| [ADR-006](#adr-006-5-provider-deep-link-model-with-parameter-honesty) | 5-Provider Deep-Link Model with Parameter Honesty | Accepted | `0.100+` |
| [ADR-007](#adr-007-keyless-cnbecb-fx-feeds-offline-lookup-on-import) | Keyless CNB/ECB FX Feeds, Offline Lookup on Import | Accepted | `0.100+` |
| [ADR-008](#adr-008-strict-price_scope-isolation-never-fabricate-totals) | Strict `price_scope` Isolation (Never Fabricate Totals) | Accepted | `0.100+` (tightened `0.103`–`0.104`) |
| [ADR-009](#adr-009-quality-tiers-source_url_type-classification) | Quality Tiers & `source_url_type` Classification | Accepted | `0.102` |
| [ADR-010](#adr-010-strict-csp-zero-inline-styles-localhost-csrf) | Strict CSP (Zero Inline Styles) & Localhost CSRF | Accepted | `0.102` |
| [ADR-011](#adr-011-auto-run-session-id-autorun_run_id-9-rule-history-guards) | Auto-Run Session ID (`autorun_run_id`) & 9-Rule History Guards | Accepted | `0.103` |
| [ADR-012](#adr-012-strict-fastest-eligibility-explicit-leg-labels) | Strict `Fastest` Eligibility & Explicit Leg Labels | Accepted | `0.103` |
| [ADR-013](#adr-013-v0104-correctness-stabilization-scope-currency-cheapest-gate-kiwi-default) | `v0.104` Correctness Stabilization (Scope, Bare `$`, `Cheapest` Gate, Kiwi Default) | Accepted | `0.104` |

---

### ADR-001: Local-Only Single-Host Architecture
- **Status:** Accepted | **Version:** `0.100+` | **Code:** `app/config.py`, `app/main.py`, `start.sh`
- **Context:** Users need private family flight research with zero paid APIs, subscriptions, or cloud hosting.
- **Decision:** Run FastAPI + Uvicorn strictly on `127.0.0.1:8000` with a static vanilla HTML/CSS/JS frontend and no external backend.
- **Consequences:** Zero hosting cost and strong privacy; no remote multi-device access or multi-user authentication.

### ADR-002: SQLite WAL Mode with TEXT Decimal Prices
- **Status:** Accepted | **Version:** `0.100+` | **Code:** `app/db.py`
- **Context:** Flight prices and FX cross-rates require exact decimal arithmetic and reliable concurrent reads during Auto-Run.
- **Decision:** Persist all state in a single SQLite file with `PRAGMA journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`, storing prices and FX rates as `TEXT` strings parsed via `Decimal`.
- **Consequences:** Zero external DB server needed and zero floating-point drift; relies on OS file permissions (`0o600`) rather than SQLCipher encryption.

### ADR-003: XDG Persistent State Outside Code Folder
- **Status:** Accepted | **Version:** `0.100`–`0.101` | **Code:** `app/config.py`, `app/db.py`
- **Context:** Updating the `flight-scout/` code folder risked wiping `data/` and `reports/`.
- **Decision:** Store DB, PID, browser profile, extensions, and reports under `~/.local/share/flight-scout/` (`FLIGHT_SCOUT_HOME` / `FLIGHT_SCOUT_PORTABLE=1` overrides). Auto-migrate legacy in-folder state via SQLite online backup API.
- **Consequences:** Safe drop-in folder upgrades preserving all search history and logins.

### ADR-004: Visible Browser Only (`headless=False`), No Bypass
- **Status:** Accepted | **Version:** `0.100+` | **Code:** `app/services/auto_runner.py`
- **Context:** Flight portals enforce anti-bot protections and cookie gates; bypassing them violates ethical and architectural rules.
- **Decision:** Hardcode `headless=False` with zero stealth plugins, zero WebDriver spoofing, zero proxy rotation, zero CAPTCHA bypass, and zero hidden XHR sniffing. Provide 1-window × ≤3-tab pool, `90–180s` default per-provider pacing, and pause/skip/cooldown gates.
- **Consequences:** Fully transparent, ethical operation; real-world Skyscanner runs frequently hit CAPTCHA and must pause or skip.

### ADR-005: Non-Automated Login Assistant Sharing Persistent Profile
- **Status:** Accepted | **Version:** `0.100+` | **Code:** `app/services/auto_runner.py`
- **Context:** Google Sign-In blocks logins initiated inside Playwright-controlled browsers (`--enable-automation`).
- **Decision:** Spawn normal system Chrome via `subprocess.Popen` on the shared `browser_profile/` without automation flags, aligning Linux OS keyring encryption via `ignore_default_args=["--password-store=basic"]`.
- **Consequences:** Cookie consents and logins persist cleanly across Auto-Run sessions; users must close Login Assistant before starting Auto-Run.

### ADR-006: 5-Provider Deep-Link Model with Parameter Honesty
- **Status:** Accepted | **Version:** `0.100+` | **Code:** `app/services/deeplinks.py`
- **Context:** Travel websites silently ignore unsupported URL query parameters (stay tolerance, baggage filters, exact lap/seat infant counts).
- **Decision:** Support **Google Flights**, **Skyscanner**, **KAYAK**, **Kiwi**, and **Expedia**, encoding exactly 1 date pair per link across `ANCHOR` / `SHOULDER` / `EXTENDED` tiers and explicitly disclosing `supported_params`, `unsupported_params`, and theoretical vs sampled vs researched counts.
- **Consequences:** High user trust and manageable link counts; sampling is intentionally non-exhaustive.

### ADR-007: Keyless CNB/ECB FX Feeds, Offline Lookup on Import
- **Status:** Accepted | **Version:** `0.100+` | **Code:** `app/services/fx.py`, `app/main.py`
- **Context:** Foreign currencies (`EUR`, `USD`, `GBP`, etc.) must convert accurately to CZK without paid FX API keys or hanging import parsing on network timeouts.
- **Decision:** Fetch CNB `daily.txt` primary / ECB XML fallback only on explicit refresh (`18h` TTL cache in SQLite) plus manual overrides. During imports, use `allow_network=False`.
- **Consequences:** Fast, reliable offline parsing; non-CZK offers show `Missing CZK conversion` until the user refreshes FX rates.

### ADR-008: Strict `price_scope` Isolation (Never Fabricate Totals)
- **Status:** Accepted | **Version:** `0.100+` (tightened `0.103`) | **Code:** `app/services/ranking.py`, `app/services/parsers.py`
- **Context:** Child/infant taxes differ per carrier, so multiplying a `PER_PASSENGER` fare by traveler count produces false family totals.
- **Decision:** Partition `TOTAL_ITINERARY`, `PER_PASSENGER`, and `UNKNOWN`. Never multiply `PER_PASSENGER` into family totals; surface them separately.
- **Consequences:** Honest comparisons; tightened further in `v0.104` ([ADR-013](#adr-013-v0104-correctness-stabilization-scope-currency-cheapest-gate-kiwi-default)) so bare `"round trip"` wording no longer maps to `TOTAL_ITINERARY` (`KI-002`).

### ADR-009: Quality Tiers & `source_url_type` Classification
- **Status:** Accepted | **Version:** `0.102` | **Code:** `app/models.py`, `app/db.py`, `app/services/parsers.py`
- **Context:** Search result links differ from direct booking links, and partially parsed offers should be distinguishable from clean verified offers.
- **Decision:** Add `quality_level` (`VERIFIED` / `PARTIAL` / `UNVERIFIED`), `quality_reasons_json`, and `source_url_type` (`DIRECT_OFFER` / `SEARCH_URL` / `NONE`) via additive migration.
- **Consequences:** Cleaner ranking gates and user visibility; backfilled legacy rows honestly preserve `needs_review` mapping.

### ADR-010: Strict CSP (Zero Inline Styles) & Localhost CSRF
- **Status:** Accepted | **Version:** `0.102` | **Code:** `app/main.py`, `static/index.html`, `static/js/app.js`
- **Context:** Local web UI renders untrusted pasted/captured flight text and must resist XSS and cross-tab CSRF.
- **Decision:** Enforce `Content-Security-Policy` with `script-src 'self'; style-src 'self'` (zero `unsafe-inline`), Host/Origin checks, per-process CSRF token (`secrets.compare_digest`), and `createElement`/`textContent` DOM rendering.
- **Consequences:** Hardened UI verified with `0` console/CSP violations in Check J (`test_csp_zero_inline_styles_and_hidden_enforcement`).

### ADR-011: Auto-Run Session ID (`autorun_run_id`) & 9-Rule History Guards
- **Status:** Accepted | **Version:** `0.103` | **Date:** `2026-12-27` (verified via scope & code) | **Code:** `app/db.py`, `app/services/auto_runner.py`, `app/services/ranking.py`
- **Context:** Real-world `v0.102` PDFs exposed misleading inline deltas (`-4,468 CZK`, `+2,177 CZK`, `-8,954 CZK`) because each link in one Auto-Run created a separate `import_batch_id` and could compare against sibling offers from the same run (including across midnight UTC).
- **Decision:** Generate a unique `autorun_run_id` at Auto-Run start, persist it on `import_batches` and `offers` (indexed via `idx_offers_autorun`), and enforce all 9 strict rules in `_find_historical_comparison()`, plus a conservative 6-hour / same-UTC-date guard for legacy rows lacking `autorun_run_id`.
- **Consequences:** Eliminates same-session self-comparisons; shows `No comparable price history` whenever evidence is incomplete or ambiguous.

### ADR-012: Strict `Fastest` Eligibility & Explicit Leg Labels
- **Status:** Accepted | **Version:** `0.103` | **Date:** `2026-12-27` | **Code:** `app/services/ranking.py`, `static/js/app.js`
- **Context:** `v0.102` allowed `PER_PASSENGER` or ambiguous offers into `Fastest`, misleading family buyers.
- **Decision:** Require `TOTAL_ITINERARY`, valid currency, `price_czk`, `quality_level != "UNVERIFIED"`, both outbound & return durations (`> 0`), `total_journey_duration_min > 0`, `layover_included != "NO"`, and no airport mismatch. Render partial durations explicitly (`Outbound only`, `Return only`, `Total journey: ...`, `Unavailable`). Accept `Fastest Eligible = 0` as correct behavior.
- **Consequences:** Zero false fastest winners (`fastest_eligible=0` observed honestly on live `PRG → IST` `v0.103` run); `cheapest_eligible` parity gap closed in `v0.104` ([ADR-013](#adr-013-v0104-correctness-stabilization-scope-currency-cheapest-gate-kiwi-default)).

### ADR-013: `v0.104` Correctness Stabilization (Scope, Currency, `Cheapest` Gate, Kiwi Default)
- **Status:** Accepted | **Version:** `0.104` | **Date:** `2026-12-28` | **Code:** `app/services/parsers.py`, `app/services/ranking.py`, `static/index.html`, `spot_check.py`
- **Context:** Auditing `v0.103` surfaced three ranking-accuracy risks (`KI-002` `"round trip"` treated as `TOTAL_ITINERARY`, `KI-003` bare `$` guessed as `USD` on Expedia, `KI-004` `cheapest_eligible` omitting currency and `UNVERIFIED` checks) plus `KI-001` (`5/5` Kiwi live links returning `0` offers).
- **Decision:**
  1. Remove `"round trip"`/`"roundtrip"`/`"zpáteční"` from `TOTAL_ITINERARY` keywords; keep Google Flights same-page header confirmation (`Prices include required taxes + fees for N passengers`) **only** from the same parse text and matching `passenger_signature`.
  2. Never infer `"USD"` from bare `$` on any provider.
  3. Require `TOTAL_ITINERARY`, `price_czk`, valid non-`UNKNOWN` currency, `quality_level != "UNVERIFIED"`, and no airport mismatch for `cheapest_eligible`, keeping durations **optional** for `Cheapest` (mandatory only for `Fastest`/`Best Balance`). Normalize `UNKNOWN` checks case-insensitively.
  4. Uncheck Kiwi by default in `static/index.html` while keeping all Kiwi provider/deep-link/parser/Login Assistant code intact for manual opt-in.
- **Consequences:** Verified by `80/80` offline tests (`test_v104_acceptance.py`) and real Google Flights / Skyscanner CZ fixture probes; live Linux Mint `v0.104` diagnostics and `spot_check.py --cheapest-eligible` audit remain to be executed.
