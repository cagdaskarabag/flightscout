#!/usr/bin/env bash
# Flight Scout — Option A: Local launcher bound strictly to 127.0.0.1:8000
# Creates reports/YYYY-MM-DD_HHMMSS/ FIRST and finalizes report.md atomically.

set -Eeuo pipefail

# Refuse to run as root
if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
  echo "ERROR: Do not run start.sh as root. Run as your normal user." >&2
  exit 1
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$SCRIPT_DIR"
HOST="127.0.0.1"
PORT="8000"
VENV_PY="$PROJECT_ROOT/.venv/bin/python"

# 1. Create timestamped report directory FIRST (before port or venv checks)
mkdir -p "$PROJECT_ROOT/reports"
chmod 700 "$PROJECT_ROOT/reports"
RUN_STAMP="$(date '+%Y-%m-%d_%H%M%S')"
REPORT_DIR="$PROJECT_ROOT/reports/$RUN_STAMP"
if [[ -e "$REPORT_DIR" ]]; then
  REPORT_DIR="${REPORT_DIR}_$$"
fi
mkdir -p "$REPORT_DIR/diagnostics"
chmod 700 "$REPORT_DIR"

RUN_START_UTC="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
FINAL_STATUS="FAILED"
FINAL_REASON="Exited before server start"
REPORT_FINALIZED=0
SERVER_PID=""
PYTHON_FOR_FINALIZE="python3"

write_atomic_report() {
  local status="$1"
  local reason="$2"
  local end_utc
  end_utc="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  if [[ "$REPORT_FINALIZED" -eq 1 ]]; then
    return 0
  fi
  REPORT_FINALIZED=1
  if command -v "$PYTHON_FOR_FINALIZE" >/dev/null 2>&1; then
    FLIGHT_SCOUT_REPORT_PATH="$REPORT_DIR/report.md" \
    FLIGHT_SCOUT_RUN_STATUS="$status" \
    FLIGHT_SCOUT_RUN_REASON="$reason" \
    FLIGHT_SCOUT_START_UTC="$RUN_START_UTC" \
    FLIGHT_SCOUT_END_UTC="$end_utc" \
    FLIGHT_SCOUT_BIND="${HOST}:${PORT}" \
    "$PYTHON_FOR_FINALIZE" - <<'PYEOF' || true
import os
from pathlib import Path

report_path = Path(os.environ["FLIGHT_SCOUT_REPORT_PATH"])
status = os.environ["FLIGHT_SCOUT_RUN_STATUS"]
reason = os.environ["FLIGHT_SCOUT_RUN_REASON"]
start_utc = os.environ["FLIGHT_SCOUT_START_UTC"]
end_utc = os.environ["FLIGHT_SCOUT_END_UTC"]
bind = os.environ["FLIGHT_SCOUT_BIND"]

# Preserve app-written report if the FastAPI RunReporter already finalized it.
if report_path.exists():
    existing = report_path.read_text(encoding="utf-8", errors="replace")
    if "<!-- FLIGHT_SCOUT_APP_REPORT -->" in existing:
        raise SystemExit(0)

content = f"""# Flight Scout Option A — Run Report

- **Status:** {status}
- **Reason:** {reason}
- **Started (UTC):** {start_utc}
- **Ended (UTC):** {end_utc}
- **Bind Address:** http://{bind}
- **Runtime Test Suite:** SKIPPED (offline tests run during kurulum.sh)

## Notes
- This fallback report was written atomically by `start.sh`.
- Check `startup.log` and `app.log` in this directory if present.
"""

tmp_path = report_path.with_suffix(".md.tmp")
with tmp_path.open("w", encoding="utf-8") as fh:
    fh.write(content)
    fh.flush()
    os.fsync(fh.fileno())
os.replace(tmp_path, report_path)
dir_fd = os.open(str(report_path.parent), os.O_RDONLY)
try:
    os.fsync(dir_fd)
finally:
    os.close(dir_fd)
PYEOF
  fi
}

