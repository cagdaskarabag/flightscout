"""Source-aware Smart Import parsers with multi-offer extraction & reconciliation.

Supported formats:
- text (Google Flights copy-paste, Skyscanner/OTA copy-paste, generic multi-offer text)
- html (pasted or uploaded HTML snippets — safely stripped, zero script execution)
- csv (structured multi-row import)
- json (single offer object or array of offers)
- manual (structured fallback)

Never silently drops unparseable blocks; records reconciliation counts and surfaces
every uncertain/missing field for inline user review.
"""

from __future__ import annotations

import csv
import io
import json
import re
import uuid
from typing import Any, Optional

from app.models import (
    BaggageStatus,
    FlightOffer,
    FreshnessStatus,
    ParseReconciliation,
    PriceScope,
    QualityLevel,
    SourceUrlType,
    VerificationStatus,
)
from app.utils.security import (
    parse_decimal_safe,
    parse_iso_date,
    sanitize_text_for_log,
    strip_html_safely,
    utc_now_iso,
    validate_https_url,
    validate_iata,
)

# Currency tokens (unambiguous ISO or clear local symbols; bare '$' remains ambiguous!)
PRICE_PATTERNS = [
    re.compile(r"(?i)\b(CZK|EUR|USD|CAD|AUD|GBP|TRY|PLN|CHF|HUF)\s*([0-9][0-9\s.,\u00a0]*)"),
    re.compile(r"(?i)(US\$|CA\$|AU\$)\s*([0-9][0-9\s.,\u00a0]*)"),
    re.compile(r"(?i)([0-9][0-9\s.,\u00a0]*)\s*(CZK|EUR|USD|CAD|AUD|GBP|TRY|PLN|CHF|HUF|Kč|€|£)\b"),
    re.compile(r"(€|£|Kč)\s*([0-9][0-9\s.,\u00a0]*)"),
    re.compile(r"(\$)([0-9][0-9\s.,\u00a0]*)"),  # ambiguous dollar flagged as uncertain!
]
SYMBOL_TO_ISO = {
    "Kč": "CZK",
    "kč": "CZK",
    "€": "EUR",
    "£": "GBP",
    "US$": "USD",
    "us$": "USD",
    "CA$": "CAD",
    "ca$": "CAD",
    "AU$": "AUD",
    "au$": "AUD",
}

DURATION_RE = re.compile(r"(?i)\b(\d{1,2})\s*(?:h|hr|hrs|hod|sa)\s*(?:(\d{1,2})\s*(?:m|min|dk))?\b")
DURATION_MIN_ONLY_RE = re.compile(r"(?i)\b(\d{2,4})\s*min\b")
STOPS_NONSTOP_RE = re.compile(r"(?i)\b(non[\s-]?stop|direct|přímý|bez\s+mezipřistání|direkt|aktarmasız)\b")
STOPS_NUM_RE = re.compile(r"(?i)\b(\d)\s*(?:stops?|přestup\w*|aktarma|transfer\w*)\b")
FLIGHT_NUM_RE = re.compile(r"\b([A-Z]{2}|[A-Z]\d|\d[A-Z])\s?(\d{2,4})\b")
ROUTE_RE = re.compile(r"\b([A-Z]{3})\s*(?:->|→|–|-|to)\s*([A-Z]{3})\b")
PARENS_ROUTE_RE = re.compile(r"\(([A-Z]{3})\)\s*(?:->|→|–|-|to)\s*[^\n()]{0,60}?\(([A-Z]{3})\)")
DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")

KNOWN_AIRLINES = [
    "Turkish Airlines",
    "Pegasus Airlines",
    "Pegasus",
    "AJet",
    "AnadoluJet",
    "Smartwings",
    "Czech Airlines",
    "SunExpress",
    "Corendon Airlines",
    "Corendon",
    "Tailwind Airlines",
    "Tailwind",
    "Freebird Airlines",
    "Freebird",
    "Lufthansa",
    "Austrian",
    "Austrian Airlines",
    "German Airways",
    "LOT",
    "Ryanair",
    "Wizz Air Malta",
    "Wizz Air",
    "easyJet",
    "KLM",
    "Air France",
    "Swiss",
    "British Airways",
    "Qatar Airways",
    "Emirates",
    "Eurowings",
    "Transavia France",
    "Transavia",
    "Vueling",
    "Aegean",
    "Sky Express",
    "Air Serbia",
    "airBaltic",
    "Brussels Airlines",
    "Croatia Airlines",
    "Air Dolomiti",
    "FLYONE",
    "TAROM",
    "Iberia",
    "ITA Airways",
    "Finnair",
    "SAS",
    "TAP Air Portugal",
    "Norwegian",
    "Condor",
]
AIRLINE_RE = re.compile(
    r"(?i)\b(" + "|".join(re.escape(a) for a in sorted(KNOWN_AIRLINES, key=len, reverse=True)) + r")\b"
)
NOT_IATA_WORDS = frozenset(
    {"EUR", "USD", "CZK", "GBP", "TRY", "PLN", "CHF", "HUF", "UTC", "GMT", "MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN", "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC", "HRS", "MIN", "NOT", "PER", "TOT", "OWN", "ONE", "WAY", "RET", "OUT", "TAX", "BAG", "NON"}
)


def detect_source(raw_text: str, user_hint: Optional[str] = None) -> str:
    if user_hint and user_hint.strip() and user_hint.strip().lower() != "auto":
        return user_hint.strip()
    low = raw_text.lower()
    if "google.com/travel/flights" in low or "kg co2e" in low or ("round trip" in low and ("nonstop" in low or "hr " in low)):
        return "Google Flights"
    if "skyscanner" in low or "možnost letu" in low or ("cheapest" in low and "best" in low and ("direct" in low or "stops" in low)):
        return "Skyscanner"
    if "kayak.com" in low or "hacker fare" in low or "kayak" in low:
        return "KAYAK"
    if "kiwi.com" in low or "kiwi" in low:
        return "Kiwi"
    if "expedia.com" in low or "expedia" in low:
        return "Expedia"
    return "Generic Text"


_PRICE_FEE_LINE_RE = re.compile(
    r"(?i)(?:carry[- ]on|checked\s+bag|baggage\s+fee|bag\s+fee|seat\s+(?:fee|selection)|"
    r"priority\s+boarding|upgrade\s+fee|change\s+fee|save\s+(?:US\$|\$|USD|EUR|€)|"
    r"\boff\b|per\s+bag|1st\s+bag|2nd\s+bag)"
)


def _match_price_token(m: re.Match[str], source_name: Optional[str]) -> tuple[Optional[Any], Optional[str], list[str]]:
    uncertain: list[str] = []
    g1, g2 = m.group(1), m.group(2)
    if g1 == "$":
        amt = parse_decimal_safe(g2)
        if amt is None:
            return None, None, []
        if source_name == "Expedia":
            uncertain.append("currency_original (inferred USD from '$' symbol on Expedia; confirm)")
            return amt, "USD", uncertain
        uncertain.append("currency_original (ambiguous '$' symbol; confirm USD/CAD/AUD)")
        return amt, None, uncertain
    if g1.upper() in SYMBOL_TO_ISO or g1 in SYMBOL_TO_ISO or (g1.isalpha() and len(g1) == 3):
        cur = SYMBOL_TO_ISO.get(g1, SYMBOL_TO_ISO.get(g1.upper(), g1.upper()))
        amt = parse_decimal_safe(g2)
        if amt is not None:
            return amt, cur, uncertain
    else:
        cur = SYMBOL_TO_ISO.get(g2, SYMBOL_TO_ISO.get(g2.upper(), g2.upper()))
        amt = parse_decimal_safe(g1)
        if amt is not None:
            return amt, cur, uncertain
    return None, None, []


def _parse_price(text: str, source_name: Optional[str] = None) -> tuple[Optional[Any], Optional[str], list[str]]:
    """Extract main ticket price while skipping ancillary bag/seat/discount fee chips."""
    candidates: list[tuple[int, Any, Optional[str], list[str]]] = []
    for pat in PRICE_PATTERNS:
        for m in pat.finditer(text):
            line_start = text.rfind("\n", 0, m.start()) + 1
            line_end = text.find("\n", m.end())
            if line_end == -1:
                line_end = len(text)
            line_txt = text[line_start:line_end]
            # Skip explicit add-on/baggage/discount lines when scanning multi-price cards
            prefix_ctx = text[max(line_start, m.start() - 12):m.start()].strip()
            if _PRICE_FEE_LINE_RE.search(line_txt) or prefix_ctx.endswith("+"):
                continue
            amt, cur, unc = _match_price_token(m, source_name)
            if amt is not None:
                candidates.append((m.start(), amt, cur, unc))
    if candidates:
        # Prefer first non-fee price found in document order
        candidates.sort(key=lambda c: c[0])
        _, amt, cur, unc = candidates[0]
        return amt, cur, unc

    # Fallback: if NO non-fee price matched, fall back to raw pattern only if not in a fee line
    return None, None, ["price_original", "currency_original"]


