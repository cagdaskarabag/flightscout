# Flight Scout — Operator & Maintainer Guide

> **Version covered:** `0.103`
> **Last verified:** `2026-12-27`
> **Target platform:** Linux Mint 22.3 (Ubuntu 24.04 base), Python `3.12` (3.11–3.13 allowed by `kurulum.sh`)
> **Related docs:** [`ARCHITECTURE.md`](ARCHITECTURE.md) · [`DATA_MODEL.md`](DATA_MODEL.md) · [`TESTING_AND_VALIDATION.md`](TESTING_AND_VALIDATION.md) · [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md)

---

## 1. Requirements

- **OS:** Linux desktop with graphical display (X11/Wayland) for visible Chrome/Chromium.
- **Python:** `python3.12` (recommended) with `venv` module (`3.11`–`3.13` supported).
- **Browser:** System **Google Chrome** (`/usr/bin/google-chrome`) strongly recommended for Google Account sign-ins; Playwright Chromium installed as fallback.
- **Pinned Python Dependencies (`requirements.txt`):**
  - `fastapi==0.115.6`
  - `uvicorn==0.34.0`
  - `pydantic==2.10.4`
  - `python-multipart==0.0.20`
  - `playwright==1.49.1`
  - `pytest==8.3.4`
- **No external services or API keys required.**

---

## 2. Installation & First Setup

```bash
cd flight-scout
chmod +x kurulum.sh start.sh run_full_diagnostics.sh
./kurulum.sh
```

`kurulum.sh` runs idempotently and:
1. Refuses pure `root` execution (drops to `SUDO_USER` if launched via `sudo`).
2. Creates or reuses `.venv/` and installs pinned packages from `requirements.txt`.
3. Installs Playwright Chromium fallback binary.
4. Creates `~/.local/share/flight-scout/data/`, `browser_profile/`, `extensions/ublock/`, and `reports/` with `chmod 700` (copies bundled `extensions/ublock/` assets if present).
5. Migrates any legacy in-folder `data/` & `reports/` using SQLite's online backup API.
6. Compiles Python bytecode, verifies core imports, runs the offline `pytest` suite, and writes redacted `installation.log` (`0o600`).

If Chromium reports missing shared Linux libraries (`libnss3`, `libgbm1`, etc.):
```bash
sudo .venv/bin/python -m playwright install-deps chromium
```

---

## 3. Starting & Stopping the Server

### Background Mode (Default)
```bash
./start.sh
```
Frees any stale port-`8000` listener, initializes a new report folder under `~/.local/share/flight-scout/reports/YYYY-MM-DD_HHMMSS/`, starts Uvicorn (`127.0.0.1:8000 --no-access-log`) with `nohup`, saves `~/.local/share/flight-scout/data/flight_scout.pid`, and polls `/api/bootstrap` until healthy.

### Foreground Mode (Debugging)
```bash
./start.sh --foreground
```
Press `Ctrl+C` (`SIGINT`/`SIGTERM`) to shut down gracefully and finalize `report.md`.

### Stopping Safely
- **Preferred (UI):** Click **Terminate Flight Scout** → **Yes, Terminate** (`POST /api/shutdown`).
- **Terminal:**
  ```bash
  kill $(cat ~/.local/share/flight-scout/data/flight_scout.pid)
  ```

---

## 4. Environment Overrides & Paths

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `FLIGHT_SCOUT_HOME` | `$XDG_DATA_HOME/flight-scout` (`~/.local/share/flight-scout`) | Custom persistent state directory |
| `FLIGHT_SCOUT_PORTABLE` | unset (`0`) | Set to `1` to store `data/` & `reports/` inside `flight-scout/` |
| `FLIGHT_SCOUT_REPORT_DIR` | auto-created timestamped dir | Override active run report folder (used by `start.sh`) |

---

## 5. Database Backup, Restore & Integrity Checks

Always back up SQLite safely using the online backup API (never blindly copy only `flight_scout.db` while `-wal` exists on a live server):

