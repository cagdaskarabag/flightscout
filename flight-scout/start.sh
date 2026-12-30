#!/usr/bin/env bash
# Flight Scout — Option A+: Local launcher bound strictly to 127.0.0.1:8000
# Runs detached in the background by default so your terminal stays free.
# Pass --foreground if you want to keep logs attached to the current terminal.

set -Eeuo pipefail

# Refuse to run as root
if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
  echo "ERROR: Do not run start.sh as root. Run as your normal user." >&2
  exit 1
fi

FOREGROUND=0
if [[ "${1:-}" == "--foreground" ]]; then
  FOREGROUND=1
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$SCRIPT_DIR"
HOST="127.0.0.1"
PORT="8000"
VENV_PY="$PROJECT_ROOT/.venv/bin/python"
if [[ -n "${FLIGHT_SCOUT_HOME:-}" ]]; then
  STATE_DIR="$FLIGHT_SCOUT_HOME"
elif [[ "${FLIGHT_SCOUT_PORTABLE:-}" == "1" ]]; then
  STATE_DIR="$PROJECT_ROOT"
else
  STATE_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/flight-scout"
fi
DATA_DIR="$STATE_DIR/data"
REPORTS_DIR="$STATE_DIR/reports"
PID_FILE="$DATA_DIR/flight_scout.pid"

# 1. Create timestamped report directory FIRST inside persistent STATE_DIR
mkdir -p "$REPORTS_DIR" "$DATA_DIR"
chmod 700 "$STATE_DIR" "$REPORTS_DIR" "$DATA_DIR"
RUN_STAMP="$(date '+%Y-%m-%d_%H%M%S')"
REPORT_DIR="$REPORTS_DIR/$RUN_STAMP"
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

if report_path.exists():
    existing = report_path.read_text(encoding="utf-8", errors="replace")
    if "<!-- FLIGHT_SCOUT_APP_REPORT -->" in existing:
        raise SystemExit(0)

