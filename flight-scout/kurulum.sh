#!/usr/bin/env bash
# Flight Scout — Option A+: Idempotent local installer for Linux Mint 22.3
# Local-only | Zero API keys | Visible Playwright/Chrome | .venv only

set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$SCRIPT_DIR"
LOG_FILE="$PROJECT_ROOT/installation.log"
VENV_DIR="$PROJECT_ROOT/.venv"
REQ_FILE="$PROJECT_ROOT/requirements.txt"

if [[ -n "${FLIGHT_SCOUT_HOME:-}" ]]; then
  STATE_DIR="$FLIGHT_SCOUT_HOME"
elif [[ "${FLIGHT_SCOUT_PORTABLE:-}" == "1" ]]; then
  STATE_DIR="$PROJECT_ROOT"
else
  STATE_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/flight-scout"
fi
DATA_DIR="$STATE_DIR/data"
REPORTS_DIR="$STATE_DIR/reports"

REDACT_PATTERN='(Bearer[[:space:]]+[^[:space:]]+|api[_-]?key=[^[:space:]&]+|token=[^[:space:]&]+|password=[^[:space:]&]+)'

log_line() {
  local msg="$1"
  local ts
  ts="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  local safe
  safe="$(printf '%s' "$msg" | sed -E "s/${REDACT_PATTERN}/[REDACTED]/Ig")"
  printf '[%s] %s\n' "$ts" "$safe" | tee -a "$LOG_FILE"
}

run_logged() {
  local desc="$1"
  shift
  log_line "STEP: $desc"
  if "$@" 2>&1 | sed -E "s/${REDACT_PATTERN}/[REDACTED]/Ig" | tee -a "$LOG_FILE"; then
    log_line "OK: $desc"
  else
    local rc=$?
    log_line "FAILED: $desc (exit=$rc)"
    return "$rc"
  fi
}

# Handle accidental sudo execution without recursive chown across PROJECT_ROOT.
if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
  if [[ -n "${SUDO_USER:-}" && "${SUDO_USER}" != "root" ]]; then
    echo "INFO: Invoked as root via sudo; dropping privileges to '$SUDO_USER' (no recursive chown applied)."
    if ! sudo -u "$SUDO_USER" test -w "$PROJECT_ROOT"; then
      echo "ERROR: '$PROJECT_ROOT' is not writable by '$SUDO_USER'. Fix ownership explicitly before running ./kurulum.sh as your normal user." >&2
      exit 1
    fi
    exec sudo -u "$SUDO_USER" -H bash "$PROJECT_ROOT/kurulum.sh" "$@"
  else
    echo "ERROR: Do not run kurulum.sh directly as root. Run as your normal user." >&2
    exit 1
  fi
fi

# Start clean log entry (append keeps previous install attempts auditable).
touch "$LOG_FILE"
chmod 600 "$LOG_FILE"
log_line "============================================================"
log_line "Flight Scout v0.103 installer started"
log_line "PROJECT_ROOT=$PROJECT_ROOT"
log_line "USER=$(id -un)"

on_err() {
  local rc=$?
  log_line "INSTALLATION RESULT: FAILED (exit=$rc)"
  echo "Installation failed. Check $LOG_FILE for details." >&2
  exit "$rc"
}
trap on_err ERR

# Verify prerequisites
if [[ ! -f "$REQ_FILE" ]]; then
  log_line "ERROR: Missing $REQ_FILE"
  exit 1
fi

PYTHON_BIN=""
if command -v python3.12 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3.12)"
elif command -v python3 >/dev/null 2>&1; then
  PY_VER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
  if [[ "$PY_VER" == "3.12" || "$PY_VER" == "3.13" || "$PY_VER" == "3.11" ]]; then
    PYTHON_BIN="$(command -v python3)"
    if [[ "$PY_VER" != "3.12" ]]; then
      log_line "WARN: python3.12 not found; using python $PY_VER ($PYTHON_BIN)."
    fi
  fi
fi

if [[ -z "$PYTHON_BIN" ]]; then
  log_line "ERROR: Python 3.12+ is required. Install with: sudo apt install python3.12 python3.12-venv"
  exit 1
fi

run_logged "Check Python version" "$PYTHON_BIN" --version

# Create or reuse project-local virtual environment
if [[ -x "$VENV_DIR/bin/python" ]]; then
  log_line "INFO: Reusing existing virtual environment at $VENV_DIR"
else
  run_logged "Create .venv" "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

