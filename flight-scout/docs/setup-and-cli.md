# Setup, Launchers & CLI Tools

Flight Scout Option A+ targets **Linux Mint 22.3** (Ubuntu 24.04 base, Python 3.12+) and keeps all dependencies isolated inside a project-local `.venv/`.

---

## 1. Installation (`./kurulum.sh`)

```bash
cd flight-scout
chmod +x kurulum.sh start.sh
./kurulum.sh
```

What `kurulum.sh` performs idempotently:
1. Refuses pure `root` execution (if invoked via `sudo`, drops privileges to `SUDO_USER` and restores ownership).
2. Detects `python3.12` (or `python3` 3.11–3.13) and creates or reuses `.venv/`.
3. Installs pinned packages from `requirements.txt`:
   - `fastapi==0.115.6`
   - `uvicorn==0.34.0`
   - `pydantic==2.10.4`
   - `python-multipart==0.0.20`
   - `playwright==1.49.1`
   - `pytest==8.3.4`
4. Installs Playwright Chromium (`python -m playwright install chromium`) as a fallback browser binary.
5. Creates `~/.local/share/flight-scout/data/`, `browser_profile/`, and `reports/` with `chmod 700` (override with `FLIGHT_SCOUT_HOME` or `FLIGHT_SCOUT_PORTABLE=1`), and automatically migrates any legacy in-folder `data/` & `reports/` using SQLite's online backup API.
6. Compiles Python bytecode across `app/` and `tests/`, checks core imports, and executes the full offline `pytest` suite (`58` tests).
7. Logs all steps (with token/secret redaction) to `installation.log` (`chmod 600`).

> **Missing Linux libraries warning:** If Chromium complains about missing shared libraries (`libnss3`, `libgbm1`, etc.), run once:
> ```bash
> sudo .venv/bin/python -m playwright install-deps chromium
> ```

---

## 2. Starting & Stopping the Server (`./start.sh`)

### Background Mode (Default)

```bash
./start.sh
```

- Initializes `~/.local/share/flight-scout/reports/YYYY-MM-DD_HHMMSS/` before starting Uvicorn.
- Checks `127.0.0.1:8000` and frees any lingering Uvicorn/port-8000 listener automatically.
- Starts `uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log` detached with `nohup`, writes `~/.local/share/flight-scout/data/flight_scout.pid`, and polls `/api/bootstrap` until healthy.
- Prints the PID and leaves your terminal prompt free.

### Foreground Mode

```bash
./start.sh --foreground
```

Keeps server status attached to your terminal. Press `Ctrl+C` (`SIGINT`/`SIGTERM`) to shut down cleanly and finalize `report.md`.

### Stopping from the UI or Terminal

- **Web UI:** Click **Terminate Flight Scout** → **Yes, Terminate** in the top header (`POST /api/shutdown`). This stops any running Playwright session, closes any open Login Assistant browser, deletes `flight_scout.pid`, finalizes `report.md`, and terminates the server cleanly.
- **Terminal:** `kill $(cat ~/.local/share/flight-scout/data/flight_scout.pid)`

---

## 3. Browser Engine Priority & OS Keyring Cookies

In `app/services/auto_runner.py`, `detect_browser_binary()` searches in this order:
1. **System Google Chrome** (`google-chrome`, `google-chrome-stable`, `/usr/bin/google-chrome`, `/opt/google/chrome/chrome`) — *recommended for Google Account sign-ins*
2. **Microsoft Edge** (`microsoft-edge`)
3. **Brave** (`brave-browser`)
4. **System Chromium** (`chromium`, `chromium-browser`)
5. **Playwright Chromium** (`~/.cache/ms-playwright/chromium-*/...`)

Both Login Assistant (`subprocess.Popen`) and Playwright Auto-Run (`launch_persistent_context`) share `~/.local/share/flight-scout/data/browser_profile/` and pass `ignore_default_args=["--password-store=basic"]` so Linux OS keyring cookie encryption stays consistent between manual login and automated capture.

---

## 4. End-to-End Automated Test Search CLI (`run_prg_ist_test_search.py`)

Runs the `PRG -> IST` search workflow against a running `http://127.0.0.1:8000` server.

```bash
# Recommended first run: opens clean login tabs before starting Auto-Run
.venv/bin/python run_prg_ist_test_search.py --open-login

# Skip confirmation prompt if already logged in
.venv/bin/python run_prg_ist_test_search.py --yes

# Fast smoke test (2 links only, moderate pacing; CAPTCHAs auto-skip by default)
.venv/bin/python run_prg_ist_test_search.py --yes --max-links 2 --pacing moderate
```

### CLI Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--host` / `--port` | `127.0.0.1` / `8000` | Local server address. |
| `--origin` | `PRG` | Origin city or IATA code. |
| `--dest` | `IST` | Comma-separated destination IATA codes (1–3). |
| `--start` / `--end` | `2027-02-09` / `2027-02-11` | Departure window (`YYYY-MM-DD`). |
| `--stay` / `--tolerance` | `2` / `1` | Target stay days and `±` tolerance days. |
| `--adults` | `2` | Adult passenger count. |
| `--value-per-hour` | `400.0` | Time value in CZK/hour for Best Balance scoring. |
| `--sources` | All 5 providers | Comma-separated list (`Google Flights,Skyscanner,KAYAK,Kiwi,Expedia`). |
| `--pacing` | `slow` | `slow` (`90–180s`), `moderate` (`40–80s`), or `gentle` (`15–30s`). |
| `--pause-on-captcha` | `False` | Pause entire run on CAPTCHA and wait for manual input (default auto-skips blocked providers). |
| `--continue-on-captcha` | `False` | Deprecated alias for the default auto-skip behavior. |
| `--max-links` | `None` | Optional cap on total links to process. |
| `--open-login` | `False` | Opens non-automated multi-tab login window first and waits for `[Enter]`. |
| `--yes`, `-y` | `False` | Starts Auto-Run immediately without prompt. |

When running with `--pause-on-captcha`, you will hear a terminal bell (`\a`) on a CAPTCHA pause and can choose:
- `[Enter]` — I solved it in the open Chrome window, capture & continue
- `sp` + `[Enter]` — Skip the blocked provider and continue remaining providers
- `s` + `[Enter]` — Skip only the current link
- `q` + `[Enter]` — Stop the Auto-Run

---

## 5. Standalone Verification Suite (`run_local_verification.py`)

```bash
.venv/bin/python run_local_verification.py
# Offline-only (skip live CNB/ECB FX fetches):
.venv/bin/python run_local_verification.py --skip-network
```

Produces `verification_output_YYYY-MM-DD_HHMMSS.txt` (`chmod 600`) with 8 audit sections:
1. OS, Python `.venv`, package imports, `bash -n` syntax checks, CPU/RAM parallel capacity
2. Full `pytest` suite (`58/58`)
3. Live CNB & ECB FX feed connectivity (read-only)
4. Live localhost server security header & `403` rejection tests (`Bad Host`, `Bad Origin`, missing `X-CSRF-Token`)
5. Isolated temp-DB end-to-end pipeline test (deep links -> 5 sample fixtures -> ranking -> matching -> atomic `report.md`)
6. Optional `./real_captures/` parser verification if sample files are present
7. Read-only audit of `~/.local/share/flight-scout/data/flight_scout.db` (`WAL`, `0o600`, row counts) and the latest `~/.local/share/flight-scout/reports/*/` run
8. Live read-only invocation of standalone `spot_check.py` (skip with `--skip-spot-check`; tune with `--spot-per-source`, `--spot-total`, `--spot-seed`)
