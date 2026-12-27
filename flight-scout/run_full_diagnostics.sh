#!/usr/bin/env bash
# Flight Scout v0.103 — Autonomous QA & Full Diagnostics Suite (Categories A-J)
# Safely audits read-only DB & live server (if running) without mutating real data
# or stopping/restarting existing processes or Chromium sessions.

set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$SCRIPT_DIR"

if [[ -x "$PROJECT_ROOT/.venv/bin/python" ]]; then
  PY_BIN="$PROJECT_ROOT/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY_BIN="$(command -v python3)"
else
  echo "ERROR: No python3 interpreter found." >&2
  exit 1
fi

export PYTHONDONTWRITEBYTECODE=1
cd "$PROJECT_ROOT"
exec "$PY_BIN" -m app.diagnostics "$@"
