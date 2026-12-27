# Security & Troubleshooting

---

## 1. Threat Model & Local Security Controls

Flight Scout assumes a **single-user local desktop environment** (`http://127.0.0.1:8000`) and hardens against accidental network exposure, DNS rebinding, CSRF from external browser tabs, XSS from pasted/captured flight HTML, and sensitive data leaks in logs.

| Control | Implementation |
| :--- | :--- |
| **Loopback Bind Only** | `start.sh` and `app/config.py` enforce `127.0.0.1:8000`. |
| **Host & Origin Filtering** | `validate_host_and_origin()` rejects non-localhost `Host` or `Origin` headers with HTTP `403`. |
| **Per-Process CSRF Token** | `secrets.token_urlsafe(32)` validated via `secrets.compare_digest()` on every `POST`/`PUT`/`PATCH`/`DELETE`. |
| **HTTP Security Headers** | `Content-Security-Policy` (`default-src 'self'`, `script-src 'self'`, `frame-ancestors 'none'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`. |
| **XSS-Safe UI & Imports** | `static/js/app.js` renders fields with `createElement` + `textContent`; HTML snippets pass `strip_html_safely()`; all URLs require `https://` without embedded credentials (`validate_https_url()`). |
| **File & DB Permissions** | `~/.local/share/flight-scout/data/flight_scout.db` (`0o600`, WAL mode), `~/.local/share/flight-scout/data/browser_profile/` (`0o700`), `~/.local/share/flight-scout/reports/*/` (`0o700`), `installation.log` (`0o600`). |
| **Log & Report Redaction** | `sanitize_text_for_log()` redacts Bearer/Basic tokens, cookies, secret query params, and email addresses; `environment.txt` uses a strict allowlist (never dumps `os.environ`). |
| **Atomic Reporting & Caps** | `atomic_write_text()` performs `write -> flush -> fsync -> chmod 0o600 -> os.replace -> dir fsync`; reports prune to max `30` folders / `500 MiB`, diagnostics cap at `64 KiB` / `25 MiB` per run, imports cap at `2 MiB`. |

---

## 2. Troubleshooting Common Issues

### `table.fx_rates_rows: 0` or Non-CZK Offers Excluded from Cheapest/Best Balance
- **Cause:** `_run_import_pipeline()` looks up exchange rates strictly from the local SQLite `fx_rates` cache (`allow_network=False`) so imports never hang on network calls. If you haven't refreshed central-bank rates yet, `EUR`/`USD`/`GBP` offers import cleanly with `price_czk = None`.
- **Fix:** Open Tab **4. History & Sources** and click **Refresh CNB/ECB Rates** (`POST /api/fx/refresh`). All cached CNB/ECB rates persist in `~/.local/share/flight-scout/data/flight_scout.db` for 18 hours (and remain usable as stale cached rates with transparent `rate_date` thereafter).

### Google Flights Shows "Sign in" or Rejects Sign-In Inside Auto-Run
- **Cause:** Google blocks login flows started inside Playwright-launched windows showing `"Chrome is being controlled by automated test software"`.
- **Fix:** **Never** click Sign In inside the Auto-Run window. Instead, use **Browser Account & Login Assistant -> Open Checked Providers** (or `run_prg_ist_test_search.py --open-login`), which launches system Chrome without automation flags, sign in once, click **Close Login Browser**, and then start Auto-Run.

### Skyscanner / Expedia / KAYAK Frequently Hit CAPTCHA
- **Cause:** Aggressive PerimeterX / DataDome anti-bot rules when querying too rapidly or from flagged residential/VPN IPs.
- **Fix:**
  1. Keep pacing on **Slow Human Pace (90–180s / site)**.
  2. Disable VPN if possible during searches.
  3. On CAPTCHA pause, either solve it inside the open Chrome window and click **I Solved It — Continue**, or click **Skip [Provider] & Continue Others** so Google Flights and Kiwi keep running uninterrupted.

### `latest_report_dir` Shows `Status: RUNNING` During `run_local_verification.py`
- **Cause:** `./start.sh` keeps `report.md` in `RUNNING` state while the Uvicorn server is actively serving requests.
- **Fix:** Normal! Clicking **Terminate Flight Scout** in the UI (`POST /api/shutdown`) or pressing `Ctrl+C` in `--foreground` mode atomically updates `report.md` to `Status: SUCCESS` (`Clean server shutdown.`).

### Playwright Launches Blank or Crashes on Missing Linux Libraries
- **Cause:** Missing Chromium OS shared dependencies or leftover `SingletonLock` after a force-kill.
- **Fix:**
  ```bash
  sudo .venv/bin/python -m playwright install-deps chromium
  rm -f ~/.local/share/flight-scout/data/browser_profile/Singleton*
  ```

### Need to Share Diagnostics?
Run:
```bash
.venv/bin/python run_local_verification.py
```
This creates `verification_output_YYYY-MM-DD_HHMMSS.txt` with redacted paths/logs and read-only SQLite row counts ready to inspect or share safely.