```bash
# Safe hot backup
python3 -c "
import sqlite3, pathlib, datetime
src = pathlib.Path.home() / '.local/share/flight-scout/data/flight_scout.db'
dst = src.parent / f'backup_{datetime.date.today().isoformat()}.db'
s = sqlite3.connect(f'file:{src}?mode=ro', uri=True)
d = sqlite3.connect(dst)
s.backup(d)
d.close(); s.close()
print('Backed up to', dst)
"

# Read-only integrity check
python3 -c "
import sqlite3, pathlib
db = pathlib.Path.home() / '.local/share/flight-scout/data/flight_scout.db'
c = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
print('quick_check:', c.execute('PRAGMA quick_check;').fetchall())
print('journal_mode:', c.execute('PRAGMA journal_mode;').fetchone())
c.close()
"
```

**Restore:** Stop Flight Scout completely, remove stale `-wal`/`-shm` files, copy backup to `~/.local/share/flight-scout/data/flight_scout.db`, run `chmod 600` on it, then start `./start.sh`.

---

## 6. Safe Upgrades & Migrations

Because user data lives outside `flight-scout/`:
1. Stop Flight Scout cleanly (**Terminate Flight Scout**).
2. Create a database backup (Section 5).
3. Replace the `flight-scout/` application folder (keep `~/.local/share/flight-scout/` untouched).
4. Run `./kurulum.sh` (refreshes `.venv` if needed and runs all automated tests).
5. Run `./start.sh` — `init_db()` automatically applies any new additive migrations (`PRAGMA table_info` checks first; existing rows are preserved).
6. Run `./run_full_diagnostics.sh` to verify end-to-end health.

---

## 7. Logs & Autonomous Diagnostics

- **Per-run server logs:** `~/.local/share/flight-scout/reports/YYYY-MM-DD_HHMMSS/` (`report.md`, `environment.txt`, `application.log`, `errors.log`, `startup.log`, `server.log`, `diagnostics/`).
- **Autonomous QA Suite (Categories A–J):**
  ```bash
  ./run_full_diagnostics.sh
  ```
  Generates `diagnostics.json`, `FULL_DIAGNOSTIC_REPORT.html`, `FULL_DIAGNOSTIC_REPORT.pdf`, `manifest.json`, and 4 isolated UI screenshots under `~/.local/share/flight-scout/reports/diagnostics/YYYY-MM-DD_HHMMSS/`.
  - Audits the real DB strictly **read-only** (`mode=ro`, verifying mtime/size untouched).
  - Tests migrations and UI screenshots against **isolated temporary directories**.
- **Standalone verification script:**
  ```bash
  .venv/bin/python run_local_verification.py
  # Offline only:
  .venv/bin/python run_local_verification.py --skip-network
  ```
- **Spot check CLI:** `.venv/bin/python spot_check.py` (read-only offer inspection).
- **Test search CLI:** `.venv/bin/python run_prg_ist_test_search.py --open-login` (or `--yes --max-links 2 --pacing moderate`).

---

## 8. Recovery Procedures

| Symptom | Recovery Steps |
| :--- | :--- |
| **Chrome fails to start / profile locked (`SingletonLock`)** | Close any stray Chrome using the profile, then run `rm -f ~/.local/share/flight-scout/data/browser_profile/Singleton*`. |
| **Port `8000` already in use** | Run `./start.sh` (auto-cleans stale listener) or inspect `ss -tulpn \| grep 8000`. |
| **Google Sign-In rejected inside Auto-Run** | Never sign in inside Playwright window. Use Tab 1 **Browser Account & Login Assistant**, sign in, click **Close Login Browser**, then start Auto-Run. |
| **Non-CZK offers show `Missing CZK conversion`** | Open Tab 4 and click **Refresh CNB/ECB Rates** (`allow_network=False` prevents network fetches during import parsing). |
| **Skyscanner / Expedia / KAYAK CAPTCHA loop** | Keep pacing on `slow` (`90–180s`), disable VPN if active, or click **Skip [Provider] & Continue Others**. |
| **`latest_report_dir` shows `Status: RUNNING`** | Normal while server is up; becomes `SUCCESS` after clean shutdown. |