cleanup() {
  local rc=$?
  if [[ -n "$SERVER_PID" ]] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill -TERM "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  if [[ "$REPORT_FINALIZED" -eq 0 ]]; then
    if [[ "$rc" -eq 0 ]]; then
      write_atomic_report "STOPPED" "Clean shutdown (exit=0)"
    else
      write_atomic_report "$FINAL_STATUS" "$FINAL_REASON (exit=$rc)"
    fi
  fi
}

handle_signal() {
  FINAL_STATUS="STOPPED"
  FINAL_REASON="Received termination signal (SIGINT/SIGTERM)"
  if [[ -n "$SERVER_PID" ]] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill -TERM "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  write_atomic_report "$FINAL_STATUS" "$FINAL_REASON"
  exit 0
}

trap cleanup EXIT
trap handle_signal INT TERM

STARTUP_LOG="$REPORT_DIR/startup.log"
TEST_RESULTS="$REPORT_DIR/test-results.txt"
printf 'Runtime automated test suite: SKIPPED at startup (executed offline during kurulum.sh).\n' > "$TEST_RESULTS"
printf '[%s] start.sh initialized report dir: %s\n' "$RUN_START_UTC" "$REPORT_DIR" > "$STARTUP_LOG"

# 2. Verify .venv exists
if [[ ! -x "$VENV_PY" ]]; then
  FINAL_REASON="Missing .venv at $VENV_PY — run ./kurulum.sh first"
  printf 'ERROR: %s\n' "$FINAL_REASON" | tee -a "$STARTUP_LOG" >&2
  exit 1
fi
PYTHON_FOR_FINALIZE="$VENV_PY"

# 3. Verify required imports inside .venv
if ! "$VENV_PY" -c "import fastapi, uvicorn, pydantic, sqlite3" >/dev/null 2>&1; then
  FINAL_REASON="Missing Python dependencies inside .venv — re-run ./kurulum.sh"
  printf 'ERROR: %s\n' "$FINAL_REASON" | tee -a "$STARTUP_LOG" >&2
  exit 1
fi

# 4. Probe 127.0.0.1:8000 strictly (without SO_REUSEADDR)
if ! "$VENV_PY" - <<'PYEOF' >>"$STARTUP_LOG" 2>&1
import socket, sys
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    sock.bind(("127.0.0.1", 8000))
except OSError as exc:
    print(f"Port 127.0.0.1:8000 is already in use or unavailable: {exc}")
    sys.exit(1)
finally:
    sock.close()
PYEOF
then
  FINAL_REASON="Port 127.0.0.1:8000 is already in use"
  printf 'ERROR: %s. See %s\n' "$FINAL_REASON" "$STARTUP_LOG" >&2
  exit 1
fi

# 5. Export report directory and launch Uvicorn strictly on 127.0.0.1:8000 (no --reload)
export FLIGHT_SCOUT_REPORT_DIR="$REPORT_DIR"
export PYTHONUNBUFFERED="1"
cd "$PROJECT_ROOT"

printf 'Starting Flight Scout Option A at http://%s:%s\n' "$HOST" "$PORT" | tee -a "$STARTUP_LOG"
printf 'Run report directory: %s\n' "$REPORT_DIR" | tee -a "$STARTUP_LOG"
printf 'Press Ctrl+C to stop cleanly.\n'

"$VENV_PY" -m uvicorn app.main:app --host "$HOST" --port "$PORT" --no-access-log &
SERVER_PID=$!
FINAL_STATUS="STOPPED"
FINAL_REASON="Server process exited"

wait "$SERVER_PID"
SERVER_RC=$?
SERVER_PID=""
if [[ "$SERVER_RC" -ne 0 ]]; then
  FINAL_STATUS="FAILED"
  FINAL_REASON="Uvicorn exited with non-zero status"
  write_atomic_report "$FINAL_STATUS" "$FINAL_REASON (exit=$SERVER_RC)"
  exit "$SERVER_RC"
fi
write_atomic_report "STOPPED" "Uvicorn exited cleanly"
