#!/usr/bin/env bash
# Flight Scout — Option A: Idempotent local installer for Linux Mint 22.3
# Local-only | Zero API keys | Zero Playwright/Chromium | .venv only

set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$SCRIPT_DIR"
LOG_FILE="$PROJECT_ROOT/installation.log"
VENV_DIR="$PROJECT_ROOT/.venv"
REQ_FILE="$PROJECT_ROOT/requirements.txt"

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

# Handle accidental sudo execution by dropping privileges to SUDO_USER.
if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
  if [[ -n "${SUDO_USER:-}" && "${SUDO_USER}" != "root" ]]; then
    echo "INFO: Invoked as root via sudo; dropping privileges to '$SUDO_USER'."
    chown -R "$SUDO_USER":"$(id -gn "$SUDO_USER")" "$PROJECT_ROOT" 2>/dev/null || true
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
log_line "Flight Scout Option A installer started"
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

# Install Chromium for visible Playwright assisted mode (Option A+)
if run_logged "Install Playwright Chromium browser" "$VENV_PY" -m playwright install chromium; then
  log_line "OK: Chromium binary ready for visible Auto-Run mode."
else
  log_line "WARN: Chromium download failed. You can retry later with: .venv/bin/python -m playwright install chromium"
  log_line "WARN: If Linux system libraries are missing, run: sudo .venv/bin/python -m playwright install-deps chromium"
fi

# Ensure local runtime directories exist with restrictive permissions
mkdir -p "$PROJECT_ROOT/data" "$PROJECT_ROOT/data/browser_profile" "$PROJECT_ROOT/reports"
chmod 700 "$PROJECT_ROOT/data" "$PROJECT_ROOT/data/browser_profile" "$PROJECT_ROOT/reports"

# Syntax check across all app and test Python files
run_logged "Compile Python bytecode check" bash -c "cd '$PROJECT_ROOT' && '$VENV_PY' -m compileall -q app tests"

# Verify core imports without starting server
run_logged "Verify FastAPI/Uvicorn/Pydantic imports" "$VENV_PY" -c "import fastapi, uvicorn, pydantic, sqlite3; print('imports-ok')"

# Run offline test suite only (no live internet required)
run_logged "Run offline pytest suite" bash -c "cd '$PROJECT_ROOT' && '$VENV_PY' -m pytest -q tests"

# Ensure start.sh is executable
chmod +x "$PROJECT_ROOT/start.sh"

log_line "INSTALLATION RESULT: SUCCESS"
echo "Flight Scout Option A installed successfully. Start with: ./start.sh"