def classify_offer_quality(offer: FlightOffer, *, require_fx_czk: bool = False) -> tuple[str, list[str], bool]:
    """Classify an offer into VERIFIED / PARTIALLY_VERIFIED / UNVERIFIED with explicit reasons.

    Returns (quality_level, quality_reasons, needs_review).
    - UNVERIFIED (needs_review=True): missing/ambiguous critical pricing, currency, scope, pax, or airport mismatch.
    - PARTIALLY_VERIFIED (needs_review=False): usable essential itinerary/pricing, missing supplementary fields (e.g. return leg duration/airline/baggage/FX).
    - VERIFIED (needs_review=False): essential AND supplementary verification complete.
    """
    critical_reasons: list[str] = []
    supplementary_reasons: list[str] = []

    if offer.price_original is None:
        critical_reasons.append("Missing price")
    if offer.currency_original in (None, "", "Unknown"):
        critical_reasons.append("Unknown or ambiguous currency (e.g. bare '$')")
    if offer.price_scope == PriceScope.UNKNOWN.value:
        critical_reasons.append("Price scope unverified (UNKNOWN total vs per-passenger)")
    if offer.airport_mismatch:
        critical_reasons.append(offer.airport_mismatch_reason or "Airport mismatch vs requested route")
    if not offer.origin_actual or not offer.destination_actual:
        critical_reasons.append("Origin or destination airport missing")

    if offer.passenger_signature in (None, "", "Unknown"):
        supplementary_reasons.append("Passenger composition unverified")
    if require_fx_czk and offer.price_original is not None and offer.currency_original and offer.price_czk is None:
        supplementary_reasons.append("Missing CZK conversion (refresh FX rates)")
    if offer.price_scope == PriceScope.PER_PASSENGER.value:
        supplementary_reasons.append("Per-passenger fare only (not verified total itinerary)")
    if offer.outbound_duration_min is None or offer.outbound_duration_min <= 0:
        supplementary_reasons.append("Missing outbound duration")
    if offer.return_date and (offer.return_duration_min is None or offer.return_duration_min <= 0):
        supplementary_reasons.append("Missing return leg duration (excluded from Fastest)")
    elif offer.total_journey_duration_min is None or offer.total_journey_duration_min <= 0:
        supplementary_reasons.append("Missing total journey duration")
    if offer.layover_included == "NO":
        supplementary_reasons.append("Layover time excluded from duration")
    if offer.outbound_airline == "Unknown":
        supplementary_reasons.append("Missing outbound airline")
    if offer.return_date and offer.return_airline == "Unknown":
        supplementary_reasons.append("Missing return airline")
    if offer.outbound_stops is None:
        supplementary_reasons.append("Missing outbound stop count")
    if not offer.departure_date or not offer.return_date:
        supplementary_reasons.append("Missing exact travel dates")

    if critical_reasons:
        return QualityLevel.UNVERIFIED.value, critical_reasons + supplementary_reasons, True
    if supplementary_reasons:
        return QualityLevel.PARTIALLY_VERIFIED.value, supplementary_reasons, False
    return QualityLevel.VERIFIED.value, [], False


_PER_PAX_PP_RE = re.compile(r"(?i)(?:^|[\s/(\d])pp\b")


def _parse_price_scope(text: str) -> tuple[str, list[str]]:
    low = text.lower()
    if (
        any(
            k in low
            for k in (
                "per person",
                "per passenger",
                "per adult",
                "per traveler",
                "per traveller",
                "/person",
                "/adult",
                "/traveler",
                "/pax",
                "each",
                "za osobu",
                "kişi başı",
            )
        )
        or _PER_PAX_PP_RE.search(text)
    ):
        return PriceScope.PER_PASSENGER.value, []
    if any(k in low for k in ("total", "for all", "round trip total", "total price", "round trip", "roundtrip", "zpáteční", "celkem", "toplam")):
        return PriceScope.TOTAL_ITINERARY.value, []
    return PriceScope.UNKNOWN.value, ["price_scope (confirm TOTAL_ITINERARY vs PER_PASSENGER)"]


def _parse_baggage(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("checked bag included", "checked baggage", "23 kg", "20 kg", "odbavené zavazadlo")):
        return BaggageStatus.CHECKED_INCLUDED.value
    if any(k in low for k in ("cabin bag", "carry-on", "carry on", "8 kg", "10 kg")):
        return BaggageStatus.CABIN_ONLY.value
    if any(k in low for k in ("personal item only", "underseat", "small bag only", "no carry-on")):
        return BaggageStatus.PERSONAL_ITEM_ONLY.value
    return BaggageStatus.UNKNOWN.value


LAYOVER_AIRPORT_DUR_RE = re.compile(
    r"(?i)\b\d{1,2}[ \t]*(?:h|hr|hrs|hod|sa)(?:[ \t]*\d{1,2}[ \t]*(?:m|min|dk))?[ \t]+(?:in[ \t]+|at[ \t]+)?[A-Z]{3}\b|"
    r"\b\d{1,3}[ \t]*min[ \t]+(?:in[ \t]+|at[ \t]+)?[A-Z]{3}\b|"
    r"\blayover[ \t]+\d{1,2}[ \t]*(?:h|hr|hrs)(?:[ \t]*\d{1,2}[ \t]*(?:m|min))?\b"
)
TIME_RANGE_START_RE = re.compile(
    r"(?i)^\s*\d{1,2}:\d{2}\s*(?:AM|PM)?\s*[–—-]\s*(?:\n\s*)?\d{1,2}:\d{2}\s*(?:AM|PM)?(?:\s*\+\d)?(?=\s|$)"
)
TIME_RANGE_ANYLINE_RE = re.compile(
    r"(?im)^\s*\d{1,2}:\d{2}\s*(?:AM|PM)?\s*[–—-]\s*\d{1,2}:\d{2}\s*(?:AM|PM)?(?:\s*\+\d)?(?=\s|$)"
)
GF_TRACK_DATES_RE = re.compile(
    r"(?i)departing\s+(\d{4}-\d{2}-\d{2})\s+and\s+returning\s+(\d{4}-\d{2}-\d{2})"
)
GF_TOTAL_PAX_RE = re.compile(
    r"(?i)prices include required taxes\s*\+\s*fees\s+for\s+(\d+)\s+passengers?"
)


def _normalize_google_flights_glued_text(text: str) -> str:
    """Fix glued DOM-copy tokens like 'KLMOperated by German Airways'."""
    out = re.sub(r"(?i)(?<=[A-Za-z])(Operated by)\b", r" \1", text)
    return out


def _is_google_flights_card(block: str) -> bool:
    low = block.lower()
    return bool(TIME_RANGE_START_RE.search(block)) and (
        "co2e" in low or "co2" in low or "round trip" in low or "zpáteční" in low or bool(DURATION_RE.search(block))
    )


def _is_page_chrome_block(block: str) -> bool:
    """Detect non-offer header/footer/promo blocks from full-page Ctrl+A or DOM innerText captures."""
    if _is_google_flights_card(block):
        return False
    low = block.lower()
    # Never discard a block that actually contains an airline/duration + price unless it's explicitly a header tab
    has_price = _parse_price(block)[0] is not None
    if has_price and bool(DURATION_RE.search(block)) and "ranked based on price" not in low and "cheapest from " not in low:
        return False
    if any(
        marker in low
        for marker in (
            "loading results",
            "top departing flights",
            "other departing flights",
            "prices are currently",
            "track prices",
            "view more flights",
            "prices are final prices",
            "displayed currencies may differ",
            "help center and consumer information",
            "ranked based on price and convenience",
            "sorted by top flights",
            "cheapest from ",
            "nejlepší lety",
            "další lety",
            "sledovat ceny",
        )
    ):
        return True
    return False