VENV_PY="$VENV_DIR/bin/python"
VENV_PIP="$VENV_DIR/bin/pip"

if [[ ! -x "$VENV_PY" || ! -x "$VENV_PIP" ]]; then
  log_line "ERROR: .venv appears broken (missing python or pip). Remove .venv and re-run."
  exit 1
fi

run_logged "Install pinned dependencies into .venv" "$VENV_PIP" install --disable-pip-version-check -r "$REQ_FILE"

# Detect any usable system Chromium-family browser (preferred for Login Assistant & Google Sign-In)
SYSTEM_BROWSER=""
for bin in google-chrome google-chrome-stable microsoft-edge microsoft-edge-stable brave-browser chromium chromium-browser; do
  if command -v "$bin" >/dev/null 2>&1; then
    SYSTEM_BROWSER="$(command -v "$bin")"
    break
  fi
done
if [[ -n "$SYSTEM_BROWSER" ]]; then
  log_line "INFO: Detected system browser binary: $SYSTEM_BROWSER"
fi

# Install Chromium for visible Playwright assisted mode (Option A+)
if run_logged "Install Playwright Chromium browser" "$VENV_PY" -m playwright install chromium; then
  log_line "OK: Playwright Chromium binary ready for visible Auto-Run mode."
elif [[ -n "$SYSTEM_BROWSER" ]]; then
  log_line "WARN: Playwright Chromium download failed, but system browser '$SYSTEM_BROWSER' is available."
  log_line "WARN: If you need Playwright's bundled Chromium later, run: sudo .venv/bin/python -m playwright install-deps chromium && .venv/bin/python -m playwright install chromium"
else
  log_line "ERROR: Playwright Chromium installation failed AND no system Chrome/Chromium binary was found."
  log_line "ERROR: Install Google Chrome, or run: sudo .venv/bin/python -m playwright install-deps chromium && .venv/bin/python -m playwright install chromium"
  exit 1
fi

# Verify a real browser executable exists for Playwright (either system binary or Playwright cache)
run_logged "Verify browser binary availability" bash -c "cd '$PROJECT_ROOT' && '$VENV_PY' -c \"from pathlib import Path; from app.services.auto_runner import detect_browser_binary; info = detect_browser_binary(); p = info.get('path'); assert p and Path(p).is_file(), f'No usable browser binary detected: {info}'; print('browser-ok:', info['name'], p)\""

# Ensure persistent user-state directories exist outside code folder with restrictive permissions
mkdir -p "$DATA_DIR" "$DATA_DIR/browser_profile" "$DATA_DIR/extensions/ublock" "$REPORTS_DIR"
chmod 700 "$STATE_DIR" "$DATA_DIR" "$DATA_DIR/browser_profile" "$DATA_DIR/extensions" "$REPORTS_DIR"

if [[ -d "$PROJECT_ROOT/extensions/ublock" ]]; then
  cp -R "$PROJECT_ROOT/extensions/ublock/." "$DATA_DIR/extensions/ublock/"
  chmod -R 700 "$DATA_DIR/extensions/ublock"
fi

# Migrate any legacy in-folder data/ & reports/ safely into persistent STATE_DIR
run_logged "Migrate legacy data & browser profile if present" bash -c "cd '$PROJECT_ROOT' && '$VENV_PY' -c \"from app.config import migrate_legacy_state; print('migration:', migrate_legacy_state())\""

# Syntax check across all app and test Python files
run_logged "Compile Python bytecode check" bash -c "cd '$PROJECT_ROOT' && '$VENV_PY' -m compileall -q app tests"

# Verify core imports without starting server
run_logged "Verify FastAPI/Uvicorn/Pydantic imports" "$VENV_PY" -c "import fastapi, uvicorn, pydantic, sqlite3; print('imports-ok')"

# Run offline test suite only (no live internet required)
run_logged "Run offline pytest suite" bash -c "cd '$PROJECT_ROOT' && '$VENV_PY' -m pytest -q tests"

# Ensure executables
chmod +x "$PROJECT_ROOT/start.sh" "$PROJECT_ROOT/spot_check.py"
if [[ -f "$PROJECT_ROOT/run_full_diagnostics.sh" ]]; then
  chmod +x "$PROJECT_ROOT/run_full_diagnostics.sh"
fi

log_line "Persistent state directory: $STATE_DIR"
log_line "INSTALLATION RESULT: SUCCESS"
echo "Flight Scout v0.103 installed successfully."
echo "Persistent saves & logins: $DATA_DIR"
echo "Start with: ./start.sh"