content = f"""# Flight Scout Option A+ — Run Report

- **Status:** {status}
- **Reason:** {reason}
- **Started (UTC):** {start_utc}
- **Ended (UTC):** {end_utc}
- **Bind Address:** http://{bind}
- **Runtime Test Suite:** SKIPPED (offline tests run during kurulum.sh)

## Notes
- This fallback report was written atomically by `start.sh`.
- Check `startup.log` and `server.log` in this directory if present.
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

cleanup_fg() {
  local rc=$?
  if [[ -n "$SERVER_PID" ]] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill -TERM "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
  if [[ "$REPORT_FINALIZED" -eq 0 ]]; then
    if [[ "$rc" -eq 0 ]]; then
      write_atomic_report "STOPPED" "Clean shutdown (exit=0)"
    else
      write_atomic_report "$FINAL_STATUS" "$FINAL_REASON (exit=$rc)"
    fi
  fi
}

handle_signal_fg() {
  FINAL_STATUS="STOPPED"
  FINAL_REASON="Received termination signal (SIGINT/SIGTERM)"
  if [[ -n "$SERVER_PID" ]] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill -TERM "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
  write_atomic_report "$FINAL_STATUS" "$FINAL_REASON"
  exit 0
}

STARTUP_LOG="$REPORT_DIR/startup.log"
SERVER_LOG="$REPORT_DIR/server.log"
TEST_RESULTS="$REPORT_DIR/test-results.txt"
printf 'Runtime automated test suite: SKIPPED at startup (executed offline during kurulum.sh).\n' > "$TEST_RESULTS"
printf '[%s] start.sh initialized report dir: %s\n' "$RUN_START_UTC" "$REPORT_DIR" > "$STARTUP_LOG"

# 2. Verify .venv exists
if [[ ! -x "$VENV_PY" ]]; then
  FINAL_REASON="Missing .venv at $VENV_PY — run ./kurulum.sh first"
  printf 'ERROR: %s\n' "$FINAL_REASON" | tee -a "$STARTUP_LOG" >&2
  write_atomic_report "$FINAL_STATUS" "$FINAL_REASON"
  exit 1
fi
PYTHON_FOR_FINALIZE="$VENV_PY"

# 3. Verify required imports inside .venv
if ! "$VENV_PY" -c "import fastapi, uvicorn, pydantic, sqlite3" >/dev/null 2>&1; then
  FINAL_REASON="Missing Python dependencies inside .venv — re-run ./kurulum.sh"
  printf 'ERROR: %s\n' "$FINAL_REASON" | tee -a "$STARTUP_LOG" >&2
  write_atomic_report "$FINAL_STATUS" "$FINAL_REASON"
  exit 1
fi

# 4. Probe 127.0.0.1:8000 and automatically free port if occupied by a lingering Python/Uvicorn process
if ! "$VENV_PY" - <<'PYEOF' >>"$STARTUP_LOG" 2>&1
import socket, sys
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    sock.bind(("127.0.0.1", 8000))
except OSError as exc:
    sys.exit(1)
finally:
    sock.close()
PYEOF
then
  printf 'Port 127.0.0.1:8000 is occupied. Automatically freeing port...\n' | tee -a "$STARTUP_LOG"
  if command -v fuser >/dev/null 2>&1; then
    fuser -k 8000/tcp >/dev/null 2>&1 || true
  elif command -v lsof >/dev/null 2>&1; then
    pids="$(lsof -t -i:8000 2>/dev/null || true)"
    if [[ -n "$pids" ]]; then
      kill -9 $pids >/dev/null 2>&1 || true
    fi
  fi
  pkill -f "uvicorn app\.main:app" >/dev/null 2>&1 || true
  sleep 0.5
fi

# 5. Export report directory and launch Uvicorn strictly on 127.0.0.1:8000
export FLIGHT_SCOUT_REPORT_DIR="$REPORT_DIR"
export PYTHONUNBUFFERED="1"
cd "$PROJECT_ROOT"

if [[ "$FOREGROUND" -eq 1 ]]; then
  trap cleanup_fg EXIT
  trap handle_signal_fg INT TERM
  printf 'Starting Flight Scout v0.110 (foreground) at http://%s:%s\n' "$HOST" "$PORT" | tee -a "$STARTUP_LOG"
  printf 'Run report directory: %s\n' "$REPORT_DIR" | tee -a "$STARTUP_LOG"
  printf 'Press Ctrl+C to stop cleanly.\n'
  "$VENV_PY" -m uvicorn app.main:app --host "$HOST" --port "$PORT" --no-access-log &
  SERVER_PID=$!
  printf '%s\n' "$SERVER_PID" > "$PID_FILE"
  chmod 600 "$PID_FILE" 2>/dev/null || true
  FINAL_STATUS="STOPPED"
  FINAL_REASON="Server process exited"
  wait "$SERVER_PID"
  SERVER_RC=$?
  SERVER_PID=""
  rm -f "$PID_FILE"
  if [[ "$SERVER_RC" -ne 0 ]]; then
    FINAL_STATUS="FAILED"
    FINAL_REASON="Uvicorn exited with non-zero status"
    write_atomic_report "$FINAL_STATUS" "$FINAL_REASON (exit=$SERVER_RC)"
    exit "$SERVER_RC"
  fi
  write_atomic_report "STOPPED" "Uvicorn exited cleanly"
  exit 0
fi

# Background detached mode (default — leaves your terminal free!)
nohup "$VENV_PY" -m uvicorn app.main:app --host "$HOST" --port "$PORT" --no-access-log \
  >> "$SERVER_LOG" 2>&1 < /dev/null &
SERVER_PID=$!
disown "$SERVER_PID" 2>/dev/null || true
printf '%s\n' "$SERVER_PID" > "$PID_FILE"
chmod 600 "$PID_FILE" 2>/dev/null || true

# Wait up to 10 seconds for server readiness check
READY=0
for _ in $(seq 1 40); do
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    break
  fi
  if "$VENV_PY" - <<'PYEOF' >/dev/null 2>&1
import urllib.request
with urllib.request.urlopen("http://127.0.0.1:8000/api/bootstrap", timeout=1) as r:
    assert r.status == 200
PYEOF
  then
    READY=1
    break
  fi
  sleep 0.25
done

if [[ "$READY" -ne 1 ]]; then
  if kill -0 "$SERVER_PID" 2>/dev/null; then
    printf 'WARNING: Server process started (PID: %s) but did not respond yet.\n' "$SERVER_PID" | tee -a "$STARTUP_LOG"
    printf 'Check log: %s\n' "$SERVER_LOG"
    printf 'To stop:   kill %s\n' "$SERVER_PID"
    exit 0
  fi
  rm -f "$PID_FILE"
  FINAL_REASON="Uvicorn exited during startup"
  printf 'ERROR: %s. Check %s\n' "$FINAL_REASON" "$SERVER_LOG" >&2
  tail -n 20 "$SERVER_LOG" >&2 || true
  write_atomic_report "$FINAL_STATUS" "$FINAL_REASON"
  exit 1
fi

printf 'Flight Scout v0.110 started in the background (terminal is free!).\n' | tee -a "$STARTUP_LOG"
printf '  URL:       http://%s:%s\n' "$HOST" "$PORT" | tee -a "$STARTUP_LOG"
printf '  PID:       %s\n' "$SERVER_PID" | tee -a "$STARTUP_LOG"
printf '  Data dir:  %s\n' "$DATA_DIR" | tee -a "$STARTUP_LOG"
printf '  Reports:   %s\n' "$REPORT_DIR" | tee -a "$STARTUP_LOG"
printf '  Log:       %s\n' "$SERVER_LOG" | tee -a "$STARTUP_LOG"
printf '  PID file:  %s\n' "$PID_FILE" | tee -a "$STARTUP_LOG"
printf '  Stop:      Click "Terminate Flight Scout" in the UI, or run: kill %s\n' "$SERVER_PID"
