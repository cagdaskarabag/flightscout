"""Atomic execution reporting, bounded diagnostics, and retention pruning.

- Atomic report.md writing: temp file -> flush -> fsync -> os.replace -> dir fsync
- Strict allowlisted environment.txt (NEVER dumps os.environ)
- Sanitized diagnostics <= 64 KB per excerpt, <= 25 MB per folder
- Retention pruning: keep last 30 runs AND <= 500 MB total
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.config import (
    MAX_DIAGNOSTIC_EXCERPT_BYTES,
    MAX_REPORTS_KEEP_COUNT,
    MAX_REPORTS_TOTAL_BYTES,
    MAX_REPORT_FOLDER_BYTES,
)
from app.utils.security import sanitize_text_for_log, utc_now_iso


def atomic_write_text(target: Path, content: str) -> None:
    """Atomically write UTF-8 text via temp file + fsync + os.replace + parent dir fsync."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.{os.getpid()}.tmp"
    data = content.encode("utf-8", errors="replace")
    with open(tmp_path, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    try:
        os.chmod(tmp_path, 0o600)
    except OSError:
        pass
    os.replace(tmp_path, target)
    # Best-effort directory fsync for crash durability on POSIX
    try:
        dir_fd = os.open(str(target.parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass


def folder_size_bytes(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def prune_old_reports(
    reports_root: Path,
    keep_count: int = MAX_REPORTS_KEEP_COUNT,
    max_total_bytes: int = MAX_REPORTS_TOTAL_BYTES,
) -> list[str]:
    """Delete oldest timestamped report directories exceeding count or total size caps."""
    if not reports_root.exists():
        return []
    dirs = sorted(
        [p for p in reports_root.iterdir() if p.is_dir() and not p.name.startswith(".")],
        key=lambda p: p.name,
    )
    removed: list[str] = []
    # 1. Count cap
    while len(dirs) > keep_count:
        oldest = dirs.pop(0)
        shutil.rmtree(oldest, ignore_errors=True)
        removed.append(oldest.name)

    # 2. Total bytes cap (always preserve the single newest folder if present)
    while len(dirs) > 1:
        total = sum(folder_size_bytes(d) for d in dirs)
        if total <= max_total_bytes:
            break
        oldest = dirs.pop(0)
        shutil.rmtree(oldest, ignore_errors=True)
        removed.append(oldest.name)
    return removed


def build_allowlisted_environment_text() -> str:
    """Return strictly allowlisted host/runtime metadata (NEVER full os.environ)."""
    disk_free_gb = "Unknown"
    try:
        usage = shutil.disk_usage(Path.cwd())
        disk_free_gb = f"{usage.free / (1024 ** 3):.2f} GiB"
    except OSError:
        pass
    lines = [
        f"generated_at: {utc_now_iso()}",
        f"os_system: {platform.system()}",
        f"os_release: {platform.release()}",
        f"machine: {platform.machine()}",
        f"python_version: {sys.version.split()[0]}",
        f"venv_active: {sys.prefix != sys.base_prefix}",
        f"disk_free_approx: {disk_free_gb}",
        "api_keys_used: false (Option A+ zero-API architecture)",
        "browser_automation_used: true (visible Playwright assisted mode when Auto-Run is invoked)",
        "browser_visible: true (headless=False enforced)",
        "stealth_or_bypass_used: false (zero CAPTCHA bypass, zero proxy rotation)",
    ]
    return "\n".join(lines) + "\n"


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        raw = super().format(record)
        return sanitize_text_for_log(raw, max_bytes=8192)


class RunReporter:
    """Manages one timestamped report directory for a single server run."""

    def __init__(self, reports_root: Path, run_dir: Optional[Path] = None) -> None:
        self.reports_root = reports_root
        self.reports_root.mkdir(parents=True, exist_ok=True)
        if run_dir is not None:
            self.run_dir = run_dir
        else:
            stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            candidate = self.reports_root / stamp
            if candidate.exists():
                candidate = self.reports_root / f"{stamp}_{os.getpid()}"
            self.run_dir = candidate
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.diag_dir = self.run_dir / "diagnostics"
        self.diag_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.run_dir, 0o700)
            os.chmod(self.diag_dir, 0o700)
        except OSError:
            pass

        self.started_at = utc_now_iso()
        self.events: list[str] = []
        self.status = "RUNNING"
        self.exit_code: Optional[int] = None
        self.app_log = self.run_dir / "application.log"
        self.error_log = self.run_dir / "errors.log"
        self.test_results = self.run_dir / "test-results.txt"
        self.env_file = self.run_dir / "environment.txt"
        self.report_md = self.run_dir / "report.md"

        # Initialize required files safely
        if not self.env_file.exists():
            atomic_write_text(self.env_file, build_allowlisted_environment_text())
        if not self.test_results.exists():
            atomic_write_text(
                self.test_results,
                "Tests were NOT executed during this runtime server session.\n"
                "Run `pytest` or `./kurulum.sh` to execute offline unit tests.\n",
            )
        self.app_log.touch(exist_ok=True)
        self.error_log.touch(exist_ok=True)
        self._logger = self._build_logger()
        self.finalize(status="RUNNING", summary="Server run initialized.")

    def _build_logger(self) -> logging.Logger:
        logger = logging.getLogger(f"flight_scout.run.{self.run_dir.name}")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        if not logger.handlers:
            fmt = _RedactingFormatter("%(asctime)s %(levelname)s %(message)s")
            app_h = logging.FileHandler(self.app_log, encoding="utf-8")
            app_h.setFormatter(fmt)
            logger.addHandler(app_h)
            err_h = logging.FileHandler(self.error_log, encoding="utf-8")
            err_h.setLevel(logging.ERROR)
            err_h.setFormatter(fmt)
            logger.addHandler(err_h)
        return logger

    def log_info(self, message: str) -> None:
        clean = sanitize_text_for_log(message, max_bytes=4096)
        self.events.append(f"[{utc_now_iso()}] INFO: {clean}")
        self._logger.info(clean)

    def log_error(self, message: str) -> None:
        clean = sanitize_text_for_log(message, max_bytes=4096)
        self.events.append(f"[{utc_now_iso()}] ERROR: {clean}")
        self._logger.error(clean)

    def write_diagnostic(self, name: str, content: str) -> Optional[Path]:
        """Write bounded, sanitized diagnostic excerpt respecting 64 KB & 25 MB caps."""
        safe_name = "".join(c for c in name if c.isalnum() or c in ("_", "-", ".")) or "diag.txt"
        if folder_size_bytes(self.run_dir) >= MAX_REPORT_FOLDER_BYTES:
            self.log_error(f"Diagnostic skipped ({safe_name}): report folder reached 25 MB cap.")
            return None
        sanitized = sanitize_text_for_log(content, max_bytes=MAX_DIAGNOSTIC_EXCERPT_BYTES)
        target = self.diag_dir / safe_name
        atomic_write_text(target, sanitized)
        return target

    def finalize(self, status: str, summary: str = "", exit_code: Optional[int] = None, extra: Optional[dict[str, Any]] = None) -> Path:
        self.status = status
        if exit_code is not None:
            self.exit_code = exit_code
        lines = [
            "# Flight Scout Option A — Execution Report",
            "",
            f"- **Run Directory:** `{self.run_dir.name}`",
            f"- **Started At (UTC):** `{self.started_at}`",
            f"- **Finalized At (UTC):** `{utc_now_iso()}`",
            f"- **Status:** `{self.status}`",
            f"- **Exit Code:** `{self.exit_code if self.exit_code is not None else 'N/A'}`",
            f"- **Summary:** {sanitize_text_for_log(summary, 1024)}",
            "",
        ]
        if extra:
            lines.append("## Details")
            for k, v in extra.items():
                lines.append(f"- **{k}:** `{sanitize_text_for_log(str(v), 512)}`")
            lines.append("")
        lines.append("## Recent Events")
        for ev in self.events[-30:]:
            lines.append(f"- {ev}")
        if not self.events:
            lines.append("- None recorded.")
        lines.append("")
        lines.append(
            "> Zero API keys, zero stealth/CAPTCHA bypass, zero secrets recorded. "
            "Auto-Run uses visible Playwright browser extraction (`headless=False`)."
        )
        lines.append("")
        if self.status in ("SUCCESS", "STOPPED", "FAILED"):
            lines.insert(0, "<!-- FLIGHT_SCOUT_APP_REPORT -->")
        atomic_write_text(self.report_md, "\n".join(lines))
        return self.report_md
