"""Security, input validation, and sanitization utilities."""

from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional
from urllib.parse import urlparse

IATA_RE = re.compile(r"^[A-Z]{3}$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SAFE_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
BEARER_TOKEN_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{4,}")
SECRET_HEADER_RE = re.compile(
    r"(?i)\b(authorization|cookie|set-cookie|x-api-key|api[_-]?key|access[_-]?token|secret|password)\s*[:=]\s*[^\s,;\"']+"
)
QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:api[_-]?key|token|access_token|key|secret|auth|session)=)[^&\s\"']+"
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today_iso() -> str:
    return date.today().isoformat()


def validate_iata(code: str, field_name: str = "airport") -> str:
    cleaned = (code or "").strip().upper()
    if not IATA_RE.match(cleaned):
        raise ValueError(f"Invalid {field_name} IATA code: {cleaned!r}. Expected 3 uppercase letters.")
    return cleaned


def parse_iso_date(value: str, field_name: str = "date") -> date:
    cleaned = (value or "").strip()
    if not ISO_DATE_RE.match(cleaned):
        raise ValueError(f"Invalid {field_name} format: {cleaned!r}. Expected YYYY-MM-DD.")
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid calendar {field_name}: {cleaned!r}.") from exc


def validate_date_window(start_str: str, end_str: str, max_days: int = 62) -> tuple[date, date]:
    start = parse_iso_date(start_str, "window_start")
    end = parse_iso_date(end_str, "window_end")
    if end < start:
        raise ValueError("window_end must be on or after window_start.")
    span = (end - start).days + 1
    if span > max_days:
        raise ValueError(f"Departure window ({span} days) exceeds limit of {max_days} days.")
    if end < date.today():
        raise ValueError("Departure window is entirely in the past.")
    return start, end


def validate_https_url(url: Optional[str]) -> Optional[str]:
    """Allow strictly https:// URLs with a valid hostname; reject javascript:, data:, http:, file:."""
    if not url:
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        return None
    # Disallow embedded credentials in URLs
    if parsed.username or parsed.password:
        return None
    return cleaned


def parse_decimal_safe(value: object) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() and value >= 0 else None
    if isinstance(value, (int, float)):
        try:
            d = Decimal(str(value))
            return d if d.is_finite() and d >= 0 else None
        except InvalidOperation:
            return None
    text = str(value).strip()
    if not text:
        return None
    # Remove spaces, non-breaking spaces, narrow non-breaking spaces, currency markers
    cleaned = text.replace("\u00a0", "").replace("\u202f", "").replace(" ", "")
    cleaned = re.sub(r"[^0-9,.\-]", "", cleaned)
    if not cleaned:
        return None
    # Handle EU vs US separators conservatively
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif cleaned.count(".") > 1:
        cleaned = cleaned.replace(".", "")
    elif "." in cleaned:
        # e.g., "4.520" (thousands separator) vs "452.50"
        parts = cleaned.split(".")
        if len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) >= 1:
            cleaned = cleaned.replace(".", "")
    try:
        dec = Decimal(cleaned)
        return dec if dec.is_finite() and dec >= 0 else None
    except InvalidOperation:
        return None


def sanitize_text_for_log(text: str, max_bytes: int = 65536) -> str:
    """Redact credentials, tokens, cookies, emails, and bound size safely."""
    if not text:
        return ""
    out = BEARER_TOKEN_RE.sub(r"\1 [REDACTED]", text)
    out = SECRET_HEADER_RE.sub(r"\1=[REDACTED]", out)
    out = QUERY_SECRET_RE.sub(r"\1[REDACTED]", out)
    out = EMAIL_RE.sub("[REDACTED_EMAIL]", out)
    encoded = out.encode("utf-8", errors="replace")
    if len(encoded) > max_bytes:
        truncated = encoded[: max_bytes - 32].decode("utf-8", errors="ignore")
        return truncated + "\n... [TRUNCATED]"
    return out


def strip_html_safely(raw_html: str) -> str:
    """Strip scripts/styles/tags while preserving readable line breaks for parser input."""
    cleaned = re.sub(r"(?is)<(script|style|noscript|svg|template)[^>]*>.*?</\1>", " ", raw_html)
    cleaned = re.sub(r"(?is)<!--.*?-->", " ", cleaned)
    cleaned = re.sub(r"(?i)<(br|p|div|li|tr|h[1-6]|section|article)[^>]*>", "\n", cleaned)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in cleaned.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def validate_host_and_origin(host: Optional[str], origin: Optional[str], allowed_hosts: frozenset[str], allowed_origins: frozenset[str]) -> bool:
    """Strict localhost Host + Origin verification to prevent DNS rebinding and CSRF."""
    if not host:
        return False
    if host.strip().lower() not in allowed_hosts:
        return False
    if origin is not None and origin.strip() != "":
        if origin.strip().lower() not in allowed_origins:
            return False
    return True


def default_future_window(offset_days: int = 45, window_days: int = 21) -> tuple[str, str]:
    start = date.today() + timedelta(days=offset_days)
    end = start + timedelta(days=window_days - 1)
    return start.isoformat(), end.isoformat()