def _split_google_flights_blocks(text: str) -> list[str]:
    """Split live DOM innerText or Ctrl+A Google Flights text cleanly into card + chrome blocks.

    Chromium's document.body.innerText often joins adjacent flight cards and section
    headings with single newlines instead of blank lines, or splits '9:30 AM / – / 2:20 PM'
    across multiple lines; normalizing and splitting directly on departure-time lines prevents
    cards from being merged into chrome headers.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    # Collapse 3-line ("9:30 AM\n–\n2:20 PM") and 2-line ("8:55 AM –\n4:55 PM") time headers
    normalized = re.sub(
        r"(?im)^(\s*\d{1,2}:\d{2}\s*(?:AM|PM)?)\s*\n\s*([–—-])\s*\n\s*(\d{1,2}:\d{2}\s*(?:AM|PM)?(?:\s*\+\d)?)\b",
        r"\1 \2 \3",
        normalized,
    )
    normalized = re.sub(
        r"(?im)^(\s*\d{1,2}:\d{2}\s*(?:AM|PM)?\s*[–—-])\s*\n\s*(\d{1,2}:\d{2}\s*(?:AM|PM)?(?:\s*\+\d)?)\b",
        r"\1 \2",
        normalized,
    )
    lines = normalized.splitlines()
    if not TIME_RANGE_ANYLINE_RE.search(normalized):
        return _split_text_blocks(normalized)

    blocks: list[str] = []
    buf: list[str] = []
    in_card = False

    def flush() -> None:
        nonlocal in_card
        if buf:
            joined = "\n".join(buf).strip()
            if joined:
                blocks.append(joined)
            buf.clear()
        in_card = False

    chrome_line_markers = (
        "prices are currently",
        "track prices",
        "other departing flights",
        "top departing flights",
        "view more flights",
        "prices are final",
        "displayed currencies",
        "help center",
        "ranked based on price",
        "nejlepší lety",
        "další lety",
        "sledovat ceny",
    )

    i = 0
    while i < len(lines):
        raw_ln = lines[i]
        stripped = raw_ln.strip()
        if not stripped:
            flush()
            i += 1
            continue

        if TIME_RANGE_START_RE.match(stripped):
            flush()
            buf.append(stripped)
            in_card = True
            i += 1
            continue

        if in_card and any(m in stripped.lower() for m in chrome_line_markers):
            flush()
            buf.append(stripped)
            i += 1
            continue

        buf.append(stripped)
        i += 1

    flush()
    return blocks


def _extract_google_flights_page_context(text: str) -> dict[str, Any]:
    ctx: dict[str, Any] = {
        "dep_date": None,
        "ret_date": None,
        "total_for_all_pax": False,
        "pax_count_hint": None,
        "is_departing_list": "departing flights" in text.lower(),
    }
    tm = GF_TRACK_DATES_RE.search(text)
    if tm:
        ctx["dep_date"] = tm.group(1)
        ctx["ret_date"] = tm.group(2)
    pm = GF_TOTAL_PAX_RE.search(text)
    if pm:
        ctx["total_for_all_pax"] = True
        ctx["pax_count_hint"] = int(pm.group(1))
    return ctx


CZECH_MONTHS = {
    "ledna": 1,
    "února": 2,
    "března": 3,
    "dubna": 4,
    "května": 5,
    "června": 6,
    "července": 7,
    "srpna": 8,
    "září": 9,
    "října": 10,
    "listopadu": 11,
    "prosince": 12,
}
SKY_CZ_DATE_RE = re.compile(
    r"(?i)(\d{1,2})\.\s*(ledna|února|března|dubna|května|června|července|srpna|září|října|listopadu|prosince)\s+(\d{4})"
)
SKY_CZ_OPT_RE = re.compile(r"(?m)^(?:[^\n]+\n{1,2})?Možnost letu\s+\d+[:.]?")
SKY_CZ_TOTAL_RE = re.compile(r"(?i)\bcelkem\s+([0-9][0-9\s.,\u00a0]*)\s*(Kč|CZK|EUR|€|GBP|£)\b")
SKY_CZ_DUR_RE = re.compile(
    r"(?i)\b(\d{1,2})\s*(?:hod\.?|hodin(?:/y)?|h)\s*(?:(\d{1,2})\s*(?:min\.?|m))?"
)
SKY_CZ_OUT_AIR_RE = re.compile(r"(?i)Odchozí let společnosti\s+([^.\n]+)\.")
SKY_CZ_RET_AIR_RE = re.compile(r"(?i)Přílet letadla společnosti\s+([^.\n]+)\.")
SKY_CZ_OP_AIR_RE = re.compile(r"(?i)Se společností\s+([^.\n•]+)")
SKY_CZ_STOPS_COUNT_RE = re.compile(r"(?i)\b(\d)\s*mezipřistání\b")


def _extract_czech_date_after(label: str, text: str) -> Optional[str]:
    m = re.search(rf"(?is){re.escape(label)}\s*[\r\n]+([^\r\n]+)", text)
    if not m:
        return None
    dm = SKY_CZ_DATE_RE.search(m.group(1))
    if not dm:
        return None
    day, month_name, year = int(dm.group(1)), dm.group(2).lower(), int(dm.group(3))
    month = CZECH_MONTHS.get(month_name)
    if not month:
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


_SKY_NOISE_RE = re.compile(
    r"(?i)\b(?:searcharter|přímé\s+lety|přímý|nepřímý|non[\s-]?stop|direct)\b"
)


def _clean_skyscanner_carrier(raw: Optional[str]) -> str:
    if not raw:
        return "Unknown"
    cleaned = _SKY_NOISE_RE.sub(" ", raw)
    cleaned = re.sub(r"[•·|]+", ",", cleaned)
    parts = [re.sub(r"\s+", " ", p).strip(" .,-:;") for p in cleaned.split(",")]
    parts = [p for p in parts if p and len(p) >= 2]
    if not parts:
        return "Unknown"
    deduped = list(dict.fromkeys(parts))
    return ", ".join(deduped)


def _is_single_adult_pax(passenger_signature: str) -> bool:
    sig = (passenger_signature or "").strip()
    return sig.startswith("A1|C0") and "|IL0|IS0" in sig


def _parse_skyscanner_cz_full_page(
    content: str,
    capture_date: str,
    import_batch_id: str,
    search_id: Optional[str],
    origin_default: str,
    dest_default: Optional[str],
    dep_default: Optional[str],
    ret_default: Optional[str],
    passenger_signature: str,
    verification_status: str,
    source_url_default: Optional[str] = None,
    source_url_type_default: Optional[str] = None,
) -> tuple[list[FlightOffer], int, list[str], list[str]]:
    """Parse real Czech skyscanner.cz Ctrl+A full-page output cleanly."""
    dep_page = _extract_czech_date_after("Datum odletu", content) or dep_default
    ret_page = _extract_czech_date_after("Datum zpátečního letu", content) or ret_default
    warnings: list[str] = [
        "Detected Czech Skyscanner.cz full-page paste: extracted flight option cards only (sidebar filters, hotels, and car rentals skipped)."
    ]
    unparseable: list[str] = []
    offers: list[FlightOffer] = []

    safe_default_url = validate_https_url(source_url_default or "")
    eff_url_type = (
        (source_url_type_default if source_url_type_default in (SourceUrlType.DIRECT_URL.value, SourceUrlType.SEARCH_URL.value) else SourceUrlType.SEARCH_URL.value)
        if safe_default_url
        else SourceUrlType.NONE.value
    )
    is_single_adult = _is_single_adult_pax(passenger_signature)

    starts = [m.start() for m in SKY_CZ_OPT_RE.finditer(content)]
    if not starts:
        return [], 0, [], warnings

    # Bound the last card before hotels/car-rental footer so non-flight prices never leak in
    footer_cut = len(content)
    for marker in ("Denní kontrola cen", "výhodné nabídky hotelů", "pronájem vozidel", "© Skyscanner"):
        idx = content.find(marker, starts[-1])
        if idx != -1 and idx < footer_cut:
            footer_cut = idx

    chunks: list[str] = []
    for i, st in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else footer_cut
        chunk = content[st:end].strip()
        if chunk:
            chunks.append(chunk)

    for chunk in chunks:
        # Remove promo banners sitting between cards
        chunk_clean = chunk.split("Líbí se vám tyto lety?", 1)[0].strip()
        uncertain: list[str] = []

        # Leg descriptions (exact Czech sentence structure) — check early to verify round-trip card context
        leg_lines = [
            ln.strip()
            for ln in chunk_clean.splitlines()
            if ln.strip().startswith(("Přímý let trvající", "Nepřímý let trvající"))
        ]
        has_roundtrip_legs = (
            len(leg_lines) >= 2
            or ("Odchozí let" in chunk_clean and "Přílet letadla" in chunk_clean)
            or len(SKY_CZ_DUR_RE.findall(chunk_clean)) >= 2
            or len(TIME_RANGE_ANYLINE_RE.findall(chunk_clean)) >= 2
        )

        # Price: strongly prefer explicit TOTAL ("Celkem ... Kč")
        price_amt = None
        currency = None
        price_scope = PriceScope.UNKNOWN.value
        tm = SKY_CZ_TOTAL_RE.search(chunk_clean)
        if tm:
            price_amt = parse_decimal_safe(tm.group(1))
            tok = tm.group(2)
            currency = SYMBOL_TO_ISO.get(tok, tok.upper())
            price_scope = PriceScope.TOTAL_ITINERARY.value
        else:
            # Prefer explicit card option price "Možnost letu N: X Kč" / "nabídek od\nX Kč"
            opt_pm = re.search(
                r"(?i)(?:Možnost letu\s+\d+\s*[:.]?|nabídek\s+od\s*[\r\n]+)\s*([0-9][0-9\s.,\u00a0]*)\s*(Kč|CZK|EUR|€|GBP|£)",
                chunk_clean,
            )
            if opt_pm:
                price_amt = parse_decimal_safe(opt_pm.group(1))
                tok = opt_pm.group(2)
                currency = SYMBOL_TO_ISO.get(tok, tok.upper())
            else:
                price_amt, currency, p_unc = _parse_price(chunk_clean)
                uncertain.extend(p_unc)
            if price_amt is not None:
                if "za cestujícího" in chunk_clean.lower() and not is_single_adult:
                    price_scope = PriceScope.PER_PASSENGER.value
                elif is_single_adult and has_roundtrip_legs and ret_page is not None:
                    # Single-adult round-trip card verified: per-adult price IS the full itinerary total even without "celkem"
                    price_scope = PriceScope.TOTAL_ITINERARY.value
                else:
                    price_scope, s_unc = _parse_price_scope(chunk_clean)
                    uncertain.extend(s_unc)
            else:
                price_scope, s_unc = _parse_price_scope(chunk_clean)
                uncertain.extend(s_unc)

        # Carriers (strip Skyscanner noise such as Searcharter / bullet / Přímý)
        out_m = SKY_CZ_OUT_AIR_RE.search(chunk_clean)
        ret_m = SKY_CZ_RET_AIR_RE.search(chunk_clean)
        out_air = _clean_skyscanner_carrier(out_m.group(1) if out_m else None)
        ret_air = _clean_skyscanner_carrier(ret_m.group(1) if ret_m else None)
        if out_air == "Unknown":
            uncertain.append("outbound_airline")
        if ret_air == "Unknown":
            uncertain.append("return_airline")

        op_m = SKY_CZ_OP_AIR_RE.search(chunk_clean)
        operating = _clean_skyscanner_carrier(op_m.group(1) if op_m else None)

        # Leg descriptions (exact Czech sentence structure or fallback visual card durations)
        leg_lines = [
            ln.strip()
            for ln in chunk_clean.splitlines()
            if ln.strip().startswith(("Přímý let trvající", "Nepřímý let trvající"))
        ]
        out_dur: Optional[int] = None
        ret_dur: Optional[int] = None
        out_stops: Optional[int] = None
        ret_stops: Optional[int] = None

        def parse_cz_leg(line: str) -> tuple[Optional[int], Optional[int]]:
            dm = SKY_CZ_DUR_RE.search(line)
            dur = (int(dm.group(1)) * 60 + (int(dm.group(2)) if dm.group(2) else 0)) if dm else None
            if line.lower().startswith("přímý"):
                stops = 0
            else:
                sm = SKY_CZ_STOPS_COUNT_RE.search(line)
                stops = int(sm.group(1)) if sm else 1
            return dur, stops

        if len(leg_lines) >= 1:
            out_dur, out_stops = parse_cz_leg(leg_lines[0])
        if len(leg_lines) >= 2:
            ret_dur, ret_stops = parse_cz_leg(leg_lines[1])
        if out_dur is None:
            dur_hits = [
                int(dm.group(1)) * 60 + (int(dm.group(2)) if dm.group(2) else 0)
                for dm in SKY_CZ_DUR_RE.finditer(chunk_clean)
            ]
            if len(dur_hits) >= 1:
                out_dur = dur_hits[0]
            if len(dur_hits) >= 2:
                ret_dur = dur_hits[1]
        if out_stops is None:
            out_stops, ret_stops, _ = _parse_stops(chunk_clean)

        # Override stop counts if visual cards show explicit "N mezipřistání"
        vis_stops = [int(m.group(1)) for m in SKY_CZ_STOPS_COUNT_RE.finditer(chunk_clean)]
        if len(vis_stops) >= 1 and (out_stops is None or out_stops > 0):
            out_stops = vis_stops[0]
        if len(vis_stops) >= 2 and (ret_stops is None or ret_stops > 0):
            ret_stops = vis_stops[1]

        total_dur = (out_dur + ret_dur) if (out_dur is not None and ret_dur is not None) else None
        layover_inc = "YES" if total_dur is not None else "UNKNOWN"
        if total_dur is None:
            uncertain.append("total_journey_duration_min")

        # Extract actual IATA codes right after time lines or inline route pairs
        iata_hits = re.findall(r"(?m)^\d{1,2}:\d{2}\s*\n(?:\+\d\s*\n)?([A-Z]{3})\s*$", chunk_clean)
        route_pairs = _extract_route_matches(chunk_clean)
        if len(iata_hits) >= 2:
            origin_act, dest_act = iata_hits[0], iata_hits[1]
        elif route_pairs:
            origin_act, dest_act = route_pairs[0]
        else:
            origin_act = iata_hits[0] if len(iata_hits) == 1 else origin_default
            dest_act = dest_default
            uncertain.append("route_airports (defaulted from search form; verify IST vs SAW)")

        baggage = _parse_baggage(chunk_clean)
        if baggage == BaggageStatus.UNKNOWN.value:
            uncertain.append("baggage_info")

        if not dep_page or not ret_page:
            uncertain.append("dates (defaulted from search form; verify exact departure/return)")

        mismatch, mismatch_reason = _check_airport_mismatch(origin_default, dest_default, origin_act, dest_act)
        if mismatch:
            uncertain.append(f"airport_mismatch ({mismatch_reason})")

        if price_amt is None and out_air == "Unknown":
            unparseable.append(sanitize_text_for_log(chunk_clean, 512))
            continue

        offer = FlightOffer(
            offer_id=f"off_{uuid.uuid4().hex[:12]}",
            search_id=search_id,
            import_batch_id=import_batch_id,
            source_name="Skyscanner",
            capture_date=capture_date,
            input_format="text",
            verification_status=verification_status,
            origin_requested=origin_default,
            destination_requested=dest_default,
            origin_actual=origin_act,
            destination_actual=dest_act,
            airport_mismatch=mismatch,
            airport_mismatch_reason=mismatch_reason,
            departure_date=dep_page,
            return_date=ret_page,
            outbound_airline=out_air,
            return_airline=ret_air,
            operating_airline=operating,
            outbound_flight_numbers=[],
            return_flight_numbers=[],
            outbound_duration_min=out_dur,
            return_duration_min=ret_dur,
            layover_included=layover_inc,
            total_journey_duration_min=total_dur,
            outbound_stops=out_stops,
            return_stops=ret_stops,
            baggage_info=baggage,
            fare_conditions="Unknown",
            passenger_signature=passenger_signature or "Unknown",
            price_original=price_amt,
            currency_original=currency,
            price_scope=price_scope,
            freshness=FreshnessStatus.HISTORICAL.value,
            source_url=safe_default_url,
            source_url_type=eff_url_type,
            uncertain_fields=uncertain,
            needs_review=False,
            raw_excerpt=sanitize_text_for_log(chunk_clean, max_bytes=2048),
            imported_at=utc_now_iso(),
        )
        q_level, q_reasons, needs_rev = classify_offer_quality(offer)
        offer.quality_level = q_level
        offer.quality_reasons = q_reasons
        offer.needs_review = needs_rev
        offers.append(offer)

    return offers, len(chunks), unparseable, warnings


def _parse_durations_and_layover(text: str) -> tuple[Optional[int], Optional[int], Optional[int], str, list[str]]:
    uncertain: list[str] = []
    # Remove layover connection durations like "1 hr AMS" or "50 min BEG" so they are
    # never mistaken for a return leg duration.
    cleaned_for_dur = LAYOVER_AIRPORT_DUR_RE.sub(" ", text)
    matches = []
    for m in DURATION_RE.finditer(cleaned_for_dur):
        hrs = int(m.group(1))
        mins = int(m.group(2)) if m.group(2) else 0
        total = hrs * 60 + mins
        if 20 <= total <= 4320:
            matches.append(total)
    if not matches:
        for m in DURATION_MIN_ONLY_RE.finditer(cleaned_for_dur):
            total = int(m.group(1))
            if 20 <= total <= 4320:
                matches.append(total)

    low = text.lower()
    layover_included = "UNKNOWN"
    if any(k in low for k in ("incl. layover", "including layover", "total duration", "total travel time")):
        layover_included = "YES"
    elif "flight time only" in low:
        layover_included = "NO"

    if len(matches) >= 2:
        out_m, ret_m = matches[0], matches[1]
        if layover_included == "UNKNOWN":
            # Google Flights & Skyscanner leg cards show total leg duration including layovers by default,
            # but we still surface uncertainty if not explicitly labeled.
            uncertain.append("layover_included (confirm both leg durations include layovers)")
            return out_m, ret_m, None, "UNKNOWN", uncertain
        if layover_included == "YES":
            return out_m, ret_m, out_m + ret_m, "YES", uncertain
        uncertain.append("total_journey_duration_min (layovers not included)")
        return out_m, ret_m, None, "NO", uncertain
    if len(matches) == 1:
        uncertain.append("return_duration_min (only one duration found)")
        uncertain.append("total_journey_duration_min")
        return matches[0], None, None, layover_included, uncertain
    uncertain.extend(["outbound_duration_min", "return_duration_min", "total_journey_duration_min"])
    return None, None, None, layover_included, uncertain


def _parse_stops(text: str) -> tuple[Optional[int], Optional[int], list[str]]:
    stops_found: list[int] = []
    for m in re.finditer(r"(?i)(non[\s-]?stop|direct|přímý|bez\s+mezipřistání|aktarmasız|\b\d\s*(?:stops?|přestup\w*|aktarma|transfer\w*))", text):
        token = m.group(1).lower()
        if STOPS_NONSTOP_RE.search(token):
            stops_found.append(0)
        else:
            num_m = STOPS_NUM_RE.search(token)
            if num_m:
                stops_found.append(int(num_m.group(1)))
    if len(stops_found) >= 2:
        return stops_found[0], stops_found[1], []
    if len(stops_found) == 1:
        return stops_found[0], None, ["return_stops (only one leg stops value detected)"]
    return None, None, ["outbound_stops", "return_stops"]


def _split_text_blocks(text: str) -> list[str]:
    """Split multi-offer pasted text cleanly without dropping blocks."""
    # Prefer blank-line or horizontal-rule separators first
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    blocks = [b.strip() for b in re.split(r"\n\s*(?:---+|===+|\n)\s*", normalized) if b.strip()]
    if len(blocks) >= 2:
        return blocks
    # Fallback: split when lines start a new numbered item or clearly contain separate price rows
    lines = [ln.strip() for ln in normalized.splitlines() if ln.strip()]
    price_lines = [
        i
        for i, ln in enumerate(lines)
        if any(p.search(ln) for p in PRICE_PATTERNS)
        and not _PRICE_FEE_LINE_RE.search(ln)
        and not ln.lstrip().startswith("+")
    ]
    if len(price_lines) >= 2 and len(lines) == len(price_lines):
        return lines
    if len(price_lines) >= 2:
        # Group lines ending with or starting with each price line
        grouped: list[str] = []
        start = 0
        for idx in price_lines:
            end = idx + 1
            if end > start:
                grouped.append("\n".join(lines[start:end]))
            start = end
        if start < len(lines):
            grouped.append("\n".join(lines[start:]))
        return grouped
    return [normalized]


_KIWI_ACTION_TAIL_RE = re.compile(r"(?i)^(?:select|book|choose|continue|check|vybrat|rezervovat)$")
_EXPEDIA_ACTION_TAIL_RE = re.compile(
    r"(?i)^(?:roundtrip|round trip|one[- ]?way|per traveler|per person|total price|price unavailable|select)$"
)


def _split_kiwi_blocks(text: str) -> list[str]:
    """Split real Kiwi.com DOM innerText captures into clean sidebar/card blocks."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    # Preserve explicit blank-line separation when already cleanly separated
    blank_blocks = [b.strip() for b in re.split(r"\n\s*\n+", normalized) if b.strip()]
    if len(blank_blocks) >= 2 and all(len(b.splitlines()) <= 22 for b in blank_blocks):
        return blank_blocks

    lines = [ln.strip() for ln in normalized.splitlines() if ln.strip()]
    # If single-newline DOM capture contains explicit Select/Book card terminators or price lines,
    # separate sidebar/chrome lines before card blocks and split cards at each Select/Book/price boundary.
    blocks: list[str] = []
    buf: list[str] = []
    seen_card_signal = False
    for idx, ln in enumerate(lines):
        low = ln.lower()
        # Flush sidebar chunk before first flight duration/time/airline card starts
        if not seen_card_signal and buf and (
            TIME_RANGE_START_RE.match(ln)
            or re.match(r"^\d{1,2}:\d{2}$", ln)
            or ROUTE_RE.search(ln)
        ):
            sidebar_txt = "\n".join(buf).strip()
            if _KIWI_FILTER_SIDEBAR_RE.search(sidebar_txt) or ("bags" in sidebar_txt.lower() and "stops" in sidebar_txt.lower()):
                blocks.append(sidebar_txt)
                buf = []

        if TIME_RANGE_START_RE.match(ln) or ROUTE_RE.search(ln) or DURATION_RE.search(ln) or AIRLINE_RE.search(ln):
            seen_card_signal = True

        buf.append(ln)
        is_price_ln = any(p.search(ln) for p in PRICE_PATTERNS) and not _PRICE_FEE_LINE_RE.search(ln)
        if _KIWI_ACTION_TAIL_RE.match(ln) and any(any(p.search(x) for p in PRICE_PATTERNS) for x in buf):
            blocks.append("\n".join(buf))
            buf = []
            seen_card_signal = False
        elif is_price_ln:
            next_ln = lines[idx + 1] if idx + 1 < len(lines) else ""
            if not _KIWI_ACTION_TAIL_RE.match(next_ln) and "total" not in next_ln.lower() and "for all" not in next_ln.lower():
                blocks.append("\n".join(buf))
                buf = []
                seen_card_signal = False
    if buf:
        blocks.append("\n".join(buf))
    return blocks or _split_text_blocks(normalized)


