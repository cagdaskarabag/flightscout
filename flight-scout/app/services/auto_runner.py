"""Visible (headful) Playwright assisted runner for Flight Scout Option A+.

STRICT ETHICAL & ARCHITECTURAL RULES:
- ALWAYS runs visible Chromium (headless=False) so a human can see every step.
- ZERO stealth plugins, ZERO webdriver spoofing, ZERO proxy rotation,
  ZERO CAPTCHA bypass, ZERO hidden/private API sniffing.
- Pauses immediately on CAPTCHA / bot verification walls by default
  (stop_on_captcha=True, configurable), keeps Chrome open for human action or
  per-provider skipping, and processes eligible links inside 1 visible window
  with up to 3 provider tabs using deliberate slow human-paced per-provider
  cooldowns (default 90–180s).
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import queue
import random
import re
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from app.config import get_ublock_launch_args, update_ublock_user_filters
from app.utils.security import utc_now_iso, validate_https_url

SOURCE_DOMAINS = {
    "Google Flights": "google.com",
    "Skyscanner": "skyscanner.com",
    "KAYAK": "kayak.com",
    "Kiwi": "kiwi.com",
    "Expedia": "expedia.com",
}

DEFAULT_DELAY_MIN_S = 90.0
DEFAULT_DELAY_MAX_S = 180.0

CAPTCHA_PATTERNS = (
    re.compile(r"(?i)\bunusual traffic\b"),
    re.compile(r"(?i)\bverify (?:that )?you are (?:a )?human\b"),
    re.compile(r"(?i)\bare you a robot\b"),
    re.compile(r"(?i)\bshow us your human side\b"),
    re.compile(r"(?i)\bhuman or a bot\b"),
    re.compile(r"(?i)\byou have been blocked\b"),
    re.compile(r"(?i)\bbot or not\b"),
    re.compile(r"(?i)\bpardon our interruption\b"),
    re.compile(r"(?i)\bpress\s*&\s*hold\b"),
    re.compile(r"(?i)\bpress and hold\b"),
    re.compile(r"(?i)\bsecurity check\b"),
    re.compile(r"(?i)\bcaptcha\b"),
    re.compile(r"(?i)\baccess denied\b"),
    re.compile(r"(?i)\brobot check\b"),
    re.compile(r"(?i)\bpotvrďte,\s*že nejste robot\b"),
    re.compile(r"(?i)\bověřte,\s*že jste člověk\b"),
)

CONSENT_PATTERNS = (
    re.compile(r"(?i)\bbefore you continue to google\b"),
    re.compile(r"(?i)\bnež budete pokračovat na google\b"),
    re.compile(r"(?i)\bgoogle['’]a devam etmeden önce\b"),
    re.compile(r"(?i)\baccept all\b.*\breject all\b", re.DOTALL),
    re.compile(r"(?i)\bpřijmout vše\b.*\bodmítnout vše\b", re.DOTALL),
    re.compile(r"(?i)\bwe value your privacy\b"),
    re.compile(r"(?i)\bvážíme si vašeho soukromí\b"),
    re.compile(r"(?i)\bmanage your privacy\b"),
    re.compile(r"(?i)\bcookies on kiwi\b"),
    re.compile(r"(?i)\bsoubory cookie\b.*\bpřijmout\b", re.DOTALL),
    re.compile(r"(?i)\baccept all cookies\b"),
    re.compile(r"(?i)\bpřijmout všechny soubory cookie\b"),
    re.compile(r"(?i)\bcookie preferences\b"),
    re.compile(r"(?i)\bwe use cookies\b"),
    re.compile(r"(?i)\bmanage consent\b"),
)

GOOGLE_PRICE_RE = re.compile(
    r"\b(?:CZK|EUR|USD|GBP)\s*[0-9][0-9,.\s]{1,9}\b|\b[0-9][0-9\s]{1,9}\s*(?:Kč|€|£)\b|\$\s*[0-9][0-9,.\s]{1,9}\b"
)
SKY_CARD_RE = re.compile(r"(?i)(?:Možnost letu\s+\d+:|\bcelkem\s+[0-9][0-9\s.,\u00a0]*\s*(?:Kč|CZK|EUR|€))")
FLIGHT_SIGNAL_RE = re.compile(r"(?i)(?:\b\d{1,2}\s*(?:h|hr|hrs|hod)\b|\bnon[\s-]?stop\b|\bdirect\b|\bpřímý\b|\b\d\s*(?:stops?|přestup\w*)\b)")

ESTIMATED_MB_PER_BROWSER = 220
OS_HEADROOM_MB = 1200


def assess_parallel_capacity(requested_max: int = 3) -> dict[str, Any]:
    """Inspect local CPU & available RAM to determine safe concurrent tabs in 1 browser window."""
    cpu_count = os.cpu_count() or 2
    mem_total_mb: Optional[int] = None
    mem_available_mb: Optional[int] = None
    try:
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("MemTotal:"):
                    mem_total_mb = int(line.split()[1]) // 1024
                elif line.startswith("MemAvailable:"):
                    mem_available_mb = int(line.split()[1]) // 1024
    except Exception:
        pass

    if mem_available_mb is not None:
        headroom = max(0, mem_available_mb - OS_HEADROOM_MB)
        ram_workers = max(1, headroom // ESTIMATED_MB_PER_BROWSER)
    else:
        ram_workers = 3

    cpu_workers = 3 if cpu_count >= 2 else 1
    safe_workers = max(1, min(requested_max, ram_workers, cpu_workers))
    reason = (
        f"CPU={cpu_count} cores, MemAvailable={mem_available_mb} MiB (single-window multi-tab)"
        if mem_available_mb is not None
        else f"CPU={cpu_count} cores (MemAvailable unavailable)"
    )
    return {
        "cpu_count": cpu_count,
        "mem_total_mb": mem_total_mb,
        "mem_available_mb": mem_available_mb,
        "estimated_mb_per_browser": ESTIMATED_MB_PER_BROWSER,
        "recommended_max_workers": safe_workers,
        "can_run_parallel_3": safe_workers >= 3,
        "reason": reason,
    }


def is_playwright_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def _find_playwright_chromium_binary() -> Optional[str]:
    cache_dir = Path.home() / ".cache" / "ms-playwright"
    if cache_dir.is_dir():
        for pattern in ("chromium-*/chrome-linux*/chrome", "chromium_headless_shell-*/chrome-linux*/chrome"):
            matches = sorted(cache_dir.glob(pattern), reverse=True)
            for candidate in matches:
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    return str(candidate)
    return None


def detect_browser_binary() -> dict[str, Any]:
    """Locate the best Chromium-family browser binary (preferring branded system Chrome)."""
    candidates: list[tuple[str, tuple[str, ...], bool]] = [
        ("Google Chrome", ("google-chrome", "google-chrome-stable", "/usr/bin/google-chrome", "/opt/google/chrome/chrome"), True),
        ("Microsoft Edge", ("microsoft-edge", "microsoft-edge-stable", "/usr/bin/microsoft-edge"), True),
        ("Brave", ("brave-browser", "/usr/bin/brave-browser"), True),
        ("System Chromium", ("chromium", "chromium-browser", "/usr/bin/chromium", "/usr/bin/chromium-browser"), False),
    ]
    for label, names, is_branded in candidates:
        for name in names:
            resolved = name if name.startswith("/") else shutil.which(name)
            if resolved and Path(resolved).is_file() and os.access(resolved, os.X_OK):
                return {"name": label, "path": resolved, "is_branded": is_branded, "source": "system"}

    pw_bin = _find_playwright_chromium_binary()
    return {
        "name": "Playwright Chromium",
        "path": pw_bin,
        "is_branded": False,
        "source": "playwright",
    }


def detect_challenge_kind(
    visible_text: str,
    page_url: str = "",
    page_title: str = "",
    source: str = "",
) -> tuple[Optional[str], Optional[str]]:
    """Classify blocking page as ('captcha', reason), ('consent', reason), or (None, None)."""
    low_url = (page_url or "").lower()
    low_title = (page_title or "").lower()
    if "/sorry/" in low_url or "captcha" in low_url or "bot or not" in low_title:
        return (
            "captcha",
            "Verification / CAPTCHA page detected.",
        )
    if "consent.google." in low_url:
        return (
            "consent",
            "Google cookie consent page is open. Please accept/reject cookies once in the browser tab, then click 'Capture & Continue'.",
        )
    if "accounts.google." in low_url and (
        "signin/rejected" in low_url
        or "couldn't sign you in" in (visible_text or "").lower()
        or "browser or app may not be secure" in (visible_text or "").lower()
    ):
        return (
            "consent",
            "Google Sign-In was blocked inside the automated window. Do not sign in here — stop Auto-Run and use 'Browser Account & Login Assistant -> Google Flights', or return to Google Flights without signing in and click 'Capture & Continue'.",
        )

    sample = f"{page_title}\n{visible_text or ''}"[:8000]
    if not sample.strip():
        return (None, None)

    low_sample = sample.lower()
    has_loaded_flights = (
        "kg co2e" in low_sample
        or "možnost letu 1:" in low_sample
        or (bool(source) and has_partial_results(source, sample))
        or (len(GOOGLE_PRICE_RE.findall(sample)) >= 2 and bool(FLIGHT_SIGNAL_RE.search(sample)))
    )

    for pat in CAPTCHA_PATTERNS:
        m = pat.search(sample)
        if m:
            if has_loaded_flights:
                continue
            snippet = m.group(0).strip().replace("\n", " ")[:80]
            return ("captcha", f"CAPTCHA / verification detected ('{snippet}').")

    for pat in CONSENT_PATTERNS:
        m = pat.search(sample)
        if m:
            if has_loaded_flights:
                continue
            snippet = m.group(0).strip().replace("\n", " ")[:80]
            return (
                "consent",
                f"Cookie consent prompt detected ('{snippet}'). Accept/reject cookies in that tab, then click 'Capture & Continue' (or 'Skip Link').",
            )

    return (None, None)


def detect_human_action_needed(visible_text: str, page_url: str = "") -> Optional[str]:
    """Backwards-compatible helper returning a reason string for either CAPTCHA or consent."""
    _kind, reason = detect_challenge_kind(visible_text, page_url)
    return reason


def is_results_page_ready(source: str, visible_text: str) -> bool:
    """Return True when real user-visible flight results appear fully loaded."""
    if not visible_text:
        return False
    low = visible_text.lower()
    if source == "Google Flights":
        still_loading = ("loading results" in low or "načítání výsledků" in low) and len(GOOGLE_PRICE_RE.findall(visible_text)) < 3
        has_gf_markers = any(
            m in low
            for m in ("co2e", "kg co2", "departing flights", "top flights", "best flights", "odlety", "nejlepší lety", "další lety")
        )
        has_flight_cards = ("co2e" in low or "kg co2" in low) or bool(FLIGHT_SIGNAL_RE.search(visible_text))
        has_flights = has_gf_markers and has_flight_cards and bool(GOOGLE_PRICE_RE.search(visible_text))
        return has_flights and not still_loading
    if source == "Skyscanner":
        has_cards = bool(SKY_CARD_RE.search(visible_text))
        scan_m = re.search(r"(\d+)\s+z\s+(\d+)\s+poskytovatel", low)
        still_scanning = bool(scan_m and int(scan_m.group(1)) < int(scan_m.group(2)))
        return has_cards and not still_scanning
    if source in ("Kiwi", "Expedia", "KAYAK"):
        if source == "KAYAK" and re.search(r"\b(?:[0-9]{1,2})%\s*complete\b|\bcomplete\.\s*loading\b", low):
            return False
        return len(GOOGLE_PRICE_RE.findall(visible_text)) >= 2 and bool(FLIGHT_SIGNAL_RE.search(visible_text))
    return len(GOOGLE_PRICE_RE.findall(visible_text)) >= 2


def has_partial_results(source: str, visible_text: str) -> bool:
    """Return True if at least one offer is visible even if the page is still finalizing."""
    if not visible_text:
        return False
    low = visible_text.lower()
    if source == "Google Flights":
        has_gf_markers = any(
            m in low
            for m in ("co2e", "kg co2", "departing flights", "top flights", "best flights", "odlety", "nejlepší lety", "další lety")
        )
        has_flight_cards = ("co2e" in low or "kg co2" in low) or bool(FLIGHT_SIGNAL_RE.search(visible_text))
        return has_gf_markers and has_flight_cards and bool(GOOGLE_PRICE_RE.search(visible_text))
    if source == "Skyscanner":
        return bool(SKY_CARD_RE.search(visible_text))
    if source in ("Kiwi", "Expedia", "KAYAK"):
        if source == "KAYAK" and re.search(r"\b(?:[0-9]{1,2})%\s*complete\b|\bcomplete\.\s*loading\b", low):
            return False
        return bool(GOOGLE_PRICE_RE.search(visible_text)) and bool(FLIGHT_SIGNAL_RE.search(visible_text))
    return bool(GOOGLE_PRICE_RE.search(visible_text))


@dataclass
class AutoRunLinkTask:
    link_id: str
    search_id: str
    source: str
    origin: str
    destination: str
    departure_date: str
    return_date: str
    passenger_signature: str
    url: str
    batch_label: str = ""
    run_id: Optional[str] = None


@dataclass
class AutoRunState:
    state: str = "IDLE"  # IDLE|STARTING|LOADING|WAITING_FOR_HUMAN|CAPTURING|COMPLETED|STOPPED|STOPPED_CAPTCHA|FAILED
    active: bool = False
    playwright_available: bool = False
    search_id: Optional[str] = None
    run_id: Optional[str] = None
    batch_label: str = ""
    auto_skip_captcha: bool = True
    stop_on_captcha: bool = True
    total_links: int = 0
    current_index: int = 0  # 1-based while running
    current_link: Optional[dict[str, Any]] = None
    completed_links: int = 0
    skipped_links: int = 0
    captcha_skipped_links: int = 0
    failed_links: int = 0
    total_offers_imported: int = 0
    total_needs_review: int = 0
    message: str = "Ready. Click 'Auto-Run All Pending Links' to process every batch automatically."
    human_reason: Optional[str] = None
    alert_kind: Optional[str] = None
    blocked_source: Optional[str] = None
    started_at: Optional[str] = None
    updated_at: Optional[str] = None
    finished_at: Optional[str] = None
    parallel_workers: int = 1
    delay_min_s: float = DEFAULT_DELAY_MIN_S
    delay_max_s: float = DEFAULT_DELAY_MAX_S
    results: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "active": self.active,
            "playwright_available": self.playwright_available,
            "search_id": self.search_id,
            "run_id": self.run_id,
            "batch_label": self.batch_label,
            "auto_skip_captcha": self.auto_skip_captcha,
            "stop_on_captcha": self.stop_on_captcha,
            "total_links": self.total_links,
            "current_index": self.current_index,
            "current_link": self.current_link,
            "completed_links": self.completed_links,
            "skipped_links": self.skipped_links,
            "captcha_skipped_links": self.captcha_skipped_links,
            "failed_links": self.failed_links,
            "total_offers_imported": self.total_offers_imported,
            "total_needs_review": self.total_needs_review,
            "message": self.message,
            "human_reason": self.human_reason,
            "alert_kind": self.alert_kind,
            "blocked_source": self.blocked_source,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
            "finished_at": self.finished_at,
            "parallel_workers": self.parallel_workers,
            "delay_min_s": self.delay_min_s,
            "delay_max_s": self.delay_max_s,
            "results": self.results[-60:],
        }


class AutoRunner:
    """Thread-safe human-paced visible-browser runner across all batches."""

    def __init__(
        self,
        profile_dir: Path,
        import_callback: Callable[[AutoRunLinkTask, str], dict[str, Any]],
        mark_researched_callback: Callable[[str], None],
        log_info: Optional[Callable[[str], None]] = None,
        log_error: Optional[Callable[[str], None]] = None,
        session_factory: Optional[Callable[[Path], Any]] = None,
        ready_timeout_s: float = 45.0,
        auto_skip_captcha: bool = True,
        stop_on_captcha: bool = True,
        delay_min_s: float = DEFAULT_DELAY_MIN_S,
        delay_max_s: float = DEFAULT_DELAY_MAX_S,
    ) -> None:
        self.profile_dir = profile_dir
        self.import_callback = import_callback
        self.mark_researched_callback = mark_researched_callback
        self.log_info = log_info or (lambda m: None)
        self.log_error = log_error or (lambda m: None)
        self.session_factory = session_factory
        self.ready_timeout_s = ready_timeout_s
        self.default_auto_skip_captcha = auto_skip_captcha
        self.default_stop_on_captcha = stop_on_captcha
        self.delay_min_s = max(0.0, float(delay_min_s))
        self.delay_max_s = max(self.delay_min_s, float(delay_max_s))

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._human_action_event = threading.Event()
        self._human_action: str = ""  # "resume" | "skip" | "skip_provider" | "stop"
        self._pause_seq: int = 0
        self._thread: Optional[threading.Thread] = None
        self._status = AutoRunState(
            playwright_available=is_playwright_available(),
            auto_skip_captcha=auto_skip_captcha,
            stop_on_captcha=stop_on_captcha,
        )

        self._login_proc: Optional[subprocess.Popen[bytes]] = None
        self._login_url: str = ""
        self._login_lock = threading.Lock()
        self._import_lock = threading.Lock()

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            self._status.playwright_available = is_playwright_available() if self.session_factory is None else True
            return self._status.to_dict()

    def _update(self, **kwargs: Any) -> None:
        with self._lock:
            for k, v in kwargs.items():
                setattr(self._status, k, v)
            self._status.updated_at = utc_now_iso()

    def _enter_human_pause(
        self,
        *,
        state: str,
        blocked_source: Optional[str],
        human_reason: str,
        alert_kind: str,
        message: str,
        current_link: Optional[dict[str, Any]] = None,
    ) -> int:
        with self._lock:
            self._pause_seq += 1
            self._human_action_event.clear()
            self._human_action = ""
            if current_link is not None:
                self._status.current_link = current_link
            self._status.state = state
            self._status.blocked_source = blocked_source
            self._status.human_reason = human_reason
            self._status.alert_kind = alert_kind
            self._status.message = message
            self._status.updated_at = utc_now_iso()
            return self._pause_seq

    def _exit_human_pause(self, message: str = "") -> None:
        with self._lock:
            self._status.blocked_source = None
            self._status.human_reason = None
            self._status.alert_kind = None
            if self._status.active and not self._stop_event.is_set():
                self._status.state = "LOADING"
                if message:
                    self._status.message = message
            self._status.updated_at = utc_now_iso()

    def _append_result(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self._status.results.append(entry)
            self._status.updated_at = utc_now_iso()

    def start(
        self,
        tasks: list[AutoRunLinkTask],
        search_id: str,
        batch_label: str = "",
        auto_skip_captcha: Optional[bool] = None,
        stop_on_captcha: Optional[bool] = None,
        delay_min_s: Optional[float] = None,
        delay_max_s: Optional[float] = None,
    ) -> dict[str, Any]:
        if not tasks:
            raise ValueError("No valid https:// links available to run.")
        if self.session_factory is None and not is_playwright_available():
            raise RuntimeError(
                "Playwright is not installed yet. Run ./kurulum.sh (or: .venv/bin/pip install playwright && .venv/bin/python -m playwright install chromium)."
            )

        if self.session_factory is None:
            # Close login browser if open so cookies flush cleanly and profile locks release
            self.close_login_browser()

        skip_cap = self.default_auto_skip_captcha if auto_skip_captcha is None else bool(auto_skip_captcha)
        stop_cap = self.default_stop_on_captcha if stop_on_captcha is None else bool(stop_on_captcha)
        eff_min = self.delay_min_s if delay_min_s is None else max(0.0, float(delay_min_s))
        eff_max = max(eff_min, self.delay_max_s if delay_max_s is None else float(delay_max_s))

        with self._lock:
            if self._status.active:
                raise RuntimeError("An assisted browser run is already active. Wait or click Stop first.")
            self._stop_event.clear()
            self._human_action_event.clear()
            self._human_action = ""
            self._pause_seq = 0
            now = utc_now_iso()
            run_id = f"run_{uuid.uuid4().hex[:12]}"
            for task in tasks:
                task.run_id = run_id
            self._status = AutoRunState(
                state="STARTING",
                active=True,
                playwright_available=True,
                search_id=search_id,
                run_id=run_id,
                batch_label=batch_label or f"{len(tasks)} link(s)",
                auto_skip_captcha=skip_cap,
                stop_on_captcha=stop_cap,
                total_links=len(tasks),
                current_index=0,
                delay_min_s=eff_min,
                delay_max_s=eff_max,
                message=f"Launching visible browser(s) with slow per-site pacing ({int(eff_min)}–{int(eff_max)}s)…",
                started_at=now,
                updated_at=now,
            )

        self._thread = threading.Thread(
            target=self._run_worker,
            args=(tasks, skip_cap, stop_cap, eff_min, eff_max),
            daemon=True,
            name="flight-scout-playwright",
        )
        self._thread.start()
        return self.get_status()

    def resume_capture(self) -> dict[str, Any]:
        with self._lock:
            if self._status.state not in ("WAITING_FOR_HUMAN", "STOPPED_CAPTCHA") or not self._status.active:
                return self._status.to_dict()
            self._human_action = "resume"
            self._human_action_event.set()
            src = (self._status.current_link or {}).get("source") or self._status.blocked_source or "page"
            self._status.state = "LOADING"
            self._status.blocked_source = None
            self._status.human_reason = None
            self._status.alert_kind = None
            self._status.message = f"Resuming and capturing results from {src}…"
            self._status.updated_at = utc_now_iso()
        return self.get_status()

    def skip_current(self) -> dict[str, Any]:
        with self._lock:
            if not self._status.active:
                return self._status.to_dict()
            self._human_action = "skip"
            self._human_action_event.set()
            src = (self._status.current_link or {}).get("source") or "link"
            if self._status.state in ("WAITING_FOR_HUMAN", "STOPPED_CAPTCHA"):
                self._status.state = "LOADING"
            self._status.blocked_source = None
            self._status.human_reason = None
            self._status.alert_kind = None
            self._status.message = f"Skipping current {src} link…"
            self._status.updated_at = utc_now_iso()
        return self.get_status()

    def skip_provider(self) -> dict[str, Any]:
        with self._lock:
            if not self._status.active:
                return self._status.to_dict()
            prov = self._status.blocked_source or (self._status.current_link or {}).get("source") or "provider"
            self._human_action = "skip_provider"
            self._human_action_event.set()
            if self._status.state in ("WAITING_FOR_HUMAN", "STOPPED_CAPTCHA"):
                self._status.state = "LOADING"
            self._status.blocked_source = None
            self._status.human_reason = None
            self._status.alert_kind = None
            self._status.message = f"Skipping {prov} and continuing remaining providers…"
            self._status.updated_at = utc_now_iso()
        return self.get_status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_event.set()
            self._human_action = "stop"
            self._human_action_event.set()
            self._status.blocked_source = None
            self._status.human_reason = None
            self._status.alert_kind = None
            self._status.message = "Stopping visible browser cleanly…"
            self._status.updated_at = utc_now_iso()
        return self.get_status()

    def _wait_with_stop(self, seconds: float) -> bool:
        """Sleep up to `seconds`, returning True if stop requested."""
        return self._stop_event.wait(timeout=max(0.0, seconds))

    def _default_open_browser(self, profile_dir: Path):
        """Launch plain, visible Playwright Chromium/Chrome (NO stealth, NO proxies, NO bypass)."""
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

        profile_dir.mkdir(parents=True, exist_ok=True)
        try:
            profile_dir.chmod(0o700)
        except OSError:
            pass
        browser_info = detect_browser_binary()
        ublock_args = get_ublock_launch_args()
        launch_kwargs: dict[str, Any] = {
            "user_data_dir": str(profile_dir),
            "headless": False,
            "viewport": {"width": 1280, "height": 900},
            "args": ["--no-default-browser-check", *ublock_args],
            # Allow Linux OS keyring decryption so cookies saved in Login Assistant work here too
            "ignore_default_args": ["--password-store=basic"],
        }
        if browser_info.get("source") == "system" and browser_info.get("path"):
            launch_kwargs["executable_path"] = browser_info["path"]
        pw = sync_playwright().start()
        context = pw.chromium.launch_persistent_context(**launch_kwargs)
        page = context.pages[0] if context.pages else context.new_page()
        page.set_default_timeout(30000)
        return pw, context, page

    def _safe_read_page(self, page: Any) -> tuple[str, str, str]:
        try:
            closed_fn = getattr(page, "is_closed", None)
            if callable(closed_fn) and closed_fn():
                return "__CLOSED__", "", ""
        except Exception:
            pass
        try:
            url = str(page.url or "")
        except Exception as exc:
            if "closed" in str(exc).lower():
                return "__CLOSED__", "", ""
            url = ""
        title = ""
        try:
            title_fn = getattr(page, "title", None)
            if callable(title_fn):
                title = str(title_fn() or "").strip()
        except Exception as exc:
            if "closed" in str(exc).lower():
                return "__CLOSED__", "", ""
            title = ""
        try:
            text = str(page.evaluate("() => document.body ? document.body.innerText : ''") or "")
        except Exception as exc:
            if "closed" in str(exc).lower():
                return "__CLOSED__", "", ""
            text = ""
        return url, text, title

    def _seed_worker_profile(self, worker_profile: Path) -> None:
        """Copy saved login session/cookies from main profile_dir into worker_profile (excluding lock/cache files)."""
        worker_profile.mkdir(parents=True, exist_ok=True)
        try:
            worker_profile.chmod(0o700)
        except OSError:
            pass
        if not self.profile_dir.exists() or worker_profile == self.profile_dir:
            return
        skip_names = {
            "SingletonLock", "SingletonSocket", "SingletonCookie", "lockfile",
            "Cache", "Code Cache", "GPUCache", "GrShaderCache", "ShaderCache", "Crashpad",
        }
        for name in ("Local State",):
            src_f = self.profile_dir / name
            if src_f.is_file():
                try:
                    shutil.copy2(src_f, worker_profile / name)
                except OSError:
                    pass
        src_def = self.profile_dir / "Default"
        dst_def = worker_profile / "Default"
        if src_def.is_dir():
            dst_def.mkdir(parents=True, exist_ok=True)
            for item in src_def.iterdir():
                if item.name in skip_names or item.name.endswith(".lock"):
                    continue
                dst_item = dst_def / item.name
                try:
                    if item.is_dir():
                        shutil.copytree(item, dst_item, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.lock", "LOCK"))
                    elif item.is_file() and item.stat().st_size <= 20 * 1024 * 1024:
                        shutil.copy2(item, dst_item)
                except OSError:
                    pass

    def _run_worker(
        self,
        tasks: list[AutoRunLinkTask],
        auto_skip_captcha: bool,
        stop_on_captcha: bool,
        delay_min_s: float,
        delay_max_s: float,
    ) -> None:
        if self.session_factory is None:
            try:
                asyncio.run(self._run_async_browser_pool(tasks, auto_skip_captcha, stop_on_captcha, delay_min_s, delay_max_s))
            except Exception as exc:
                self.log_error(f"AutoRunner fatal error: {type(exc).__name__}: {exc}")
                with self._lock:
                    self._status.state = "FAILED"
                    self._status.active = False
                    self._status.blocked_source = None
                    self._status.human_reason = None
                    self._status.alert_kind = "failed"
                    self._status.finished_at = utc_now_iso()
                    self._status.updated_at = self._status.finished_at
                    self._status.message = f"Browser runner failed: {type(exc).__name__}: {exc}"
            return

        # Synchronous injected mock path (used by unit tests)
        self._run_sync_mock_worker(tasks, auto_skip_captcha, stop_on_captcha, delay_min_s, delay_max_s)

    async def _async_safe_read_page(self, page: Any) -> tuple[str, str, str]:
        try:
            closed_fn = getattr(page, "is_closed", None)
            if callable(closed_fn) and closed_fn():
                return "__CLOSED__", "", ""
        except Exception:
            pass
        try:
            url = str(page.url or "")
        except Exception:
            url = ""
        title = ""
        try:
            title = str(await page.title() or "").strip()
        except Exception as exc:
            if "closed" in str(exc).lower():
                return "__CLOSED__", "", ""
            title = ""
        try:
            text = str(await page.evaluate("() => document.body ? document.body.innerText : ''") or "")
        except Exception as exc:
            if "closed" in str(exc).lower():
                return "__CLOSED__", "", ""
            text = ""
        return url, text, title

    async def _async_wait_with_stop(self, seconds: float, pause_gate: Optional[asyncio.Event] = None) -> bool:
        deadline = time.monotonic() + max(0.0, seconds)
        while not self._stop_event.is_set():
            if pause_gate is not None and not pause_gate.is_set():
                await asyncio.sleep(0.25)
                continue
            rem = deadline - time.monotonic()
            if rem <= 0:
                return False
            await asyncio.sleep(min(0.25, rem))
        return True

    async def _run_async_browser_pool(
        self,
        tasks: list[AutoRunLinkTask],
        auto_skip_captcha: bool,
        stop_on_captcha: bool,
        delay_min_s: float,
        delay_max_s: float,
    ) -> None:
        from playwright.async_api import async_playwright  # type: ignore[import-not-found]

        capacity = assess_parallel_capacity(requested_max=3)
        distinct_sources = len({t.source for t in tasks})
        max_tabs = min(3, distinct_sources, capacity["recommended_max_workers"]) if distinct_sources >= 2 else 1

        self.log_info(
            f"Starting 1 browser window with {max_tabs} separate tab(s) (sources={distinct_sources}, "
            f"delay={delay_min_s:.0f}-{delay_max_s:.0f}s/site, stop_on_captcha={stop_on_captcha}, capacity={capacity['reason']}) for {len(tasks)} link(s)."
        )
        with self._lock:
            self._status.parallel_workers = max_tabs

        self.profile_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.profile_dir.chmod(0o700)
        except OSError:
            pass

        browser_info = detect_browser_binary()
        ublock_args = get_ublock_launch_args()
        launch_kwargs: dict[str, Any] = {
            "user_data_dir": str(self.profile_dir),
            "headless": False,
            "viewport": {"width": 1280, "height": 900},
            "args": ["--no-default-browser-check", *ublock_args],
            # Allow Linux OS keyring decryption so cookies saved in Login Assistant work here too
            "ignore_default_args": ["--password-store=basic"],
        }
        if browser_info.get("source") == "system" and browser_info.get("path"):
            launch_kwargs["executable_path"] = browser_info["path"]

        pending: list[AutoRunLinkTask] = list(tasks)
        busy_sources: set[str] = set()
        active_tabs: dict[int, str] = {}
        provider_next_allowed: dict[str, float] = {}
        provider_blocked: set[str] = set()
        captcha_halt: dict[str, str] = {}
        sched_lock = asyncio.Lock()
        human_gate_lock = asyncio.Lock()
        pause_gate = asyncio.Event()
        pause_gate.set()

        def _refresh_status() -> None:
            with self._lock:
                if self._stop_event.is_set() or not self._status.active:
                    return
                if self._status.state in ("WAITING_FOR_HUMAN", "STOPPED_CAPTCHA", "COMPLETED", "STOPPED", "FAILED"):
                    return
                if active_tabs:
                    self._status.state = "LOADING"
                    self._status.blocked_source = None
                    done = (
                        self._status.completed_links
                        + self._status.skipped_links
                        + self._status.failed_links
                    )
                    running_desc = ", ".join(active_tabs.values())
                    self._status.current_index = min(len(tasks), done + len(active_tabs))
                    prefix = f"{len(active_tabs)}/{max_tabs} tab(s) active: " if max_tabs > 1 else ""
                    self._status.message = f"{prefix}{running_desc} ({done}/{len(tasks)} done)…"
                    self._status.updated_at = utc_now_iso()

        async def _claim_next_task(tab_idx: int) -> tuple[Optional[AutoRunLinkTask], float]:
            """Return (task, wait_seconds) respecting per-provider serialization and cooldown."""
            async with sched_lock:
                if not pending:
                    return None, 0.0
                now = time.monotonic()
                # Check if any pending task is for a blocked source -> immediately settle those
                for i, t in enumerate(pending):
                    if t.source in provider_blocked:
                        return pending.pop(i), 0.0
                # Pick first task whose source is free and not cooling down
                soonest_wait: Optional[float] = None
                for i, t in enumerate(pending):
                    if t.source in busy_sources:
                        continue
                    rem = provider_next_allowed.get(t.source, 0.0) - now
                    if rem <= 0:
                        busy_sources.add(t.source)
                        return pending.pop(i), 0.0
                    if soonest_wait is None or rem < soonest_wait:
                        soonest_wait = rem
                return None, soonest_wait if soonest_wait is not None else 0.5

        pw = None
        context = None
        try:
            pw = await async_playwright().start()
            context = await pw.chromium.launch_persistent_context(**launch_kwargs)
            pages = [context.pages[0] if context.pages else await context.new_page()]
            while len(pages) < max_tabs:
                pages.append(await context.new_page())
            for p in pages:
                p.set_default_timeout(30000)

            async def _tab_worker(tab_idx: int, page: Any) -> None:
                # Stagger initial tab launches cleanly
                if max_tabs > 1 and tab_idx > 0 and delay_max_s > 0:
                    if await self._async_wait_with_stop(tab_idx * random.uniform(2.0, 4.0), pause_gate=pause_gate):
                        return

                while not self._stop_event.is_set():
                    while not pause_gate.is_set() and not self._stop_event.is_set():
                        await asyncio.sleep(0.25)
                    if self._stop_event.is_set():
                        return

                    task, wait_s = await _claim_next_task(tab_idx)
                    if task is None:
                        async with sched_lock:
                            done_all = len(pending) == 0
                        if done_all:
                            return
                        if wait_s > 0:
                            with self._lock:
                                if not active_tabs and self._status.state not in ("WAITING_FOR_HUMAN", "STOPPED_CAPTCHA"):
                                    self._status.state = "LOADING"
                                    self._status.message = f"Human pace cooldown: waiting {int(wait_s) + 1}s before next site request…"
                                    self._status.updated_at = utc_now_iso()
                            if await self._async_wait_with_stop(min(1.0, wait_s), pause_gate=pause_gate):
                                return
                        else:
                            await asyncio.sleep(0.3)
                        continue

                    if task.source in provider_blocked:
                        with self._lock:
                            self._status.skipped_links += 1
                            self._status.captcha_skipped_links += 1
                        self._append_result({
                            "link_id": task.link_id,
                            "source": task.source,
                            "route": f"{task.origin} → {task.destination}",
                            "dates": f"{task.departure_date} – {task.return_date}",
                            "status": "AUTO_SKIPPED_COOLDOWN",
                            "offers_parsed": 0,
                            "reason": f"{task.source} skipped/blocked earlier in this run — skipping remaining {task.source} links.",
                        })
                        continue

                    safe_url = validate_https_url(task.url)
                    if not safe_url:
                        async with sched_lock:
                            busy_sources.discard(task.source)
                        with self._lock:
                            self._status.failed_links += 1
                        self._append_result({
                            "link_id": task.link_id,
                            "source": task.source,
                            "route": f"{task.origin} → {task.destination}",
                            "dates": f"{task.departure_date} – {task.return_date}",
                            "status": "FAILED",
                            "offers_parsed": 0,
                            "reason": "Blocked non-HTTPS URL",
                        })
                        continue

                    try:
                        with self._lock:
                            active_tabs[tab_idx] = f"Tab {tab_idx + 1}: {task.source} ({task.origin}→{task.destination} {task.departure_date})"
                            self._status.current_link = {
                                "link_id": task.link_id,
                                "source": task.source,
                                "batch_label": task.batch_label,
                                "route": f"{task.origin} → {task.destination}",
                                "dates": f"{task.departure_date} – {task.return_date}",
                            }
                        _refresh_status()

                        try:
                            await page.goto(safe_url, wait_until="domcontentloaded", timeout=35000)
                        except Exception as exc:
                            self.log_error(f"Navigation failed for {task.link_id}: {type(exc).__name__}")
                            with self._lock:
                                self._status.failed_links += 1
                            self._append_result({
                                "link_id": task.link_id,
                                "source": task.source,
                                "route": f"{task.origin} → {task.destination}",
                                "dates": f"{task.departure_date} – {task.return_date}",
                                "status": "FAILED",
                                "offers_parsed": 0,
                                "reason": f"Navigation error ({type(exc).__name__})",
                            })
                            continue

                        if delay_max_s >= 5.0 and await self._async_wait_with_stop(random.uniform(2.0, 4.0), pause_gate=pause_gate):
                            return

                        deadline = time.monotonic() + self.ready_timeout_s
                        captured_text: Optional[str] = None
                        skipped_status: Optional[str] = None
                        skipped_reason: str = ""

                        while not self._stop_event.is_set():
                            while not pause_gate.is_set() and not self._stop_event.is_set():
                                await asyncio.sleep(0.25)
                            if self._stop_event.is_set():
                                return

                            if self._human_action_event.is_set() and self._human_action in ("skip", "skip_provider"):
                                with self._lock:
                                    cur_id = (self._status.current_link or {}).get("link_id")
                                    if self._human_action_event.is_set() and self._human_action in ("skip", "skip_provider") and (
                                        cur_id == task.link_id or max_tabs == 1 or self._human_action == "skip_provider"
                                    ):
                                        act_now = self._human_action
                                        self._human_action_event.clear()
                                        self._human_action = ""
                                    else:
                                        act_now = ""
                                if act_now == "skip_provider":
                                    provider_blocked.add(task.source)
                                    skipped_status = "AUTO_SKIPPED_CAPTCHA"
                                    skipped_reason = f"Skipped {task.source} & continuing remaining providers."
                                    self._exit_human_pause(f"Skipped {task.source} — continuing remaining providers…")
                                    break
                                if act_now == "skip":
                                    skipped_status = "SKIPPED"
                                    skipped_reason = "Skipped by user"
                                    self._exit_human_pause(f"Skipped {task.source} link…")
                                    break

                            cur_url, cur_text, cur_title = await self._async_safe_read_page(page)
                            if cur_url == "__CLOSED__":
                                skipped_status = "FAILED"
                                skipped_reason = "Chrome tab/window closed — completed links are already saved. Click 'Auto-Run All Pending Links' to resume remaining links."
                                break

                            kind, reason = detect_challenge_kind(cur_text, cur_url, cur_title, task.source)
                            if kind == "captcha" and stop_on_captcha:
                                cap_reason = reason or "CAPTCHA / bot verification detected."
                                async with human_gate_lock:
                                    if self._stop_event.is_set():
                                        return
                                    cur_url, cur_text, cur_title = await self._async_safe_read_page(page)
                                    if cur_url == "__CLOSED__":
                                        skipped_status = "FAILED"
                                        skipped_reason = "Chrome tab/window closed — completed links are already saved. Click 'Auto-Run All Pending Links' to resume remaining links."
                                        break
                                    kind, reason = detect_challenge_kind(cur_text, cur_url, cur_title, task.source)
                                    if kind == "captcha":
                                        cap_reason = reason or cap_reason
                                        pause_gate.clear()
                                        try:
                                            try:
                                                await page.bring_to_front()
                                            except Exception:
                                                pass
                                            link_info = {
                                                "link_id": task.link_id,
                                                "source": task.source,
                                                "batch_label": task.batch_label,
                                                "route": f"{task.origin} → {task.destination}",
                                                "dates": f"{task.departure_date} – {task.return_date}",
                                            }
                                            self._enter_human_pause(
                                                state="STOPPED_CAPTCHA",
                                                blocked_source=task.source,
                                                human_reason=f"[Tab {tab_idx + 1} — {task.source}] {cap_reason}",
                                                alert_kind="captcha",
                                                message=(
                                                    f"PAUSED on CAPTCHA — {task.source} (Tab {tab_idx + 1}). Chrome stays open: "
                                                    f"solve CAPTCHA and click 'I Solved CAPTCHA — Continue', or click 'Skip {task.source} & Continue Others'."
                                                ),
                                                current_link=link_info,
                                            )
                                            while not self._stop_event.is_set() and not self._human_action_event.is_set():
                                                await asyncio.sleep(0.25)
                                            with self._lock:
                                                action = self._human_action
                                                self._human_action_event.clear()
                                                self._human_action = ""
                                            if self._stop_event.is_set() or action == "stop":
                                                with self._lock:
                                                    if "reason" not in captcha_halt:
                                                        captcha_halt["source"] = task.source
                                                        captcha_halt["tab"] = str(tab_idx + 1)
                                                        captcha_halt["reason"] = cap_reason
                                                    self._status.skipped_links += 1
                                                    self._status.captcha_skipped_links += 1
                                                self._append_result({
                                                    "link_id": task.link_id,
                                                    "source": task.source,
                                                    "route": f"{task.origin} → {task.destination}",
                                                    "dates": f"{task.departure_date} – {task.return_date}",
                                                    "status": "CAPTCHA_STOPPED",
                                                    "offers_parsed": 0,
                                                    "reason": f"{cap_reason} Auto-Run stopped.",
                                                })
                                                self._stop_event.set()
                                                return
                                            if action == "skip_provider":
                                                provider_blocked.add(task.source)
                                                skipped_status = "AUTO_SKIPPED_CAPTCHA"
                                                skipped_reason = f"{cap_reason} Skipped {task.source} & continuing remaining providers."
                                                self._exit_human_pause(f"Skipped {task.source} — continuing remaining providers…")
                                                break
                                            if action == "skip":
                                                skipped_status = "SKIPPED"
                                                skipped_reason = "Skipped by user"
                                                self._exit_human_pause(f"Skipped {task.source} link…")
                                                break
                                            self._exit_human_pause(f"Checking {task.source} (Tab {tab_idx + 1}) after CAPTCHA action…")
                                            _, after_text, _ = await self._async_safe_read_page(page)
                                            if has_partial_results(task.source, after_text):
                                                captured_text = after_text
                                                break
                                            deadline = time.monotonic() + 25.0
                                            continue
                                        finally:
                                            pause_gate.set()

                            if kind == "captcha" and auto_skip_captcha:
                                skipped_status = "AUTO_SKIPPED_CAPTCHA"
                                skipped_reason = reason or "CAPTCHA / block detected — auto-skipped"
                                provider_blocked.add(task.source)
                                break

                            if kind == "consent" or (kind == "captcha" and not auto_skip_captcha):
                                async with human_gate_lock:
                                    if self._stop_event.is_set():
                                        return
                                    # Re-check after acquiring human lock in case user already solved cookies
                                    cur_url, cur_text, cur_title = await self._async_safe_read_page(page)
                                    if cur_url == "__CLOSED__":
                                        skipped_status = "FAILED"
                                        skipped_reason = "Chrome tab/window closed — completed links are already saved. Click 'Auto-Run All Pending Links' to resume remaining links."
                                        break
                                    kind, reason = detect_challenge_kind(cur_text, cur_url, cur_title, task.source)
                                    if kind is not None and reason:
                                        pause_gate.clear()
                                        try:
                                            try:
                                                await page.bring_to_front()
                                            except Exception:
                                                pass
                                            link_info = {
                                                "link_id": task.link_id,
                                                "source": task.source,
                                                "batch_label": task.batch_label,
                                                "route": f"{task.origin} → {task.destination}",
                                                "dates": f"{task.departure_date} – {task.return_date}",
                                            }
                                            self._enter_human_pause(
                                                state="WAITING_FOR_HUMAN",
                                                blocked_source=None,
                                                human_reason=f"[Tab {tab_idx + 1} — {task.source}] {reason}",
                                                alert_kind="consent",
                                                message=(
                                                    f"Paused — {task.source} (Tab {tab_idx + 1}) needs cookie consent or action. "
                                                    "Complete it in that tab, then click 'Capture & Continue' (or 'Skip Link')."
                                                ),
                                                current_link=link_info,
                                            )
                                            while not self._stop_event.is_set() and not self._human_action_event.is_set():
                                                await asyncio.sleep(0.25)
                                            if self._stop_event.is_set():
                                                return
                                            with self._lock:
                                                action = self._human_action
                                                self._human_action_event.clear()
                                                self._human_action = ""
                                            if action == "stop":
                                                self._stop_event.set()
                                                return
                                            if action == "skip_provider":
                                                provider_blocked.add(task.source)
                                                skipped_status = "AUTO_SKIPPED_CAPTCHA"
                                                skipped_reason = f"Skipped {task.source} & continuing remaining providers."
                                                self._exit_human_pause(f"Skipped {task.source} — continuing remaining providers…")
                                                break
                                            if action == "skip":
                                                skipped_status = "SKIPPED"
                                                skipped_reason = "Skipped by user"
                                                self._exit_human_pause(f"Skipped {task.source} link…")
                                                break
                                            self._exit_human_pause(f"Checking {task.source} (Tab {tab_idx + 1}) after your action…")
                                            _, after_text, _ = await self._async_safe_read_page(page)
                                            if has_partial_results(task.source, after_text):
                                                captured_text = after_text
                                                break
                                            deadline = time.monotonic() + 20.0
                                            continue
                                        finally:
                                            pause_gate.set()

                            if is_results_page_ready(task.source, cur_text):
                                if await self._async_wait_with_stop(1.5, pause_gate=pause_gate):
                                    return
                                _, captured_text, _ = await self._async_safe_read_page(page)
                                break

                            if time.monotonic() >= deadline:
                                if has_partial_results(task.source, cur_text):
                                    captured_text = cur_text
                                    break
                                # If a cookie/privacy modal is visible even without matching exact phrase, pause for human
                                low_t = cur_text.lower()
                                has_cookie_hint = any(k in low_t for k in ("cookie", "consent", "privacy", "soukrom", "číst dál"))
                                if has_cookie_hint or not auto_skip_captcha:
                                    async with human_gate_lock:
                                        if self._stop_event.is_set():
                                            return
                                        cur_url, cur_text, cur_title = await self._async_safe_read_page(page)
                                        if cur_url == "__CLOSED__":
                                            skipped_status = "FAILED"
                                            skipped_reason = "Chrome tab/window closed — completed links are already saved. Click 'Auto-Run All Pending Links' to resume remaining links."
                                            break
                                        if is_results_page_ready(task.source, cur_text) or has_partial_results(task.source, cur_text):
                                            captured_text = cur_text
                                            break
                                        pause_gate.clear()
                                        try:
                                            try:
                                                await page.bring_to_front()
                                            except Exception:
                                                pass
                                            link_info = {
                                                "link_id": task.link_id,
                                                "source": task.source,
                                                "batch_label": task.batch_label,
                                                "route": f"{task.origin} → {task.destination}",
                                                "dates": f"{task.departure_date} – {task.return_date}",
                                            }
                                            self._enter_human_pause(
                                                state="WAITING_FOR_HUMAN",
                                                blocked_source=None,
                                                human_reason=(
                                                    f"[Tab {tab_idx + 1} — {task.source}] Results have not loaded yet (possibly waiting on cookie consent or page load). "
                                                    "Check that tab, accept cookies if shown, then click 'Capture & Continue' (or 'Skip Link')."
                                                ),
                                                alert_kind="consent",
                                                message=f"Waiting for your action in {task.source} (Tab {tab_idx + 1})…",
                                                current_link=link_info,
                                            )
                                            while not self._stop_event.is_set() and not self._human_action_event.is_set():
                                                await asyncio.sleep(0.25)
                                            if self._stop_event.is_set():
                                                return
                                            with self._lock:
                                                action = self._human_action
                                                self._human_action_event.clear()
                                                self._human_action = ""
                                            if action == "stop":
                                                self._stop_event.set()
                                                return
                                            if action == "skip_provider":
                                                provider_blocked.add(task.source)
                                                skipped_status = "AUTO_SKIPPED_CAPTCHA"
                                                skipped_reason = f"Skipped {task.source} & continuing remaining providers."
                                                self._exit_human_pause(f"Skipped {task.source} — continuing remaining providers…")
                                                break
                                            if action == "skip":
                                                skipped_status = "SKIPPED"
                                                skipped_reason = "Skipped by user"
                                                self._exit_human_pause(f"Skipped {task.source} link…")
                                                break
                                            self._exit_human_pause(f"Capturing {task.source} (Tab {tab_idx + 1})…")
                                            after_url, after_text, _ = await self._async_safe_read_page(page)
                                            if after_url == "__CLOSED__":
                                                skipped_status = "FAILED"
                                                skipped_reason = "Chrome tab/window closed — completed links are already saved. Click 'Auto-Run All Pending Links' to resume remaining links."
                                                break
                                            captured_text = after_text
                                            break
                                        finally:
                                            pause_gate.set()
                                snippet = " ".join((cur_text or "").split())[:90]
                                diag = f" (title: '{cur_title}')" if cur_title else (f" (text: '{snippet}')" if snippet else "")
                                skipped_status = "AUTO_SKIPPED_TIMEOUT"
                                skipped_reason = f"No flight results loaded before timeout{diag} — auto-skipped"
                                break

                            if await self._async_wait_with_stop(1.0, pause_gate=pause_gate):
                                return

                        if self._stop_event.is_set():
                            return

                        if skipped_status:
                            if skipped_status == "FAILED":
                                with self._lock:
                                    self._status.failed_links += 1
                            else:
                                with self._lock:
                                    self._status.skipped_links += 1
                                    if skipped_status == "AUTO_SKIPPED_CAPTCHA":
                                        self._status.captcha_skipped_links += 1
                            self._append_result({
                                "link_id": task.link_id,
                                "source": task.source,
                                "route": f"{task.origin} → {task.destination}",
                                "dates": f"{task.departure_date} – {task.return_date}",
                                "status": skipped_status,
                                "offers_parsed": 0,
                                "reason": skipped_reason,
                            })
                            continue

                        if not captured_text or not captured_text.strip():
                            with self._lock:
                                self._status.failed_links += 1
                            self._append_result({
                                "link_id": task.link_id,
                                "source": task.source,
                                "route": f"{task.origin} → {task.destination}",
                                "dates": f"{task.departure_date} – {task.return_date}",
                                "status": "FAILED",
                                "offers_parsed": 0,
                                "reason": "No visible text captured from page.",
                            })
                            continue

                        def _do_import() -> dict[str, Any]:
                            with self._import_lock:
                                res = self.import_callback(task, captured_text)
                                recon_inner = res.get("reconciliation", {})
                                if int(recon_inner.get("parsed_offers_count", 0)) > 0:
                                    self.mark_researched_callback(task.link_id)
                                return res

                        try:
                            imp_res = await asyncio.to_thread(_do_import)
                            recon = imp_res.get("reconciliation", {})
                            parsed_cnt = int(recon.get("parsed_offers_count", 0))
                            review_cnt = int(recon.get("needs_review_count", 0))
                            with self._lock:
                                self._status.completed_links += 1
                                self._status.total_offers_imported += parsed_cnt
                                self._status.total_needs_review += review_cnt
                            self._append_result({
                                "link_id": task.link_id,
                                "source": task.source,
                                "route": f"{task.origin} → {task.destination}",
                                "dates": f"{task.departure_date} – {task.return_date}",
                                "status": "IMPORTED" if parsed_cnt > 0 else "NEEDS_REVIEW",
                                "candidates": int(recon.get("candidate_blocks_detected", 0)),
                                "offers_parsed": parsed_cnt,
                                "needs_review": review_cnt,
                            })
                        except Exception as exc:
                            self.log_error(f"Auto-import failed for {task.link_id}: {type(exc).__name__}: {exc}")
                            with self._lock:
                                self._status.failed_links += 1
                            self._append_result({
                                "link_id": task.link_id,
                                "source": task.source,
                                "route": f"{task.origin} → {task.destination}",
                                "dates": f"{task.departure_date} – {task.return_date}",
                                "status": "FAILED",
                                "offers_parsed": 0,
                                "reason": f"Import error ({type(exc).__name__})",
                            })
                    finally:
                        if delay_max_s > 0:
                            provider_next_allowed[task.source] = time.monotonic() + random.uniform(delay_min_s, delay_max_s)
                        with self._lock:
                            active_tabs.pop(tab_idx, None)
                        async with sched_lock:
                            busy_sources.discard(task.source)
                        if not self._stop_event.is_set():
                            _refresh_status()

            await asyncio.gather(*(_tab_worker(i, pg) for i, pg in enumerate(pages)))

            mode_label = f"1 Window × {max_tabs} Tabs" if max_tabs > 1 else "1 Tab"
            with self._lock:
                self._status.active = False
                self._status.current_link = None
                self._status.finished_at = utc_now_iso()
                self._status.updated_at = self._status.finished_at
                if captcha_halt:
                    self._status.state = "STOPPED_CAPTCHA"
                    self._status.blocked_source = captcha_halt["source"]
                    self._status.human_reason = f"[Tab {captcha_halt['tab']} — {captcha_halt['source']}] {captcha_halt['reason']}"
                    self._status.alert_kind = "captcha"
                    self._status.message = (
                        f"STOPPED — CAPTCHA detected on {captcha_halt['source']} (Tab {captcha_halt['tab']}): "
                        f"{captcha_halt['reason']} All automation halted."
                    )
                elif self._stop_event.is_set():
                    self._status.state = "STOPPED"
                    self._status.blocked_source = None
                    self._status.human_reason = None
                    self._status.alert_kind = None
                    self._status.message = (
                        f"Stopped — {self._status.completed_links}/{self._status.total_links} link(s) imported, "
                        f"{self._status.captcha_skipped_links} CAPTCHA, {self._status.total_offers_imported} offer(s) saved."
                    )
                else:
                    self._status.state = "COMPLETED"
                    self._status.blocked_source = None
                    self._status.human_reason = None
                    self._status.alert_kind = "completed"
                    self._status.message = (
                        f"Finished ({mode_label}) — {self._status.completed_links}/{self._status.total_links} link(s) imported, "
                        f"{self._status.captcha_skipped_links} CAPTCHA-skipped, {self._status.total_offers_imported} offer(s) saved."
                    )
        finally:
            try:
                if context is not None:
                    await context.close()
            except Exception:
                pass
            try:
                if pw is not None:
                    await pw.stop()
            except Exception:
                pass

    def _run_sync_mock_worker(
        self,
        tasks: list[AutoRunLinkTask],
        auto_skip_captcha: bool,
        stop_on_captcha: bool,
        delay_min_s: float,
        delay_max_s: float,
    ) -> None:
        import concurrent.futures

        capacity = assess_parallel_capacity(requested_max=3)
        distinct_sources = len({t.source for t in tasks})
        max_workers = 1

        self.log_info(
            f"Starting mock/sequential browser runner (max_workers={max_workers}, sources={distinct_sources}, "
            f"delay={delay_min_s:.0f}-{delay_max_s:.0f}s/site, stop_on_captcha={stop_on_captcha}, capacity={capacity['reason']}) for {len(tasks)} link(s)."
        )
        with self._lock:
            self._status.parallel_workers = max_workers

        slot_queue: queue.Queue[int] = queue.Queue()
        for slot in range(max_workers):
            slot_queue.put(slot)

        active_workers: dict[int, str] = {}
        provider_locks: dict[str, threading.Lock] = {}
        provider_locks_guard = threading.Lock()
        provider_next_allowed: dict[str, float] = {}
        provider_blocked: set[str] = set()
        captcha_halt: dict[str, str] = {}

        def _get_provider_lock(source: str) -> threading.Lock:
            with provider_locks_guard:
                if source not in provider_locks:
                    provider_locks[source] = threading.Lock()
                return provider_locks[source]

        def _refresh_parallel_status() -> None:
            with self._lock:
                if self._stop_event.is_set() or not self._status.active:
                    return
                if self._status.state in ("WAITING_FOR_HUMAN", "STOPPED_CAPTCHA", "COMPLETED", "STOPPED", "FAILED"):
                    return
                if active_workers:
                    self._status.state = "LOADING"
                    self._status.blocked_source = None
                    done = (
                        self._status.completed_links
                        + self._status.skipped_links
                        + self._status.failed_links
                    )
                    running_desc = ", ".join(active_workers.values())
                    self._status.current_index = min(len(tasks), done + len(active_workers))
                    prefix = f"Running {len(active_workers)} parallel browser(s): " if max_workers > 1 else ""
                    self._status.message = f"{prefix}{running_desc} ({done}/{len(tasks)} done)…"
                    self._status.updated_at = utc_now_iso()

        def process_single_task(task_idx: tuple[int, AutoRunLinkTask]) -> None:
            if self._stop_event.is_set():
                return
            idx, task = task_idx

            safe_url = validate_https_url(task.url)
            if not safe_url:
                with self._lock:
                    self._status.failed_links += 1
                self._append_result({
                    "link_id": task.link_id,
                    "source": task.source,
                    "route": f"{task.origin} → {task.destination}",
                    "dates": f"{task.departure_date} – {task.return_date}",
                    "status": "FAILED",
                    "offers_parsed": 0,
                    "reason": "Blocked non-HTTPS URL",
                })
                return

            # Serialize access per provider so the SAME site never gets concurrent/rapid hits
            prov_lock = _get_provider_lock(task.source)
            with prov_lock:
                if self._stop_event.is_set():
                    return
                if task.source in provider_blocked:
                    with self._lock:
                        self._status.skipped_links += 1
                        self._status.captcha_skipped_links += 1
                    self._append_result({
                        "link_id": task.link_id,
                        "source": task.source,
                        "route": f"{task.origin} → {task.destination}",
                        "dates": f"{task.departure_date} – {task.return_date}",
                        "status": "AUTO_SKIPPED_COOLDOWN",
                        "offers_parsed": 0,
                        "reason": f"{task.source} blocked earlier in this run — skipping remaining {task.source} links to let your IP cool down.",
                    })
                    return

                # Stagger initial launches across parallel providers by a couple seconds
                if max_workers > 1 and idx <= max_workers and delay_max_s > 0:
                    stagger = (idx - 1) * random.uniform(2.0, 4.0)
                    if stagger > 0 and self._wait_with_stop(stagger):
                        return

                # Enforce slow per-provider human cooldown between requests to the same site
                next_ok = provider_next_allowed.get(task.source, 0.0)
                while not self._stop_event.is_set():
                    rem = next_ok - time.monotonic()
                    if rem <= 0:
                        break
                    with self._lock:
                        if not active_workers and self._status.state != "WAITING_FOR_HUMAN":
                            self._status.state = "LOADING"
                            self._status.message = (
                                f"Human pace cooldown: waiting {int(rem) + 1}s before next {task.source} request…"
                            )
                            self._status.updated_at = utc_now_iso()
                    if self._wait_with_stop(min(1.0, rem)):
                        return

                slot = slot_queue.get()
                pw = None
                context = None
                try:
                    if max_workers == 1:
                        worker_profile = self.profile_dir
                        worker_profile.mkdir(parents=True, exist_ok=True)
                        try:
                            worker_profile.chmod(0o700)
                        except OSError:
                            pass
                    else:
                        worker_profile = self.profile_dir.parent / "worker_profiles" / f"slot_{slot}"
                        self._seed_worker_profile(worker_profile)

                    if self.session_factory is not None:
                        pw, context, page = self.session_factory(worker_profile)
                    else:
                        pw, context, page = self._default_open_browser(worker_profile)

                    with self._lock:
                        active_workers[slot] = f"{task.source} ({task.origin}→{task.destination} {task.departure_date})"
                        self._status.current_link = {
                            "link_id": task.link_id,
                            "source": task.source,
                            "batch_label": task.batch_label,
                            "route": f"{task.origin} → {task.destination}",
                            "dates": f"{task.departure_date} – {task.return_date}",
                        }
                    _refresh_parallel_status()

                    try:
                        page.goto(safe_url, wait_until="domcontentloaded", timeout=35000)
                    except Exception as exc:
                        self.log_error(f"Navigation failed for {task.link_id}: {type(exc).__name__}")
                        with self._lock:
                            self._status.failed_links += 1
                        self._append_result({
                            "link_id": task.link_id,
                            "source": task.source,
                            "route": f"{task.origin} → {task.destination}",
                            "dates": f"{task.departure_date} – {task.return_date}",
                            "status": "FAILED",
                            "offers_parsed": 0,
                            "reason": f"Navigation error ({type(exc).__name__})",
                        })
                        return

                    # Natural settle pause after page load before reading DOM
                    if delay_max_s >= 5.0 and self._wait_with_stop(random.uniform(2.0, 4.0)):
                        return

                    deadline = time.monotonic() + self.ready_timeout_s
                    captured_text: Optional[str] = None
                    skipped_status: Optional[str] = None
                    skipped_reason: str = ""

                    while not self._stop_event.is_set():
                        if self._human_action_event.is_set() and self._human_action in ("skip", "skip_provider"):
                            with self._lock:
                                act_now = self._human_action
                                self._human_action_event.clear()
                                self._human_action = ""
                            if act_now == "skip_provider":
                                provider_blocked.add(task.source)
                                skipped_status = "AUTO_SKIPPED_CAPTCHA"
                                skipped_reason = f"Skipped {task.source} & continuing remaining providers."
                                self._exit_human_pause(f"Skipped {task.source} — continuing remaining providers…")
                                break
                            skipped_status = "SKIPPED"
                            skipped_reason = "Skipped by user"
                            self._exit_human_pause(f"Skipped {task.source} link…")
                            break

                        cur_url, cur_text, cur_title = self._safe_read_page(page)
                        if cur_url == "__CLOSED__":
                            skipped_status = "FAILED"
                            skipped_reason = "Chrome tab/window closed — completed links are already saved. Click 'Auto-Run All Pending Links' to resume remaining links."
                            break

                        kind, reason = detect_challenge_kind(cur_text, cur_url, cur_title, task.source)
                        if kind == "captcha" and stop_on_captcha:
                            cap_reason = reason or "CAPTCHA / bot verification detected."
                            self._enter_human_pause(
                                state="STOPPED_CAPTCHA",
                                blocked_source=task.source,
                                human_reason=f"[Tab 1 — {task.source}] {cap_reason}",
                                alert_kind="captcha",
                                message=(
                                    f"PAUSED on CAPTCHA — {task.source}. Browser stayed open: "
                                    f"solve CAPTCHA and click 'I Solved CAPTCHA — Continue', or click 'Skip {task.source} & Continue Others'."
                                ),
                            )
                            while not self._stop_event.is_set() and not self._human_action_event.is_set():
                                time.sleep(0.05)
                            with self._lock:
                                action = self._human_action
                                self._human_action_event.clear()
                                self._human_action = ""
                            if self._stop_event.is_set() or action == "stop":
                                with self._lock:
                                    if "reason" not in captcha_halt:
                                        captcha_halt["source"] = task.source
                                        captcha_halt["tab"] = "1"
                                        captcha_halt["reason"] = cap_reason
                                    self._status.skipped_links += 1
                                    self._status.captcha_skipped_links += 1
                                self._append_result({
                                    "link_id": task.link_id,
                                    "source": task.source,
                                    "route": f"{task.origin} → {task.destination}",
                                    "dates": f"{task.departure_date} – {task.return_date}",
                                    "status": "CAPTCHA_STOPPED",
                                    "offers_parsed": 0,
                                    "reason": f"{cap_reason} Auto-Run stopped.",
                                })
                                self._stop_event.set()
                                return
                            if action == "skip_provider":
                                provider_blocked.add(task.source)
                                skipped_status = "AUTO_SKIPPED_CAPTCHA"
                                skipped_reason = f"{cap_reason} Skipped {task.source} & continuing remaining providers."
                                self._exit_human_pause(f"Skipped {task.source} — continuing remaining providers…")
                                break
                            if action == "skip":
                                skipped_status = "SKIPPED"
                                skipped_reason = "Skipped by user"
                                self._exit_human_pause(f"Skipped {task.source} link…")
                                break
                            self._exit_human_pause(f"Checking {task.source} after CAPTCHA…")
                            _, after_text, _ = self._safe_read_page(page)
                            if has_partial_results(task.source, after_text):
                                captured_text = after_text
                                break
                            deadline = time.monotonic() + 25.0
                            continue

                        if kind == "captcha" and auto_skip_captcha:
                            skipped_status = "AUTO_SKIPPED_CAPTCHA"
                            skipped_reason = reason or "CAPTCHA / block detected — auto-skipped"
                            provider_blocked.add(task.source)
                            break

                        if kind is not None and reason and max_workers == 1 and not (kind == "captcha" and auto_skip_captcha):
                            self._enter_human_pause(
                                state="WAITING_FOR_HUMAN",
                                blocked_source=None,
                                human_reason=reason,
                                alert_kind="consent",
                                message=(
                                    "Paused — cookie consent or verification prompt is open in the browser window. "
                                    "Complete it once, then click 'Capture & Continue' (or 'Skip Link')."
                                ),
                            )
                            while not self._stop_event.is_set() and not self._human_action_event.is_set():
                                time.sleep(0.05)
                            if self._stop_event.is_set():
                                return
                            with self._lock:
                                action = self._human_action
                                self._human_action_event.clear()
                                self._human_action = ""
                            if action == "stop":
                                self._stop_event.set()
                                return
                            if action == "skip_provider":
                                provider_blocked.add(task.source)
                                skipped_status = "AUTO_SKIPPED_CAPTCHA"
                                skipped_reason = f"Skipped {task.source} & continuing remaining providers."
                                self._exit_human_pause(f"Skipped {task.source} — continuing remaining providers…")
                                break
                            if action == "skip":
                                skipped_status = "SKIPPED"
                                skipped_reason = "Skipped by user"
                                self._exit_human_pause(f"Skipped {task.source} link…")
                                break
                            self._exit_human_pause(f"Checking loaded results for {task.source}…")
                            _, after_text, _ = self._safe_read_page(page)
                            if has_partial_results(task.source, after_text):
                                captured_text = after_text
                                break
                            deadline = time.monotonic() + 14.0
                            continue

                        if kind == "consent" and max_workers > 1:
                            skipped_status = "AUTO_SKIPPED_CONSENT"
                            skipped_reason = "Cookie consent prompt detected — open the site once in Browser Account & Login Assistant and accept/reject cookies."
                            break

                        if is_results_page_ready(task.source, cur_text):
                            if self._wait_with_stop(1.0):
                                return
                            _, captured_text, _ = self._safe_read_page(page)
                            break

                        if time.monotonic() >= deadline:
                            if has_partial_results(task.source, cur_text):
                                captured_text = cur_text
                                break
                            if auto_skip_captcha:
                                snippet = " ".join((cur_text or "").split())[:90]
                                diag = f" (title: '{cur_title}')" if cur_title else (f" (text: '{snippet}')" if snippet else "")
                                skipped_status = "AUTO_SKIPPED_TIMEOUT"
                                skipped_reason = f"No flight results loaded before timeout{diag} — auto-skipped"
                                break
                            self._enter_human_pause(
                                state="WAITING_FOR_HUMAN",
                                blocked_source=None,
                                human_reason=(
                                    "Results did not finish loading automatically yet. "
                                    "Check the open browser window — once flights are visible, click 'Capture & Continue' (or 'Skip Link')."
                                ),
                                alert_kind="consent",
                                message="Waiting for flights to appear in the browser window…",
                            )
                            while not self._stop_event.is_set() and not self._human_action_event.is_set():
                                time.sleep(0.05)
                            if self._stop_event.is_set():
                                return
                            with self._lock:
                                action = self._human_action
                                self._human_action_event.clear()
                                self._human_action = ""
                            if action == "stop":
                                self._stop_event.set()
                                return
                            if action == "skip_provider":
                                provider_blocked.add(task.source)
                                skipped_status = "AUTO_SKIPPED_CAPTCHA"
                                skipped_reason = f"Skipped {task.source} & continuing remaining providers."
                                self._exit_human_pause(f"Skipped {task.source} — continuing remaining providers…")
                                break
                            if action == "skip":
                                skipped_status = "SKIPPED"
                                skipped_reason = "Skipped by user"
                                self._exit_human_pause(f"Skipped {task.source} link…")
                                break
                            self._exit_human_pause(f"Capturing {task.source}…")
                            after_url, after_text, _ = self._safe_read_page(page)
                            if after_url == "__CLOSED__":
                                skipped_status = "FAILED"
                                skipped_reason = "Chrome tab/window closed — completed links are already saved. Click 'Auto-Run All Pending Links' to resume remaining links."
                                break
                            captured_text = after_text
                            break

                        if self._wait_with_stop(1.0):
                            return

                    if self._stop_event.is_set():
                        return

                    if skipped_status:
                        with self._lock:
                            self._status.skipped_links += 1
                            if skipped_status == "AUTO_SKIPPED_CAPTCHA":
                                self._status.captcha_skipped_links += 1
                        self._append_result({
                            "link_id": task.link_id,
                            "source": task.source,
                            "route": f"{task.origin} → {task.destination}",
                            "dates": f"{task.departure_date} – {task.return_date}",
                            "status": skipped_status,
                            "offers_parsed": 0,
                            "reason": skipped_reason,
                        })
                        return

                    if not captured_text or not captured_text.strip():
                        with self._lock:
                            self._status.failed_links += 1
                        self._append_result({
                            "link_id": task.link_id,
                            "source": task.source,
                            "route": f"{task.origin} → {task.destination}",
                            "dates": f"{task.departure_date} – {task.return_date}",
                            "status": "FAILED",
                            "offers_parsed": 0,
                            "reason": "No visible text captured from page.",
                        })
                        return

                    try:
                        imp_res = self.import_callback(task, captured_text)
                        recon = imp_res.get("reconciliation", {})
                        parsed_cnt = int(recon.get("parsed_offers_count", 0))
                        review_cnt = int(recon.get("needs_review_count", 0))
                        if parsed_cnt > 0:
                            self.mark_researched_callback(task.link_id)
                        with self._lock:
                            self._status.completed_links += 1
                            self._status.total_offers_imported += parsed_cnt
                            self._status.total_needs_review += review_cnt
                        self._append_result({
                            "link_id": task.link_id,
                            "source": task.source,
                            "route": f"{task.origin} → {task.destination}",
                            "dates": f"{task.departure_date} – {task.return_date}",
                            "status": "IMPORTED" if parsed_cnt > 0 else "NEEDS_REVIEW",
                            "candidates": int(recon.get("candidate_blocks_detected", 0)),
                            "offers_parsed": parsed_cnt,
                            "needs_review": review_cnt,
                        })
                    except Exception as exc:
                        self.log_error(f"Auto-import failed for {task.link_id}: {type(exc).__name__}: {exc}")
                        with self._lock:
                            self._status.failed_links += 1
                        self._append_result({
                            "link_id": task.link_id,
                            "source": task.source,
                            "route": f"{task.origin} → {task.destination}",
                            "dates": f"{task.departure_date} – {task.return_date}",
                            "status": "FAILED",
                            "offers_parsed": 0,
                            "reason": f"Import error ({type(exc).__name__})",
                        })
                finally:
                    if delay_max_s > 0:
                        wait_s = random.uniform(delay_min_s, delay_max_s)
                        provider_next_allowed[task.source] = time.monotonic() + wait_s
                    with self._lock:
                        active_workers.pop(slot, None)
                    if not self._stop_event.is_set():
                        _refresh_parallel_status()
                    try:
                        if context is not None:
                            context.close()
                    except Exception:
                        pass
                    try:
                        if pw is not None:
                            pw.stop()
                    except Exception:
                        pass
                    slot_queue.put(slot)

        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
                list(executor.map(process_single_task, enumerate(tasks, start=1)))

            mode_label = f"Parallel ×{max_workers}" if max_workers > 1 else "Sequential"
            with self._lock:
                self._status.active = False
                self._status.current_link = None
                self._status.finished_at = utc_now_iso()
                self._status.updated_at = self._status.finished_at
                if captcha_halt:
                    self._status.state = "STOPPED_CAPTCHA"
                    self._status.blocked_source = captcha_halt["source"]
                    self._status.human_reason = f"[Tab {captcha_halt['tab']} — {captcha_halt['source']}] {captcha_halt['reason']}"
                    self._status.alert_kind = "captcha"
                    self._status.message = (
                        f"STOPPED — CAPTCHA detected on {captcha_halt['source']}: {captcha_halt['reason']} "
                        "All automation halted immediately."
                    )
                elif self._stop_event.is_set():
                    self._status.state = "STOPPED"
                    self._status.blocked_source = None
                    self._status.human_reason = None
                    self._status.alert_kind = None
                    self._status.message = (
                        f"Stopped — {self._status.completed_links}/{self._status.total_links} link(s) imported, "
                        f"{self._status.captcha_skipped_links} CAPTCHA, {self._status.total_offers_imported} offer(s) saved."
                    )
                else:
                    self._status.state = "COMPLETED"
                    self._status.blocked_source = None
                    self._status.human_reason = None
                    self._status.alert_kind = "completed"
                    self._status.message = (
                        f"Finished ({mode_label}) — {self._status.completed_links}/{self._status.total_links} link(s) imported, "
                        f"{self._status.captcha_skipped_links} CAPTCHA-skipped, {self._status.total_offers_imported} offer(s) saved."
                    )
        except Exception as exc:
            self.log_error(f"AutoRunner fatal error: {type(exc).__name__}: {exc}")
            with self._lock:
                self._status.state = "FAILED"
                self._status.active = False
                self._status.blocked_source = None
                self._status.human_reason = None
                self._status.alert_kind = "failed"
                self._status.finished_at = utc_now_iso()
                self._status.updated_at = self._status.finished_at
                self._status.message = f"Browser runner failed: {type(exc).__name__}: {exc}"

    def _resolve_login_executable(self) -> tuple[Optional[str], dict[str, Any]]:
        info = detect_browser_binary()
        if info.get("path"):
            return str(info["path"]), info
        if is_playwright_available():
            try:
                from playwright.sync_api import sync_playwright

                pw = sync_playwright().start()
                try:
                    exe = pw.chromium.executable_path
                    if exe and Path(exe).is_file():
                        info["path"] = str(exe)
                        return str(exe), info
                finally:
                    pw.stop()
            except Exception:
                pass
        return None, info

    def open_login_browser(
        self,
        url: str = "https://www.google.com/travel/flights",
        urls: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Launch a plain, NON-automated browser window with 1 or multiple tabs on data/browser_profile.

        Uses subprocess.Popen directly (never Playwright/WebDriver) so there is no
        '--enable-automation' flag or 'automated test software' banner while logging in.
        """
        raw_list = list(urls) if urls else [url]
        safe_urls: list[str] = []
        for u in raw_list:
            su = validate_https_url(u)
            if su and su not in safe_urls:
                safe_urls.append(su)
        if not safe_urls:
            raise ValueError("Blocked non-HTTPS URL for login browser.")

        with self._login_lock:
            exe_path, _info = self._resolve_login_executable()
            if not exe_path:
                raise RuntimeError(
                    "No Chrome/Chromium executable found. Install Google Chrome or run ./kurulum.sh first."
                )

            self.profile_dir.mkdir(parents=True, exist_ok=True)
            try:
                self.profile_dir.chmod(0o700)
            except OSError:
                pass

            if self._login_proc is not None and self._login_proc.poll() is None:
                # Open additional URL(s) as separate tab(s) inside the already-running login browser window
                subprocess.Popen(
                    [exe_path, f"--user-data-dir={self.profile_dir}", *safe_urls],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                self._login_url = ", ".join(safe_urls)
                return self.get_login_status()

            ublock_args = get_ublock_launch_args()
            cmd = [
                exe_path,
                f"--user-data-dir={self.profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--new-window",
                *ublock_args,
                *safe_urls,
            ]
            self._login_proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._login_url = ", ".join(safe_urls)
        return self.get_login_status()

    def close_login_browser(self) -> dict[str, Any]:
        with self._login_lock:
            proc = self._login_proc
            if proc is not None:
                try:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=4.0)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=2.0)
                except Exception:
                    pass
            self._login_proc = None
            self._login_url = ""
            # Wait briefly for Chrome SingletonLock cleanup before worker launch
            lock_file = self.profile_dir / "SingletonLock"
            for _ in range(15):
                if not lock_file.exists() and not lock_file.is_symlink():
                    break
                time.sleep(0.1)
        return self.get_login_status()

    def get_login_status(self) -> dict[str, Any]:
        with self._login_lock:
            proc = self._login_proc
            active = proc is not None and proc.poll() is None
            if not active and proc is not None:
                self._login_proc = None
                self._login_url = ""
            browser_info = detect_browser_binary()
            return {
                "active": active,
                "url": self._login_url if active else "",
                "browser": browser_info,
            }

