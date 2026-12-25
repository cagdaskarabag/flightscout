"""Local-only configuration constants for Flight Scout Option A.

Zero API keys, zero tokens, zero .env credential loading, zero external AI.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = Path(DATA_DIR / "flight_scout.db")
REPORTS_DIR = PROJECT_ROOT / "reports"
STATIC_DIR = PROJECT_ROOT / "static"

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
