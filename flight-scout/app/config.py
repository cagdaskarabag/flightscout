"""Local-only configuration constants and persistent user-state path resolution.

Zero API keys, zero tokens, zero .env credential loading, zero external AI.
Persistent runtime data (SQLite DB, browser profile cookies, PID, and reports)
defaults to ``~/.local/share/flight-scout/`` so replacing or deleting the
extracted ``flight-scout/`` code folder on updates never erases saved searches,
offers, FX cache, or provider logins.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def resolve_state_dir(project_root: Path = PROJECT_ROOT) -> Path:
    """Resolve persistent user-state directory outside the code folder by default."""
    custom = (os.environ.get("FLIGHT_SCOUT_HOME") or "").strip()
    if custom:
        return Path(custom).expanduser().resolve()
    if os.environ.get("FLIGHT_SCOUT_PORTABLE") == "1":
        return project_root
    xdg_data = (os.environ.get("XDG_DATA_HOME") or "").strip()
    base = Path(xdg_data).expanduser().resolve() if xdg_data else (Path.home() / ".local" / "share")
    return base / "flight-scout"


STATE_DIR = resolve_state_dir()
DATA_DIR = STATE_DIR / "data"
DB_PATH = Path(DATA_DIR / "flight_scout.db")
REPORTS_DIR = STATE_DIR / "reports"
STATIC_DIR = PROJECT_ROOT / "static"


def migrate_legacy_state(
    project_root: Path = PROJECT_ROOT,
    state_dir: Path = STATE_DIR,
) -> dict[str, Any]:
    """Non-destructively migrate legacy in-repo data/ & reports/ into state_dir.

    Runs only when state_dir is separate from project_root and target files do
    not yet exist. Uses SQLite's online backup API so WAL transactions in an
    older ``flight_scout.db-wal`` are preserved cleanly.
    """
    summary: dict[str, Any] = {
        "state_dir": str(state_dir),
        "db_migrated": False,
        "profile_migrated": False,
        "reports_migrated": 0,
    }
    target_data = state_dir / "data"
    target_profile = target_data / "browser_profile"
    target_reports = state_dir / "reports"

    state_dir.mkdir(parents=True, exist_ok=True)
    target_data.mkdir(parents=True, exist_ok=True)
    target_profile.mkdir(parents=True, exist_ok=True)
    target_reports.mkdir(parents=True, exist_ok=True)
    for d in (state_dir, target_data, target_profile, target_reports):
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass

    if state_dir.resolve() == project_root.resolve():
        return summary

    legacy_data = project_root / "data"
    legacy_db = legacy_data / "flight_scout.db"
    target_db = target_data / "flight_scout.db"
    if legacy_db.is_file() and not target_db.exists():
        tmp_db = target_data / "flight_scout.db.migrating"
        if tmp_db.exists():
            tmp_db.unlink()
        src_conn = sqlite3.connect(str(legacy_db), timeout=10.0)
        dst_conn = sqlite3.connect(str(tmp_db), timeout=10.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()
        os.replace(tmp_db, target_db)
        try:
            os.chmod(target_db, 0o600)
        except OSError:
            pass
        summary["db_migrated"] = True

    legacy_profile = legacy_data / "browser_profile"
    if legacy_profile.is_dir():
        target_has_files = any(target_profile.iterdir())
        if not target_has_files:
            ignore = shutil.ignore_patterns(
                "Singleton*",
                "lockfile",
                "*.lock",
                "LOCK",
                "Cache",
                "Code Cache",
                "GPUCache",
                "GrShaderCache",
                "ShaderCache",
                "Crashpad",
            )
            shutil.copytree(legacy_profile, target_profile, dirs_exist_ok=True, ignore=ignore)
            try:
                os.chmod(target_profile, 0o700)
            except OSError:
                pass
            summary["profile_migrated"] = True

    legacy_reports = project_root / "reports"
    if legacy_reports.is_dir() and not any(target_reports.iterdir()):
        copied = 0
        for item in sorted(legacy_reports.iterdir()):
            if item.is_dir() and not item.name.startswith("."):
                shutil.copytree(item, target_reports / item.name, dirs_exist_ok=True)
                copied += 1
        summary["reports_migrated"] = copied

    return summary


APP_VERSION = "0.110"

BIND_HOST = "127.0.0.1"
BIND_PORT = 8000
ALLOWED_HOSTS = frozenset({"127.0.0.1:8000", "localhost:8000", "127.0.0.1", "localhost"})
ALLOWED_ORIGINS = frozenset({"http://127.0.0.1:8000", "http://localhost:8000"})

DEFAULT_ORIGIN = "PRG"
DEFAULT_CURRENCY = "CZK"
DEFAULT_VALUE_PER_HOUR_CZK = 400.0

# Keyless public central-bank FX endpoints (read-only, no credentials)
CNB_DAILY_URL = (
    "https://www.cnb.cz/en/financial-markets/foreign-exchange-market/"
    "central-bank-exchange-rate-fixing/central-bank-exchange-rate-fixing/daily.txt"
)
ECB_DAILY_XML_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
FX_CACHE_TTL_HOURS = 18
FX_HTTP_TIMEOUT_SECONDS = 8.0

# Bounds & caps
MAX_DESTINATIONS = 3
MAX_WINDOW_DAYS = 62
MAX_PASSENGERS_TOTAL = 9
MAX_IMPORT_BYTES = 2 * 1024 * 1024  # 2 MiB hard upload/paste cap
MAX_DIAGNOSTIC_EXCERPT_BYTES = 64 * 1024  # 64 KiB
MAX_REPORT_FOLDER_BYTES = 25 * 1024 * 1024  # 25 MiB
MAX_REPORTS_KEEP_COUNT = 30
MAX_REPORTS_TOTAL_BYTES = 500 * 1024 * 1024  # 500 MiB

# Deep-link batch size
DEFAULT_BATCH_SIZE = 5

EXTENSIONS_DIR = DATA_DIR / "extensions"
UBLOCK_DIR = EXTENSIONS_DIR / "ublock"


def get_ublock_launch_args() -> list[str]:
    """Return Chromium flags to load uBlock Origin if present at UBLOCK_DIR."""
    if UBLOCK_DIR.is_dir() and (UBLOCK_DIR / "manifest.json").is_file():
        return [
            f"--disable-extensions-except={UBLOCK_DIR}",
            f"--load-extension={UBLOCK_DIR}",
        ]
    return []


def update_ublock_user_filters(domains_to_block: list[str]) -> bool:
    """Append domain block rules to uBlock Origin's user-filters.txt (or create it)."""
    try:
        UBLOCK_DIR.mkdir(parents=True, exist_ok=True)
        filters_path = UBLOCK_DIR / "user-filters.txt"
        existing = filters_path.read_text(encoding="utf-8", errors="replace") if filters_path.is_file() else ""
        lines = set(existing.splitlines())
        added = False
        for domain in domains_to_block:
            d = domain.strip().lower()
            if not d:
                continue
            rule = f"||{d}^"
            if rule not in lines:
                lines.add(rule)
                added = True
        if added:
            filters_path.write_text("\n".join(sorted(lines)) + "\n", encoding="utf-8")
        return True
    except OSError:
        return False

