# Flight Scout — Security & Privacy

> **Version covered:** `0.103`
> **Last verified:** `2026-12-27`
> **Source of truth:** `app/main.py`, `app/config.py`, `app/utils/security.py`, `app/reporting/reporter.py`, `app/diagnostics.py`, `static/js/app.js`

---

## 1. Threat Model & Trust Boundaries

Flight Scout is designed for a **single-user local desktop** (`http://127.0.0.1:8000`). Its primary threats are:
1. Accidental LAN/internet exposure of the local server.
2. DNS rebinding or cross-site request forgery (CSRF) from other browser tabs.
3. Cross-site scripting (XSS) via pasted/captured flight HTML or untrusted URLs.
4. Secret, token, cookie, or personal-data leakage in logs, reports, or diagnostic exports.
5. Unauthorized tampering with user data across updates or unsafe file uploads.

---

## 2. Implemented Security Controls

| Control | Implementation Detail | Verification Status |
| :--- | :--- | :--- |
| **Loopback-Only Binding** | `BIND_HOST = "127.0.0.1"`, `BIND_PORT = 8000` (`app/config.py:132-133`, `start.sh`). | Verified (Diagnostics Check I) |
| **Host & Origin Filtering** | `validate_host_and_origin()` rejects non-localhost `Host` or `Origin` headers with HTTP `403` (`app/main.py:157-158`). | Verified (Check B & I, `403` confirmed) |
| **Per-Process CSRF Token** | `CSRF_TOKEN = secrets.token_urlsafe(32)` checked via `secrets.compare_digest()` on all `POST`/`PUT`/`PATCH`/`DELETE` (`app/main.py:76, 159-162`). | Verified (Check I, `403` confirmed) |
| **Strict HTTP Security Headers** | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self';` (`app/main.py:164-170`). | Verified (Check J: `0` inline-style CSP violations) |
| **XSS-Safe UI Rendering** | `static/js/app.js` renders dynamic data with `createElement` + `textContent` (no raw HTML injection). Zero inline styles/scripts in `static/index.html`. | Verified (`test_csp_zero_inline_styles_and_hidden_enforcement`, Check J) |
| **HTML & URL Sanitization** | `strip_html_safely()` strips `<script>`, `<style>`, `<noscript>`, `<svg>`, `<template>`, and tags on import. `validate_https_url()` permits only `https://` URLs with valid hostnames and no embedded credentials. | Verified (`test_html_xss_stripping_and_ambiguous_dollar`, Check B) |
| **Upload & Input Caps** | `MAX_IMPORT_BYTES = 2 MiB`; IATA, date window (`MAX_WINDOW_DAYS = 62`), destination (`MAX_DESTINATIONS = 3`), and passenger (`MAX_PASSENGERS_TOTAL = 9`) validation enforced server-side. | Verified (`test_validators_and_decimal_parsing`) |
| **File & Directory Permissions** | `flight_scout.db` (`0o600`), `flight_scout.pid` (`0o600`), `installation.log` (`0o600`), `data/`, `browser_profile/`, `extensions/ublock/`, and `reports/*/` (`0o700`). | Verified (Check C: real DB `0o600`) |
| **Atomic File Writes** | `atomic_write_text()` performs `write -> flush -> fsync -> chmod 0o600 -> os.replace -> dir fsync`. | Verified (`test_atomic_reporter_diag_cap_and_retention`) |
| **Log & Diagnostic Redaction** | `sanitize_text_for_log()` and `redact_sensitive()` scrub Bearer/Basic tokens, cookies, secret query params, CSRF headers, emails, and user home paths. `environment.txt` uses a strict allowlist (never dumps `os.environ`). | Verified (Check B) |
| **Parameterized SQLite Queries** | All repository writes/reads use `?` placeholders; migrations inspect `PRAGMA table_info` before adding hardcoded column definitions. | Code-inspected (`app/db.py`) |

---

## 3. Browser Profile, Cookies & Optional Extension

- **Persistent Browser Profile (`~/.local/share/flight-scout/data/browser_profile/`, `0o700`):** Contains your Chrome/Chromium cookie consents and site logins. Keep this folder private and never commit it to Git or include it in diagnostic exports.
- **OS Keyring Consistency:** Both Login Assistant and Playwright pass `ignore_default_args=["--password-store=basic"]` so Linux keyring cookie encryption stays aligned.
- **Optional Bundled Extension (`extensions/ublock/`):** Contains a minimal `manifest.json` + `rules.json` copied to `~/.local/share/flight-scout/data/extensions/ublock/` and loaded via `get_ublock_launch_args()` when present to reduce ad/promo noise during parsing. It does **not** bypass CAPTCHAs, spoof WebDriver, rotate proxies, or sniff private APIs.

---

## 4. External Network Access Inventory

Flight Scout makes **zero** telemetry, analytics, or AI API calls. Outbound network connections occur strictly in these cases:

| Destination | Trigger | Purpose |
| :--- | :--- | :--- |
| `www.cnb.cz` | Explicit **Refresh CNB/ECB Rates** (`POST /api/fx/refresh`) or CLI verification without `--skip-network` | Keyless CNB daily FX rates |
| `www.ecb.europa.eu` | Only if CNB fails during explicit FX refresh | Keyless ECB XML FX fallback |
| Travel providers (`google.com`, `skyscanner.cz`, `kayak.com`, `kiwi.com`, `expedia.com`) | User opens link, Login Assistant, or visible Auto-Run | User-initiated flight search pages |
| PyPI / Playwright CDN | Only during `./kurulum.sh` setup | Install Python packages / Chromium fallback |

During imports (`_run_import_pipeline`), FX conversion sets `allow_network=False` so parsing never triggers outbound HTTP requests.

---

## 5. Local Storage, Credentials & Retention

- **Credentials:** Flight Scout stores **no API keys, passwords, or OAuth secrets**. Provider logins remain solely inside Chrome's persistent profile directory.
- **Client `localStorage`:** Stores only non-sensitive UI preference keys (such as `flight_scout_desktop_alerts_enabled` added in `v0.103`).
- **Retention Limits:**
  - Server report folders: max `30` runs / `500 MiB` (`prune_old_reports()`).
  - Per-report folder cap: `25 MiB`.
  - Per-batch diagnostic excerpt cap: `64 KiB`.
  - SQLite flight database: retained indefinitely until the user explicitly deletes or backs up/rotates it.

---

## 6. Known Security & Privacy Limitations

1. **No Multi-User Authentication:** Any local process or OS user sharing your desktop account with access to `127.0.0.1:8000` can reach the UI (and read `CSRF_TOKEN` via `GET /api/bootstrap`). Safe for single-user personal workstations only.
2. **Unencrypted SQLite & Raw Excerpts:** `flight_scout.db` relies on OS file permissions (`0o600`) and disk encryption (if enabled on your OS), not SQLCipher. `raw_excerpt` stores visible captured text from flight search pages (rarely sensitive, though it may reflect user-chosen routes/dates).
3. **Plaintext Localhost HTTP:** Uses `http://127.0.0.1:8000` (appropriate for loopback; never expose via port forwarding or reverse proxy without adding TLS and authentication).
4. **Desktop Browser Profile Sensitivity:** Treat `~/.local/share/flight-scout/data/browser_profile/` as equivalent to your personal browser session (active logins/cookies).
5. **No Automatic Verification of External Provider Terms:** Users remain responsible for respecting travel provider terms of service and keeping pacing respectful.