def _split_expedia_blocks(text: str) -> list[str]:
    """Split real Expedia DOM innerText captures while keeping card context together."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    # Collapse 3-line or 2-line time ranges just like Google Flights
    normalized = re.sub(
        r"(?im)^(\s*\d{1,2}:\d{2}\s*(?:am|pm)?)\s*\n\s*([–—-])\s*\n\s*(\d{1,2}:\d{2}\s*(?:am|pm)?(?:\s*\+\d)?)\b",
        r"\1 \2 \3",
        normalized,
    )
    blank_blocks = [b.strip() for b in re.split(r"\n\s*\n+", normalized) if b.strip()]
    if len(blank_blocks) >= 2 and all(len(b.splitlines()) <= 20 for b in blank_blocks):
        return blank_blocks

    lines = [ln.strip() for ln in normalized.splitlines() if ln.strip()]
    blocks: list[str] = []
    buf: list[str] = []
    for ln in lines:
        if TIME_RANGE_START_RE.match(ln) or _AD_MARKER_RE.match(ln):
            if buf and (any(p.search(x) for x in buf for p in PRICE_PATTERNS) or _AD_MARKER_RE.search("\n".join(buf))):
                blocks.append("\n".join(buf))
                buf = []
        buf.append(ln)
    if buf:
        blocks.append("\n".join(buf))
    return blocks if len(blocks) >= 2 else _split_text_blocks(normalized)


def _extract_flight_numbers(text: str) -> list[str]:
    found: list[str] = []
    for m in FLIGHT_NUM_RE.finditer(text):
        prefix, digits = m.group(1), m.group(2)
        if prefix in NOT_IATA_WORDS or len(digits) < 2:
            continue
        code = f"{prefix}{digits}"
        if code not in found:
            found.append(code)
    return found[:6]


def _check_airport_mismatch(
    origin_req: str,
    dest_req: Optional[str],
    origin_act: Optional[str],
    dest_act: Optional[str],
) -> tuple[bool, Optional[str]]:
    reasons: list[str] = []
    if origin_act and origin_req and origin_act != origin_req:
        reasons.append(f"Origin mismatch: requested {origin_req}, got {origin_act}")
    if dest_act and dest_req and dest_act != dest_req:
        reasons.append(f"Destination mismatch: requested {dest_req}, got {dest_act}")
    if reasons:
        return True, "; ".join(reasons)
    return False, None


_ADDON_FEE_RE = re.compile(
    r"(?i)(?:\+\s*(?:US\$|\$|USD|EUR|€)\s*\d+|save\s+(?:US\$|\$|USD|EUR|€)\s*\d+|(?:US\$|\$|USD|EUR|€)\s*\d+\s*off\b|"
    r"\b(?:carry[- ]on|checked|cabin)?\s*bag(?:gage)?\s*fee\b|\bseat\s+selection\b|\bpriority\s+boarding\b|"
    r"\bupgrade\s+fee\b|\bchange\s+fee\b|\brefundable\s+upgrade\b|\bprice\s+drop\b|\bhotel\s*\+\s*flight\b|"
    r"\bbundle\s*&\s*save\b|\bbook\s+directly\s+on\b|\bcar\s+rental\b)"
)
_AD_MARKER_RE = re.compile(r"(?i)\b(?:expedia\s+ad|kayak\s+ad|sponsored|promoted\s+offer|advertisement)\b")
_KIWI_FILTER_SIDEBAR_RE = re.compile(
    r"(?i)\b(?:cabin\s+baggage|checked\s+baggage|personal\s+item|filter\s+by|sort\s+by|price\s+range|flexible\s+tickets)\b"
)
_ALT_CITY_AIRPORTS = {
    "IST": frozenset({"SAW"}),
    "SAW": frozenset({"IST"}),
    "LHR": frozenset({"LGW", "STN", "LTN", "LCY", "SEN"}),
    "CDG": frozenset({"ORY", "BVA"}),
}


def _is_kiwi_filter_sidebar_block(block: str, has_duration: bool, has_route: bool) -> bool:
    """Detect Kiwi filter sidebar / UI chrome blocks that must never become flight offers."""
    low = block.lower()
    hits = len(_KIWI_FILTER_SIDEBAR_RE.findall(block))
    if hits >= 2 and not (has_duration and has_route):
        return True
    if "bags" in low and "cabin baggage" in low and "checked baggage" in low and ("stops" in low or "any" in low):
        return True
    if any(k in low for k in ("checked baggage", "cabin baggage")) and ("stops" in low and "any" in low) and not has_duration:
        return True
    return False


def _is_ad_or_addon_block(
    block: str,
    source_name: str,
    price_amt: Optional[Any],
    currency: Optional[str],
    has_airline: bool,
    has_route: bool,
    has_duration: bool,
) -> bool:
    """Reject sponsored ads, hotel/car promos, and non-ticket fee/add-on blocks."""
    low = block.lower()
    if source_name in ("KAYAK", "Expedia") and _AD_MARKER_RE.search(block):
        return True
    if any(k in low for k in ("/ night", "/noc", " per night", " za noc", "hotel", "room", "stay", "resort")) and not (has_airline and has_duration):
        return True
    if "guarantee available" in low and not (has_airline or has_route or has_duration):
        return True
    if _ADDON_FEE_RE.search(block) and not (has_route and has_duration):
        return True
    if source_name == "KAYAK" and price_amt is not None and not has_duration:
        # Reject KAYAK baggage/fee chips (e.g. $25, $50, $75) without any flight duration/itinerary context
        try:
            amt_f = float(price_amt)
        except (TypeError, ValueError):
            amt_f = 9999.0
        if amt_f <= 75 and (currency in ("USD", "Unknown", None) or "bag" in low or "fee" in low or "add" in low):
            return True
    if source_name == "Expedia" and re.search(r"(?im)(?:^\s*ad\b|\bsponsored\b)", block):
        return True
    return False


def _detect_multi_leg_alt_airport(
    block: str,
    origin_req: str,
    dest_req: Optional[str],
    route_matches: list[tuple[str, str]],
) -> Optional[str]:
    """Detect alternate airport codes (e.g. SAW when IST was requested) in either outbound or return leg."""
    if not dest_req:
        return None
    alt_codes = _ALT_CITY_AIRPORTS.get(dest_req.upper())
    if not alt_codes:
        return None
    for orig_c, dest_c in route_matches:
        if dest_c.upper() in alt_codes:
            return dest_c.upper()
        if orig_c.upper() in alt_codes:
            return orig_c.upper()
    # Check explicit IATA airport code lines or leg pairs (ignoring "IST vs SAW" notes)
    if "ist vs saw" not in block.lower():
        for code in sorted(alt_codes):
            if re.search(rf"(?m)(?:^|[\s→–\-/>]){code}(?:$|[\s→–\-/<,])", block):
                if origin_req.upper() != code:
                    return code
    return None


def _extract_route_matches(block: str) -> list[tuple[str, str]]:
    """Extract (origin, destination) IATA route pairs from inline, parenthetical, or multi-line DOM cards."""
    matches = [
        (m.group(1), m.group(2))
        for m in ROUTE_RE.finditer(block)
        if m.group(1) not in NOT_IATA_WORDS and m.group(2) not in NOT_IATA_WORDS
    ]
    if not matches:
        for pm in PARENS_ROUTE_RE.finditer(block):
            a, b = pm.group(1), pm.group(2)
            if a not in NOT_IATA_WORDS and b not in NOT_IATA_WORDS and a != b:
                matches.append((a, b))
    if not matches:
        # Multi-line DOM cards (Kiwi / Skyscanner) with standalone 3-letter airport lines
        # e.g. "Prague PRG\n...\nIstanbul IST" or standalone "PRG\n...\nIST"
        standalone_iatas: list[str] = []
        for ln in block.splitlines():
            s = ln.strip()
            m_exact = re.match(r"^(?:\+?1\s+)?([A-Z]{3})$", s)
            m_tail = re.search(r"\b([A-Z]{3})$", s) if not m_exact else None
            tok = m_exact.group(1) if m_exact else (
                m_tail.group(1)
                if (m_tail and len(s.split()) <= 4 and not any(p.search(s) for p in PRICE_PATTERNS))
                else None
            )
            if tok and tok not in NOT_IATA_WORDS:
                if not standalone_iatas or standalone_iatas[-1] != tok:
                    standalone_iatas.append(tok)
        if len(standalone_iatas) >= 2 and standalone_iatas[0] != standalone_iatas[1]:
            matches.append((standalone_iatas[0], standalone_iatas[1]))
            if len(standalone_iatas) >= 4 and standalone_iatas[2] != standalone_iatas[3]:
                matches.append((standalone_iatas[2], standalone_iatas[3]))
    return matches


def _parse_single_text_block(
    block: str,
    source_name: str,
    input_format: str,
    capture_date: str,
    import_batch_id: str,
    search_id: Optional[str],
    origin_default: str,
    dest_default: Optional[str],
    dep_default: Optional[str],
    ret_default: Optional[str],
    passenger_signature: str,
    verification_status: str,
    page_context: Optional[dict[str, Any]] = None,
    source_url_default: Optional[str] = None,
    source_url_type_default: Optional[str] = None,
) -> Optional[FlightOffer]:
    block = _normalize_google_flights_glued_text(block)
    ctx = page_context or {}
    is_gf_card = source_name == "Google Flights" and _is_google_flights_card(block)
    uncertain: list[str] = []

    price_amt, currency, price_unc = _parse_price(block, source_name=source_name)
    uncertain.extend(price_unc)

    airlines = [m.group(1) for m in AIRLINE_RE.finditer(block)]
    dates = DATE_RE.findall(block)
    route_matches = _extract_route_matches(block)

    low_block = block.lower()
    has_duration = bool(DURATION_RE.search(block)) or bool(DURATION_MIN_ONLY_RE.search(block))
    has_fnums = bool(_extract_flight_numbers(block))

    # Reject Kiwi filter sidebar text ("Bags Cabin baggage Checked baggage Stops Any...")
    if source_name == "Kiwi" and _is_kiwi_filter_sidebar_block(block, has_duration, bool(route_matches)):
        return None

    # Reject sponsored ads, hotel/car promos, and non-ticket fee/add-on blocks
    if _is_ad_or_addon_block(
        block,
        source_name=source_name,
        price_amt=price_amt,
        currency=currency,
        has_airline=bool(airlines),
        has_route=bool(route_matches),
        has_duration=has_duration,
    ):
        return None

    # Kiwi requires a real flight card relationship: price + at least 2 itinerary signals
    has_stops_signal = bool(STOPS_NONSTOP_RE.search(block)) or bool(STOPS_NUM_RE.search(block))
    has_time_signal = bool(TIME_RANGE_ANYLINE_RE.search(block)) or len(re.findall(r"(?m)^\d{1,2}:\d{2}\b", block)) >= 2
    if source_name == "Kiwi":
        kiwi_signals = sum([bool(airlines), bool(route_matches), has_duration, has_fnums, has_stops_signal or has_time_signal])
        if price_amt is None or kiwi_signals < 2:
            return None

    # Stricter flight signal requirement: must have price AND (airline OR route_matches OR duration OR flight numbers OR stops)
    has_flight_indicators = bool(airlines) or bool(route_matches) or has_duration or has_fnums or has_stops_signal
    if price_amt is not None and not has_flight_indicators:
        return None  # Stray UI prices like "$524 Show less" without any flight context are rejected

    has_signal = (price_amt is not None) or bool(airlines) or bool(route_matches)
    if not has_signal:
        return None

    operating = "Unknown"
    op_m = re.search(r"(?i)operated by\s+([A-Za-z][A-Za-z0-9 ]{1,30})", block)
    if op_m:
        operating = op_m.group(1).strip().rstrip(".,;")

    # On Google Flights departing-flight cards, comma-separated carriers like
    # "Austrian, Turkish Airlines" belong to the outbound leg, NOT out + return,
    # whereas "Operated by <carrier>" belongs to operating_airline.
    marketing_text = re.sub(r"(?i)operated by\s+[A-Za-z][A-Za-z0-9 ]{1,30}", "", block)
    marketing_airlines = [m.group(1) for m in AIRLINE_RE.finditer(marketing_text)]
    if is_gf_card and marketing_airlines:
        out_air = ", ".join(dict.fromkeys(marketing_airlines))
        ret_air = "Unknown"
        uncertain.append("return_airline (Google Flights departing list shows outbound carrier only)")
    else:
        out_air = airlines[0] if airlines else "Unknown"
        ret_air = airlines[1] if len(airlines) >= 2 else (
            airlines[0]
            if airlines and ("round" in low_block or "return" in low_block or len(route_matches) >= 2 or len(TIME_RANGE_ANYLINE_RE.findall(block)) >= 2)
            else "Unknown"
        )
    if out_air == "Unknown":
        uncertain.append("outbound_airline")
    if ret_air == "Unknown":
        uncertain.append("return_airline")

    origin_act = route_matches[0][0] if route_matches else origin_default
    dest_act = route_matches[0][1] if route_matches else dest_default
    if not route_matches:
        uncertain.append("route_airports (defaulted from search form; verify actual IATA codes e.g. IST vs SAW)")

    if dates:
        dep_date = dates[0]
        ret_date = dates[1] if len(dates) >= 2 else (ctx.get("ret_date") or ret_default)
    elif ctx.get("dep_date"):
        dep_date = ctx["dep_date"]
        ret_date = ctx.get("ret_date") or ret_default
    else:
        dep_date = dep_default
        ret_date = ret_default
        uncertain.append("dates (defaulted from search form; verify exact departure/return)")

    price_scope, scope_unc = _parse_price_scope(block)
    if price_scope == PriceScope.UNKNOWN.value and ctx.get("total_for_all_pax"):
        price_scope = PriceScope.TOTAL_ITINERARY.value
        scope_unc = []
        pax_n = ctx.get("pax_count_hint")
        uncertain.append(f"price_scope (inferred TOTAL_ITINERARY from page header: for {pax_n} passengers; confirm)")
    uncertain.extend(scope_unc)

    out_dur, ret_dur, total_dur, layover_inc, dur_unc = _parse_durations_and_layover(block)
    if is_gf_card and out_dur is not None and ret_dur is None:
        layover_inc = "YES"  # Google Flights leg duration already includes shown layovers
    # KAYAK / Kiwi / Expedia round-trip cards display outbound & return leg durations separately;
    # sum them safely when two leg durations and round-trip indicators exist and not "flight time only".
    if (
        source_name in ("KAYAK", "Kiwi", "Expedia")
        and out_dur is not None
        and ret_dur is not None
        and total_dur is None
        and layover_inc != "NO"
    ):
        has_two_legs = (
            len(TIME_RANGE_ANYLINE_RE.findall(block)) >= 2
            or len(route_matches) >= 2
            or "round trip" in low_block
            or "round-trip" in low_block
            or "roundtrip" in low_block
            or "return" in low_block
        )
        if has_two_legs:
            total_dur = out_dur + ret_dur
            layover_inc = "YES"
            dur_unc = [u for u in dur_unc if not u.startswith("layover_included")]
    uncertain.extend(dur_unc)

    out_stops, ret_stops, stops_unc = _parse_stops(block)
    uncertain.extend(stops_unc)

    baggage = _parse_baggage(block)
    if baggage == BaggageStatus.UNKNOWN.value:
        uncertain.append("baggage_info")

    fnums = _extract_flight_numbers(block)
    out_fnums = [fnums[0]] if fnums else []
    ret_fnums = [fnums[1]] if len(fnums) >= 2 else []

    mismatch, mismatch_reason = _check_airport_mismatch(origin_default, dest_default, origin_act, dest_act)
    if not mismatch:
        alt_found = _detect_multi_leg_alt_airport(block, origin_default, dest_default, route_matches)
        if alt_found:
            mismatch = True
            mismatch_reason = f"Destination mismatch: requested {dest_default}, found {alt_found} in itinerary"
            if dest_act == dest_default:
                dest_act = alt_found
    if mismatch:
        uncertain.append(f"airport_mismatch ({mismatch_reason})")

    # Deduplicate uncertain fields preserving order
    seen_u: set[str] = set()
    clean_unc = [u for u in uncertain if not (u in seen_u or seen_u.add(u))]

    safe_default_url = validate_https_url(source_url_default or "")
    eff_url_type = (
        (source_url_type_default if source_url_type_default in (SourceUrlType.DIRECT_URL.value, SourceUrlType.SEARCH_URL.value) else SourceUrlType.SEARCH_URL.value)
        if safe_default_url
        else SourceUrlType.NONE.value
    )

    offer = FlightOffer(
        offer_id=f"off_{uuid.uuid4().hex[:12]}",
        search_id=search_id,
        import_batch_id=import_batch_id,
        source_name=source_name,
        capture_date=capture_date,
        input_format=input_format,
        verification_status=verification_status,
        origin_requested=origin_default,
        destination_requested=dest_default,
        origin_actual=origin_act,
        destination_actual=dest_act,
        airport_mismatch=mismatch,
        airport_mismatch_reason=mismatch_reason,
        departure_date=dep_date,
        return_date=ret_date,
        outbound_airline=out_air,
        return_airline=ret_air,
        operating_airline=operating,
        outbound_flight_numbers=out_fnums,
        return_flight_numbers=ret_fnums,
        outbound_duration_min=out_dur,
        return_duration_min=ret_dur,
        layover_included=layover_inc,
        total_journey_duration_min=total_dur,
        outbound_stops=out_stops,
        return_stops=ret_stops,
        baggage_info=baggage,
        fare_conditions="Unknown",
        passenger_signature=passenger_signature or "Unknown",
        price_original=price_amt,
        currency_original=currency if currency != "Unknown" else None,
        price_scope=price_scope,
        freshness=FreshnessStatus.HISTORICAL.value,
        source_url=safe_default_url,
        source_url_type=eff_url_type,
        uncertain_fields=clean_unc,
        needs_review=False,
        raw_excerpt=sanitize_text_for_log(block, max_bytes=2048),
        imported_at=utc_now_iso(),
    )
    q_level, q_reasons, needs_rev = classify_offer_quality(offer)
    offer.quality_level = q_level
    offer.quality_reasons = q_reasons
    offer.needs_review = needs_rev
    return offer


def _offer_from_mapping(
    row: dict[str, Any],
    source_name: str,
    input_format: str,
    capture_date: str,
    import_batch_id: str,
    search_id: Optional[str],
    origin_default: str,
    dest_default: Optional[str],
    dep_default: Optional[str],
    ret_default: Optional[str],
    passenger_signature: str,
    verification_status: str,
    source_url_default: Optional[str] = None,
    source_url_type_default: Optional[str] = None,
) -> Optional[FlightOffer]:
    lower_row = {str(k).strip().lower(): v for k, v in row.items()}
    uncertain: list[str] = []

    def get_any(*keys: str) -> Any:
        for k in keys:
            val = lower_row.get(k)
            if val is not None and str(val).strip() != "":
                return val
        return None

    price_raw = get_any("price", "price_original", "total_price", "fare", "amount")
    price_amt = parse_decimal_safe(price_raw)
    if price_amt is None:
        uncertain.append("price_original")

    cur_raw = get_any("currency", "currency_original", "curr")
    currency = str(cur_raw).strip().upper() if cur_raw else None
    if not currency or not re.match(r"^[A-Z]{3}$", currency):
        currency = None
        uncertain.append("currency_original")

    scope_raw = str(get_any("price_scope", "scope") or "").strip().upper()
    if scope_raw in (PriceScope.TOTAL_ITINERARY.value, PriceScope.PER_PASSENGER.value):
        price_scope = scope_raw
    else:
        price_scope = PriceScope.UNKNOWN.value
        uncertain.append("price_scope")

    def opt_iata(val: Any, fallback: Optional[str], field: str) -> Optional[str]:
        if val is None or str(val).strip() == "":
            return fallback
        try:
            return validate_iata(str(val), field)
        except ValueError:
            uncertain.append(f"{field} (invalid IATA {val!r})")
            return fallback

    origin_act = opt_iata(get_any("origin", "origin_actual", "from"), origin_default, "origin_actual")
    dest_act = opt_iata(get_any("destination", "destination_actual", "to"), dest_default, "destination_actual")

    def opt_date(val: Any, fallback: Optional[str], field: str) -> Optional[str]:
        if val is None or str(val).strip() == "":
            return fallback
        try:
            return parse_iso_date(str(val), field).isoformat()
        except ValueError:
            uncertain.append(f"{field} (invalid date {val!r})")
            return fallback

    dep_date = opt_date(get_any("departure_date", "depart_date", "outbound_date"), dep_default, "departure_date")
    ret_date = opt_date(get_any("return_date", "inbound_date"), ret_default, "return_date")

    def opt_int(val: Any) -> Optional[int]:
        if val is None or str(val).strip() == "":
            return None
        try:
            iv = int(str(val).strip())
            return iv if iv >= 0 else None
        except ValueError:
            return None

    out_dur = opt_int(get_any("outbound_duration_min", "duration_out_min", "outbound_minutes"))
    ret_dur = opt_int(get_any("return_duration_min", "duration_ret_min", "return_minutes"))
    layover_raw = str(get_any("layover_included") or "UNKNOWN").strip().upper()
    layover_inc = layover_raw if layover_raw in ("YES", "NO") else "UNKNOWN"
    total_dur = opt_int(get_any("total_journey_duration_min", "total_duration_min"))
    if total_dur is None and out_dur is not None and ret_dur is not None and layover_inc == "YES":
        total_dur = out_dur + ret_dur
    if total_dur is None:
        uncertain.append("total_journey_duration_min")

    out_air = str(get_any("outbound_airline", "airline") or "Unknown").strip()
    ret_air = str(get_any("return_airline", "airline") or "Unknown").strip()
    op_air = str(get_any("operating_airline") or "Unknown").strip()
    if out_air == "Unknown":
        uncertain.append("outbound_airline")

    out_stops = opt_int(get_any("outbound_stops", "stops"))
    ret_stops = opt_int(get_any("return_stops"))

    bag_raw = str(get_any("baggage_info", "baggage") or "UNKNOWN").strip().upper()
    baggage = bag_raw if bag_raw in {b.value for b in BaggageStatus} else BaggageStatus.UNKNOWN.value

    fare_cond = str(get_any("fare_conditions", "fare_type") or "Unknown").strip()
    pax_sig = str(get_any("passenger_signature", "passengers") or passenger_signature or "Unknown").strip()

    explicit_safe_url = validate_https_url(str(get_any("source_url", "url") or ""))
    fallback_safe_url = validate_https_url(source_url_default or "")
    if explicit_safe_url:
        safe_url = explicit_safe_url
        url_type = SourceUrlType.DIRECT_URL.value
    elif fallback_safe_url:
        safe_url = fallback_safe_url
        url_type = (
            source_url_type_default
            if source_url_type_default in (SourceUrlType.DIRECT_URL.value, SourceUrlType.SEARCH_URL.value)
            else SourceUrlType.SEARCH_URL.value
        )
    else:
        safe_url = None
        url_type = SourceUrlType.NONE.value

    out_fn_raw = get_any("outbound_flight_numbers", "outbound_flight_number")
    ret_fn_raw = get_any("return_flight_numbers", "return_flight_number")
    out_fnums = [x.strip() for x in (out_fn_raw if isinstance(out_fn_raw, list) else str(out_fn_raw or "").split(",")) if x.strip()]
    ret_fnums = [x.strip() for x in (ret_fn_raw if isinstance(ret_fn_raw, list) else str(ret_fn_raw or "").split(",")) if x.strip()]

    mismatch, mismatch_reason = _check_airport_mismatch(origin_default, dest_default, origin_act, dest_act)
    if mismatch:
        uncertain.append(f"airport_mismatch ({mismatch_reason})")

    row_src = str(get_any("source", "source_name") or source_name).strip()

    offer = FlightOffer(
        offer_id=f"off_{uuid.uuid4().hex[:12]}",
        search_id=search_id,
        import_batch_id=import_batch_id,
        source_name=row_src,
        capture_date=capture_date,
        input_format=input_format,
        verification_status=verification_status,
        origin_requested=origin_default,
        destination_requested=dest_default,
        origin_actual=origin_act,
        destination_actual=dest_act,
        airport_mismatch=mismatch,
        airport_mismatch_reason=mismatch_reason,
        departure_date=dep_date,
        return_date=ret_date,
        outbound_airline=out_air,
        return_airline=ret_air,
        operating_airline=op_air,
        outbound_flight_numbers=out_fnums,
        return_flight_numbers=ret_fnums,
        outbound_duration_min=out_dur,
        return_duration_min=ret_dur,
        layover_included=layover_inc,
        total_journey_duration_min=total_dur,
        outbound_stops=out_stops,
        return_stops=ret_stops,
        baggage_info=baggage,
        fare_conditions=fare_cond,
        passenger_signature=pax_sig,
        price_original=price_amt,
        currency_original=currency,
        price_scope=price_scope,
        freshness=FreshnessStatus.HISTORICAL.value,
        source_url=safe_url,
        source_url_type=url_type,
        uncertain_fields=uncertain,
        needs_review=False,
        raw_excerpt=sanitize_text_for_log(json.dumps(row, ensure_ascii=False), max_bytes=2048),
        imported_at=utc_now_iso(),
    )
    q_level, q_reasons, needs_rev = classify_offer_quality(offer)
    offer.quality_level = q_level
    offer.quality_reasons = q_reasons
    offer.needs_review = needs_rev
    return offer


def parse_smart_import(
    raw_content: str,
    input_format: str,
    source_hint: Optional[str],
    capture_date: str,
    import_batch_id: str,
    search_id: Optional[str] = None,
    origin_default: str = "PRG",
    dest_default: Optional[str] = None,
    dep_default: Optional[str] = None,
    ret_default: Optional[str] = None,
    passenger_signature: str = "Unknown",
    verification_status: str = VerificationStatus.USER_ENTERED.value,
    source_url_default: Optional[str] = None,
    source_url_type_default: Optional[str] = None,
) -> tuple[list[FlightOffer], ParseReconciliation]:
    """Parse pasted/uploaded text, HTML, CSV, or JSON into normalized FlightOffers with reconciliation."""
    fmt = (input_format or "auto").strip().lower()
    content = (raw_content or "").strip()
    if not content:
        return [], ParseReconciliation(
            source_detected=source_hint or "Unknown",
            input_format=fmt,
            candidate_blocks_detected=0,
            parsed_offers_count=0,
            needs_review_count=0,
            unparseable_blocks=[],
            warnings=["Input content was empty."],
        )

    if fmt == "auto":
        if content.startswith("{") or content.startswith("["):
            fmt = "json"
        elif "<div" in content.lower() or "<table" in content.lower() or "<html" in content.lower() or "<li" in content.lower():
            fmt = "html"
        elif "," in content.splitlines()[0] and any(h in content.splitlines()[0].lower() for h in ("price", "airline", "origin", "destination")):
            fmt = "csv"
        else:
            fmt = "text"

    source_detected = detect_source(content, source_hint)
    offers: list[FlightOffer] = []
    unparseable: list[str] = []
    warnings: list[str] = []
    candidates = 0

    if fmt == "json":
        try:
            payload = json.loads(content)
            items = payload if isinstance(payload, list) else (payload.get("offers", [payload]) if isinstance(payload, dict) else [])
            candidates = len(items)
            for item in items:
                if not isinstance(item, dict):
                    unparseable.append(sanitize_text_for_log(str(item), 512))
                    continue
                offer = _offer_from_mapping(
                    item, source_detected, "json", capture_date, import_batch_id,
                    search_id, origin_default, dest_default, dep_default, ret_default,
                    passenger_signature, verification_status,
                    source_url_default=source_url_default,
                    source_url_type_default=source_url_type_default,
                )
                if offer:
                    offers.append(offer)
                else:
                    unparseable.append(sanitize_text_for_log(json.dumps(item), 512))
        except json.JSONDecodeError as exc:
            candidates = 1
            unparseable.append(sanitize_text_for_log(content, 512))
            warnings.append(f"Invalid JSON syntax: {exc.msg} at line {exc.lineno}")

    elif fmt == "csv":
        reader = csv.DictReader(io.StringIO(content))
        if not reader.fieldnames:
            candidates = 1
            unparseable.append(sanitize_text_for_log(content, 512))
            warnings.append("CSV header row missing or unreadable.")
        else:
            for row in reader:
                if not any((v or "").strip() for v in row.values()):
                    continue
                candidates += 1
                offer = _offer_from_mapping(
                    row, source_detected, "csv", capture_date, import_batch_id,
                    search_id, origin_default, dest_default, dep_default, ret_default,
                    passenger_signature, verification_status,
                    source_url_default=source_url_default,
                    source_url_type_default=source_url_type_default,
                )
                if offer:
                    offers.append(offer)
                else:
                    unparseable.append(sanitize_text_for_log(str(row), 512))

    elif fmt == "html":
        plain = strip_html_safely(content)
        warnings.append("HTML was sanitized (scripts, styles, tags removed) before extraction.")
        blocks = _split_text_blocks(plain)
        candidates = len(blocks)
        for blk in blocks:
            offer = _parse_single_text_block(
                blk, source_detected, "html", capture_date, import_batch_id,
                search_id, origin_default, dest_default, dep_default, ret_default,
                passenger_signature, verification_status,
                source_url_default=source_url_default,
                source_url_type_default=source_url_type_default,
            )
            if offer:
                offers.append(offer)
            else:
                unparseable.append(sanitize_text_for_log(blk, 512))

    else:
        if source_detected == "Skyscanner" and "Možnost letu " in content:
            sc_offers, sc_candidates, sc_unparseable, sc_warnings = _parse_skyscanner_cz_full_page(
                content, capture_date, import_batch_id, search_id,
                origin_default, dest_default, dep_default, ret_default,
                passenger_signature, verification_status,
                source_url_default=source_url_default,
                source_url_type_default=source_url_type_default,
            )
            offers.extend(sc_offers)
            candidates = sc_candidates
            unparseable.extend(sc_unparseable)
            warnings.extend(sc_warnings)
        else:
            page_context = _extract_google_flights_page_context(content) if source_detected == "Google Flights" else None
            if source_detected == "Google Flights":
                raw_blocks = _split_google_flights_blocks(content)
            elif source_detected == "Kiwi":
                raw_blocks = _split_kiwi_blocks(content)
            elif source_detected == "Expedia":
                raw_blocks = _split_expedia_blocks(content)
            else:
                raw_blocks = _split_text_blocks(content)
            filtered_blocks: list[str] = []
            skipped_chrome = 0
            for blk in raw_blocks:
                if source_detected == "Google Flights" and _is_page_chrome_block(blk):
                    skipped_chrome += 1
                    continue
                filtered_blocks.append(blk)
            if skipped_chrome > 0:
                warnings.append(
                    f"Detected full-page Google Flights paste: skipped {skipped_chrome} non-offer header/footer/promo section(s)."
                )
            candidates = len(filtered_blocks)
            for blk in filtered_blocks:
                offer = _parse_single_text_block(
                    blk, source_detected, "text", capture_date, import_batch_id,
                    search_id, origin_default, dest_default, dep_default, ret_default,
                    passenger_signature, verification_status,
                    page_context=page_context,
                    source_url_default=source_url_default,
                    source_url_type_default=source_url_type_default,
                )
                if offer:
                    offers.append(offer)
                else:
                    unparseable.append(sanitize_text_for_log(blk, 512))

    needs_review_count = sum(1 for o in offers if o.needs_review)
    if unparseable:
        warnings.append(
            f"{len(unparseable)} candidate block(s) could not be parsed automatically and were preserved for review."
        )

    recon = ParseReconciliation(
        source_detected=source_detected,
        input_format=fmt,
        candidate_blocks_detected=candidates,
        parsed_offers_count=len(offers),
        needs_review_count=needs_review_count,
        unparseable_blocks=unparseable,
        warnings=warnings,
    )
    return offers, recon
