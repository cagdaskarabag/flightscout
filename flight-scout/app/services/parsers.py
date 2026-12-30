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
# Use horizontal whitespace only so trailing digits on a previous line (e.g. "1\n0\nCZK 6,045")
# can never merge across newlines into a bogus price.
_HS = r"[ \t\u00a0\u202f]"
PRICE_PATTERNS = [
    re.compile(rf"(?i)\b(CZK|EUR|USD|CAD|AUD|GBP|TRY|PLN|CHF|HUF){_HS}*([0-9][0-9 \t.,\u00a0\u202f]*)"),
    re.compile(rf"(?i)(US\$|CA\$|AU\$){_HS}*([0-9][0-9 \t.,\u00a0\u202f]*)"),
    re.compile(rf"(?i)([0-9][0-9 \t.,\u00a0\u202f]*){_HS}*(CZK|EUR|USD|CAD|AUD|GBP|TRY|PLN|CHF|HUF|Kč|€|£)\b"),
    re.compile(rf"(€|£|Kč){_HS}*([0-9][0-9 \t.,\u00a0\u202f]*)"),
    re.compile(r"(\$)([0-9][0-9 \t.,\u00a0\u202f]*)"),  # ambiguous dollar flagged as uncertain!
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
    "American Airlines",
    "Delta Air Lines",
    "Delta",
    "United Airlines",
    "United",
    "JetBlue Airways",
    "JetBlue",
    "Alaska Airlines",
    "Alaska",
    "Southwest Airlines",
    "Southwest",
    "Spirit Airlines",
    "Spirit",
    "Frontier Airlines",
    "Frontier",
    "Allegiant Air",
    "Allegiant",
    "Sun Country Airlines",
    "Sun Country",
    "Breeze Airways",
    "Breeze",
    "Hawaiian Airlines",
    "Avelo Airlines",
    "Avelo",
    "SkyWest",
    "Air Canada",
    "WestJet",
    "Porter Airlines",
    "Flair Airlines",
    "Aeromexico",
    "Volaris",
    "VivaAerobus",
    "Virgin Atlantic",
    "Aer Lingus",
    "Icelandair",
    "Copa Airlines",
    "Avianca",
    "LATAM",
    "Jetstar",
    "Scoot",
    "AirAsia",
    "ZIPAIR",
]


def _airline_pattern_token(name: str) -> str:
    if name == "United":
        return r"United(?!\s+(?:States|Kingdom|Arab|Nations)\b)"
    if name == "Spirit":
        return r"Spirit(?!\s+(?:of|level)\b)"
    if name == "Alaska":
        return r"Alaska(?!\s+(?:time|zone|cruise)\b)"
    if name == "Breeze":
        return r"Breeze(?=\s+Airways\b|\b)"
    return re.escape(name)


AIRLINE_RE = re.compile(
    r"(?i)\b(" + "|".join(_airline_pattern_token(a) for a in sorted(KNOWN_AIRLINES, key=len, reverse=True)) + r")\b"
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


_EXPLICIT_TOTAL_PRICE_LINE_RE = re.compile(
    r"(?i)\b(?:total(?:\s+price)?|round[\s-]?trip\s+total|celkem|celkov[áa]\s+cena|toplam)\b"
)
_PER_PERSON_SLASH_LINE_RE = re.compile(
    r"(?i)(?:/\s*(?:person|passenger|adult|traveler|traveller|pax)|\bper\s+(?:person|passenger|adult|traveler|traveller|pax)\b|\bpp\b)"
)
_HEADER_ISO_CURRENCY_RE = re.compile(
    r"(?m)^\s*(CZK|EUR|USD|CAD|AUD|GBP|TRY|PLN|CHF|HUF)(?:\s*[•·|].*)?\s*$"
)
_KAYAK_PROGRESS_RE = re.compile(r"(?i)\b([0-9]{1,2})%\s*complete\b")


def _parse_price(
    text: str,
    source_name: Optional[str] = None,
    page_currency: Optional[str] = None,
    prefer_total: bool = False,
) -> tuple[Optional[Any], Optional[str], list[str], bool]:
    """Extract main ticket price while skipping ancillary bag/seat/discount fee chips.

    Returns (amount, currency_iso_or_None, uncertain_notes, matched_explicit_total).
    If prefer_total=True and the block contains an explicit '<price> total' line
    (e.g. KAYAK '$122 / person\\n$243 total'), prefer that total over per-person price.
    Bare '$' resolves to page_currency ONLY when explicitly declared in a full-page header.
    """
    # Track (start, end, amt, cur, unc, is_explicit_total, is_per_person, is_prefix, cur_span)
    candidates: list[tuple[int, int, Any, Optional[str], list[str], bool, bool, bool, tuple[int, int]]] = []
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
            if m.re.pattern.startswith(r"(\$)"):
                prev2 = text[max(0, m.start() - 2) : m.start()].upper()
                if prev2 in ("US", "CA", "AU"):
                    continue
            amt, cur, unc = _match_price_token(m, source_name)
            if amt is None:
                continue
            if cur is None and page_currency and re.match(r"^[A-Z]{3}$", page_currency):
                cur = page_currency
                unc = [u for u in unc if "ambiguous '$'" not in u]
                unc.append(f"currency_original (resolved '$' from explicit same-page '{page_currency}' header; confirm)")
            g1 = m.group(1)
            is_prefix = bool(g1 == "$" or g1.upper() in SYMBOL_TO_ISO or g1 in SYMBOL_TO_ISO or (g1.isalpha() and len(g1) == 3))
            cur_span = m.span(1) if is_prefix else m.span(2)
            is_explicit_total = bool(_EXPLICIT_TOTAL_PRICE_LINE_RE.search(line_txt)) and not bool(
                _PER_PERSON_SLASH_LINE_RE.search(line_txt)
            )
            is_per_person = bool(_PER_PERSON_SLASH_LINE_RE.search(line_txt))
            candidates.append((m.start(), m.end(), amt, cur, unc, is_explicit_total, is_per_person, is_prefix, cur_span))
    if candidates:
        # Discard suffix matches whose currency token is already claimed by a prefix price match
        # (prevents "10 CZK 6,045" from mis-parsing as 10 CZK instead of 6,045 CZK).
        prefix_cur_spans = [c[8] for c in candidates if c[7]]
        if prefix_cur_spans:
            candidates = [
                c
                for c in candidates
                if c[7] or not any(c[8][0] < ps[1] and c[8][1] > ps[0] for ps in prefix_cur_spans)
            ]
        candidates.sort(key=lambda c: c[0])
        if prefer_total:
            total_cands = [c for c in candidates if c[5]]
            if total_cands:
                # Prefer unambiguous currency match first; take earliest clean total
                explicit_cur_totals = [c for c in total_cands if c[3] is not None]
                chosen = explicit_cur_totals[0] if explicit_cur_totals else total_cands[0]
                _, _, amt, cur, unc, _, _, _, _ = chosen
                return amt, cur, unc, True
        # Prefer unambiguous currency when two patterns hit the same numeric span
        same_pos = [c for c in candidates if c[0] == candidates[0][0]]
        explicit_cur = [c for c in same_pos if c[3] is not None]
        chosen = explicit_cur[0] if explicit_cur else candidates[0]
        _, _, amt, cur, unc, is_tot, _, _, _ = chosen
        return amt, cur, unc, is_tot

    # Fallback: no non-fee price matched
    return None, None, ["price_original", "currency_original"], False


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
    if (offer.currency_original or "").strip().upper() in ("", "UNKNOWN"):
        critical_reasons.append("Unknown or ambiguous currency (e.g. bare '$')")
    if (offer.price_scope or "").strip().upper() == PriceScope.UNKNOWN.value:
        critical_reasons.append("Price scope unverified (UNKNOWN total vs per-passenger)")
    if offer.airport_mismatch:
        critical_reasons.append(offer.airport_mismatch_reason or "Airport mismatch vs requested route")
    if not offer.origin_actual or not offer.destination_actual:
        critical_reasons.append("Origin or destination airport missing")

    if (offer.passenger_signature or "").strip().upper() in ("", "UNKNOWN"):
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


_FOR_N_PAX_RE = re.compile(r"(?i)\bfor\s+(\d+)\s+(?:passengers?|adults?|travelers?|travellers?)\b")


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
                "/ person",
                "/adult",
                "/ adult",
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
    if (
        any(
            k in low
            for k in (
                "total",
                "for all",
                "round trip total",
                "total price",
                "celkem",
                "celková cena",
                "celkova cena",
                "toplam",
            )
        )
        or _FOR_N_PAX_RE.search(text)
    ):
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
    r"\blayover[ \t]+\d{1,2}[ \t]*(?:h|hr|hrs)(?:[ \t]*\d{1,2}[ \t]*(?:m|min))?\b|"
    r"\b\d{1,2}[ \t]*(?:h|hr|hrs)(?:[ \t]*\d{1,2}[ \t]*(?:m|min))?[ \t]+layover\b|"
    r"\b\d{1,3}[ \t]*min[ \t]+layover\b"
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
    r"(?i)prices include required taxes\s*\+\s*fees\s+for\s+(\d+)\s+(?:passengers?|adults?)"
)


_GLUED_AIRLINE_ALT = "|".join(re.escape(a) for a in sorted(KNOWN_AIRLINES, key=len, reverse=True) if len(a) >= 4)
_GLUED_AIRLINE_PAIR_RE = re.compile(rf"({_GLUED_AIRLINE_ALT})(?=(?:{_GLUED_AIRLINE_ALT}))")


def _normalize_google_flights_glued_text(text: str) -> str:
    """Fix glued DOM-copy tokens like 'KLMOperated by German Airways' and 'VuelingIberia'."""
    out = re.sub(r"(?i)(?<=[A-Za-z])(Operated by)\b", r" \1", text)
    out = _GLUED_AIRLINE_PAIR_RE.sub(r"\1 ", out)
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


_PAX_SIG_COUNT_RE = re.compile(r"^A(\d+)\|C(\d+)\[[^\]]*\]\|IL(\d+)\|IS(\d+)$")


def _passenger_total_from_signature(sig: Optional[str]) -> Optional[int]:
    """Return total traveler count from canonical passenger_signature, or None if unknown."""
    if not sig:
        return None
    m = _PAX_SIG_COUNT_RE.match(sig.strip())
    if not m:
        return None
    return int(m.group(1)) + int(m.group(2)) + int(m.group(3)) + int(m.group(4))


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
SKY_CZ_TOTAL_RE = re.compile(
    r"(?i)\b(?:celkem|celkov[áa]\s+cena)\s+([0-9][0-9\s.,\u00a0]*)\s*(Kč|CZK|EUR|€|GBP|£)\b"
)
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
                price_amt, currency, p_unc, _ = _parse_price(chunk_clean)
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


_KIWI_PROMO_LINE_RE = re.compile(
    r"(?i)^(?:kiwi\.com\s+guarantee|ai\s+mode|new\s+ways\s+to\s+pay\s+for\s+your\s+flights|"
    r"pricing\s+table|price\s+trends|feedback|the\s+ultimate\s+travel\s+package)$"
)
_KAYAK_CHROME_HEADER_END_RE = re.compile(
    r"(?im)^(?:go\s+to\s+next\s+result|find\s+great\s+deals\s+on\s+flights|compare\s+flights\s+once)\b"
)
_KAYAK_FOOTER_RE = re.compile(
    r"(?im)^(?:find\s+stays|drive\s+around\s+in\s+|find\s+cars|compare\s+vs\.\s+kayak)\b"
)
_EXPEDIA_HEADER_END_RE = re.compile(
    r"(?im)^(?:latest\s+arrival|earliest\s+arrival|latest\s+departure|how\s+our\s+sort\s+order)\b"
)


def _collapse_multiline_tokens(text: str) -> str:
    """Join 3-line/2-line time ranges and 'PRG\\n-\\nSAW' airport pairs from DOM innerText."""
    out = re.sub(
        r"(?im)^(\s*\d{1,2}:\d{2}\s*(?:am|pm)?)\s*\n\s*([–—-])\s*\n\s*(\d{1,2}:\d{2}\s*(?:am|pm)?(?:\s*\+\d)?)\b",
        r"\1 \2 \3",
        text,
    )
    out = re.sub(
        r"(?im)^(\s*\d{1,2}:\d{2}\s*(?:am|pm)?\s*[–—-])\s*\n\s*(\d{1,2}:\d{2}\s*(?:am|pm)?(?:\s*\+\d)?)\b",
        r"\1 \2",
        out,
    )
    out = re.sub(r"(?m)^(\s*[A-Z]{3})\s*\n\s*([–—-])\s*\n\s*([A-Z]{3})\s*$", r"\1 \2 \3", out)
    return out


def _extract_header_page_currency(text: str, stop_markers: tuple[str, ...]) -> Optional[str]:
    """Extract an explicit standalone ISO currency line from a full-page header section only."""
    low = text.lower()
    cut = min(len(text), 1500)
    for m in stop_markers:
        idx = low.find(m)
        if idx != -1 and idx < cut:
            cut = idx
    header = text[:cut]
    # Only trust header currency when it looks like a full-page capture (not a standalone card)
    if len(header.splitlines()) < 3:
        return None
    hm = _HEADER_ISO_CURRENCY_RE.search(header)
    if hm:
        return hm.group(1).upper()
    return None


def _extract_kayak_page_context(text: str) -> dict[str, Any]:
    ctx: dict[str, Any] = {
        "page_currency": _extract_header_page_currency(
            text, ("filter flights", "go to next result", "go to price section", "stops\n")
        ),
        "loading_pct": None,
        "has_fullpage_header": bool(
            re.search(
                r"(?im)^(?:edit\s+search\s+form|filter\s+flights|go\s+to\s+next\s+result|go\s+to\s+previous\s+result)\b",
                text[:2500],
            )
        ),
    }
    pm = _KAYAK_PROGRESS_RE.search(text[:2000])
    if pm:
        ctx["loading_pct"] = int(pm.group(1))
    return ctx


def _extract_expedia_page_context(text: str) -> dict[str, Any]:
    has_chrome = any(
        m in text[:2500].lower()
        for m in ("skip to main content", "filter by", "change your search", "select your departure")
    )
    return {
        "page_currency": _extract_header_page_currency(
            text, ("filter by", "stops\n", "select your departure", "sort by")
        )
        if has_chrome
        else None,
    }


def _split_kiwi_blocks(text: str) -> list[str]:
    """Split real Kiwi.com DOM innerText captures into clean sidebar/card blocks."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    # Real full-page Kiwi DOM captures repeat 'Outbound' per flight card with internal blank lines
    # around 'PRG / Direct / IST', 'Guarantee available / +1,207 Kc', '9,309 Kc', 'for 2 passengers', 'Select'.
    outbound_hits = list(re.finditer(r"(?im)^outbound\s*$", normalized))
    if outbound_hits and any(
        m in normalized.lower() for m in ("inbound", "select", "for 2 passengers", "for 1 passenger", "guarantee available")
    ):
        blocks: list[str] = []
        header = normalized[: outbound_hits[0].start()].strip()
        if header:
            blocks.append(header)
        footer_cut = len(normalized)
        for marker in ("\nPricing table", "\nPrice trends", "\nFeedback"):
            idx = normalized.find(marker, outbound_hits[-1].start())
            if idx != -1 and idx < footer_cut:
                footer_cut = idx
        for i, m in enumerate(outbound_hits):
            end = outbound_hits[i + 1].start() if i + 1 < len(outbound_hits) else footer_cut
            chunk = normalized[m.start() : end].strip()
            if not chunk:
                continue
            # Truncate mid-feed promo banners (AI Mode / Kiwi.com Guarantee / New ways to pay)
            lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]
            card_lines: list[str] = []
            for ln in lines:
                card_lines.append(ln)
                if _KIWI_ACTION_TAIL_RE.match(ln):
                    break
            card_txt = "\n".join(card_lines).strip()
            if card_txt:
                blocks.append(card_txt)
        return blocks

    # Preserve explicit blank-line separation for simpler pasted snippets without 'Outbound' headers
    blank_blocks = [b.strip() for b in re.split(r"\n\s*\n+", normalized) if b.strip()]
    if len(blank_blocks) >= 2 and all(len(b.splitlines()) <= 22 for b in blank_blocks):
        return blank_blocks

    lines = [ln.strip() for ln in normalized.splitlines() if ln.strip()]
    blocks = []
    buf: list[str] = []
    seen_card_signal = False
    for idx, ln in enumerate(lines):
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
            if not _KIWI_ACTION_TAIL_RE.match(next_ln) and "total" not in next_ln.lower() and "for all" not in next_ln.lower() and "for " not in next_ln.lower():
                blocks.append("\n".join(buf))
                buf = []
                seen_card_signal = False
    if buf:
        blocks.append("\n".join(buf))
    return blocks or _split_text_blocks(normalized)


def _split_kayak_blocks(text: str) -> list[str]:
    """Split real KAYAK DOM innerText captures into header chrome + individual flight cards.

    Preserves single-line loading/ad test inputs as one block so noise filters reject them.
    """
    normalized = _collapse_multiline_tokens(text.replace("\r\n", "\n").replace("\r", "\n").strip())
    if not normalized:
        return []

    has_fullpage_markers = bool(_KAYAK_CHROME_HEADER_END_RE.search(normalized)) or bool(
        re.search(r"(?im)^(?:go\s+to\s+previous\s+result|view\s+deal|select)\s*$", normalized)
    )
    if not has_fullpage_markers:
        return _split_text_blocks(normalized)

    # Cut off hotels/cars/footer below results so hotel prices never leak in
    fm = _KAYAK_FOOTER_RE.search(normalized)
    body = normalized[: fm.start()].strip() if fm else normalized

    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    blocks: list[str] = []
    buf: list[str] = []
    seen_results_start = False

    def flush() -> None:
        if buf:
            joined = "\n".join(buf).strip()
            if joined:
                blocks.append(joined)
            buf.clear()

    for ln in lines:
        low = ln.lower()
        # Flush header/sidebar chrome once results navigation starts
        if not seen_results_start and _KAYAK_CHROME_HEADER_END_RE.match(ln):
            flush()
            seen_results_start = True
            continue
        if seen_results_start and low in (
            "go to next result",
            "go to previous result",
            "go to price section",
            "go to result details",
            "compare flights once the results have fully loaded.",
        ):
            flush()
            continue
        # Start a new card if we hit a new departure time range after a price/Select/View deal
        if TIME_RANGE_START_RE.match(ln) and buf:
            buf_txt = "\n".join(buf)
            if (
                re.search(r"(?im)^(?:select|view\s+deal)$", buf_txt)
                or (
                    any(p.search(buf_txt) for p in PRICE_PATTERNS)
                    and len(TIME_RANGE_ANYLINE_RE.findall(buf_txt)) >= 2
                )
                or _AD_MARKER_RE.search(buf_txt)
            ):
                flush()
                seen_results_start = True
        buf.append(ln)
        if seen_results_start and low in ("select", "view deal"):
            flush()
    flush()
    return blocks if len(blocks) >= 2 else _split_text_blocks(normalized)


_EXPEDIA_CARD_START_RE = re.compile(
    r"(?i)^(?:(?:cheapest|fastest|best|recommended|earliest|shortest),\s+)?select\s+.+?\s+flight,\s+departing\s+at\s+"
)
_EXPEDIA_BUNDLE_PROMO_RE = re.compile(r"(?i)^(?:bundle\s*&\s*save\b|save\s+up\s+to\s+[\$€£])")


def _split_expedia_results_lines(results_part: str) -> list[str]:
    """Split Expedia results text into individual flight cards cleanly."""
    res_lines = [ln.strip() for ln in results_part.splitlines() if ln.strip()]
    has_a11y_cards = any(_EXPEDIA_CARD_START_RE.match(ln) for ln in res_lines)
    blocks: list[str] = []
    buf: list[str] = []
    if has_a11y_cards:
        skip_promo = False
        for ln in res_lines:
            if _EXPEDIA_CARD_START_RE.match(ln):
                if buf:
                    blocks.append("\n".join(buf))
                    buf = []
                skip_promo = False
                buf.append(ln)
                continue
            if _EXPEDIA_BUNDLE_PROMO_RE.match(ln):
                if buf:
                    blocks.append("\n".join(buf))
                    buf = []
                skip_promo = True
                continue
            if skip_promo:
                continue
            if buf:
                buf.append(ln)
        if buf:
            blocks.append("\n".join(buf))
        return blocks

    for ln in res_lines:
        if (TIME_RANGE_START_RE.match(ln) or _AD_MARKER_RE.match(ln)) and buf:
            joined_buf = "\n".join(buf)
            if any(p.search(joined_buf) for p in PRICE_PATTERNS) or _AD_MARKER_RE.search(joined_buf):
                blocks.append(joined_buf)
                buf = []
        buf.append(ln)
    if buf:
        blocks.append("\n".join(buf))
    return blocks


def _split_expedia_blocks(text: str) -> list[str]:
    """Split real Expedia DOM innerText captures while isolating sidebar chrome from cards."""
    normalized = _collapse_multiline_tokens(text.replace("\r\n", "\n").replace("\r", "\n").strip())
    if not normalized:
        return []

    # Isolate full-page Expedia header/sidebar chrome up through 'Sort by / Latest arrival'
    # so sidebar rows (separated by blank lines) never swallow or taint flight cards below.
    has_sidebar = any(
        m in normalized.lower()
        for m in ("select your departure", "travel and baggage", "sort by\n", "filter by\n")
    )
    if has_sidebar:
        header_end_idx = 0
        for m in _EXPEDIA_HEADER_END_RE.finditer(normalized):
            if m.start() < 6000:
                line_end = normalized.find("\n", m.end())
                header_end_idx = (line_end + 1) if line_end != -1 else len(normalized)
        if header_end_idx > 0 and header_end_idx < len(normalized):
            chrome_part = normalized[:header_end_idx].strip()
            results_part = normalized[header_end_idx:].strip()
            blocks: list[str] = [chrome_part] if chrome_part else []
            if results_part:
                blocks.extend(_split_expedia_results_lines(results_part))
            return blocks

    # Direct results-only Expedia paste containing accessibility card lines
    if any(_EXPEDIA_CARD_START_RE.match(ln.strip()) for ln in normalized.splitlines()):
        return _split_expedia_results_lines(normalized)

    blank_blocks = [b.strip() for b in re.split(r"\n\s*\n+", normalized) if b.strip()]
    if len(blank_blocks) >= 2 and all(len(b.splitlines()) <= 20 for b in blank_blocks):
        return blank_blocks

    blocks = _split_expedia_results_lines(normalized)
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
    r"(?i)(?:\+\s*(?:US\$|\$|USD|EUR|€|GBP|£|CZK|Kč)\s*\d|\+\s*\d[\d,.\s\u00a0]*(?:Kč|CZK|EUR|€|GBP|£|USD|\$)|"
    r"save\s+(?:US\$|\$|USD|EUR|€)\s*\d+|(?:US\$|\$|USD|EUR|€)\s*\d+\s*off\b|"
    r"\b(?:carry[- ]on|checked|cabin)?\s*bag(?:gage)?\s*fee\b|\bseat\s+selection\b|\bpriority\s+boarding\b|"
    r"\bupgrade\s+fee\b|\bchange\s+fee\b|\brefundable\s+upgrade\b|\bprice\s+drop\b|\bhotel\s*\+\s*flight\b|"
    r"\bbundle\s*&\s*save\b|\bbook\s+directly\s+on\b|\bcar\s+rental\b)"
)
_AD_MARKER_RE = re.compile(
    r"(?i)(?:\b(?:expedia\s+ad|kayak\s+ad|sponsored|promoted\s+offer|advertisement|paid\s+placement)\b|"
    r"book\s+your\s+flight\s+to\s+unlock\s+more\s+savings|"
    r"save\s+up\s+to\s+\d+%\s+when\s+you\s+add\s+a\s+hotel)"
)
_KIWI_FILTER_SIDEBAR_RE = re.compile(
    r"(?i)\b(?:cabin\s+baggage|checked\s+baggage|personal\s+item|filter\s+by|sort\s+by|price\s+range|flexible\s+tickets)\b"
)
_EXPEDIA_AIRLINE_COUNT_RE = re.compile(r"^\s*[A-Za-z][A-Za-z0-9 &.'-]{1,40}\s*\(\d+\)\s*$")
_EXPEDIA_FILTER_MARKERS = (
    "travel and baggage",
    "seat choice included",
    "carry-on bag included",
    "refundable fare",
    "changes included",
    "total travel time",
    "departure time in",
)
_KAYAK_LOADING_OR_HEADER_RE = re.compile(
    r"(?i)(?:\b(?:[0-9]{1,2})%\s*complete\b|\bedit\s+search\s+form\b|\bgo\s+to\s+flights\s+filters\b|"
    r"\bgo\s+to\s+flights\s+results\s+section\b|\bsmart\s+filters\b)"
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


def _is_expedia_filter_block(block: str) -> bool:
    """Reject Expedia sidebar filter panels, top sort/flexible-date headers, and standalone 'Airline (count)' rows."""
    stripped = block.strip()
    if _EXPEDIA_AIRLINE_COUNT_RE.match(stripped):
        return True
    low = stripped.lower()
    if "show less" in low and "select your departure" in low and (
        "flexible dates" in low or "sort by" in low or "how our sort order" in low or "departing flights" in low
    ):
        return True
    marker_hits = sum(1 for m in _EXPEDIA_FILTER_MARKERS if m in low)
    if "travel and baggage" in low and marker_hits >= 2:
        return True
    if marker_hits >= 3:
        return True
    if "total travel time" in low and re.search(r"(?i)\bunder\s+\d{1,2}\s*h\b", low) and "departure time in" in low:
        return True
    return False


def _is_kayak_noise_or_loading_block(block: str) -> bool:
    """Reject KAYAK page-header chrome and partially loaded '25% complete. Loading' captures."""
    if _KAYAK_LOADING_OR_HEADER_RE.search(block):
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
    """Reject sponsored ads, hotel/car promos, filter sidebars, and non-ticket fee/add-on blocks."""
    low = block.lower()
    if source_name in ("KAYAK", "Expedia") and _AD_MARKER_RE.search(block):
        return True
    if source_name == "KAYAK" and _is_kayak_noise_or_loading_block(block):
        return True
    if source_name == "Expedia" and _is_expedia_filter_block(block):
        return True
    if source_name == "KAYAK" and re.search(r"(?im)^\s*ad\s*$", block):
        return True
    if any(k in low for k in ("/ night", "/noc", " per night", " za noc", "hotel", "room", "stay", "resort")) and not (has_airline and has_duration):
        return True
    if "guarantee available" in low and not (has_route and has_duration):
        return True
    if source_name == "Kiwi" and "self-transfer verified by" in low and not (has_route and has_duration):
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
        allow_repeat_next = False
        for ln in block.splitlines():
            s = ln.strip()
            if s.lower() in ("inbound", "return", "outbound"):
                allow_repeat_next = True
                continue
            m_exact = re.match(r"^(?:\+?1\s+)?([A-Z]{3})$", s)
            m_tail = re.search(r"\b([A-Z]{3})$", s) if not m_exact else None
            tok = m_exact.group(1) if m_exact else (
                m_tail.group(1)
                if (m_tail and len(s.split()) <= 4 and not any(p.search(s) for p in PRICE_PATTERNS))
                else None
            )
            if tok and tok not in NOT_IATA_WORDS:
                if allow_repeat_next or not standalone_iatas or standalone_iatas[-1] != tok:
                    standalone_iatas.append(tok)
                    allow_repeat_next = False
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
    block = _collapse_multiline_tokens(_normalize_google_flights_glued_text(block))
    ctx = page_context or {}
    is_gf_card = source_name == "Google Flights" and _is_google_flights_card(block)
    uncertain: list[str] = []

    price_amt, currency, price_unc, matched_explicit_total = _parse_price(
        block,
        source_name=source_name,
        page_currency=ctx.get("page_currency") if source_name in ("KAYAK", "Expedia") else None,
        prefer_total=(source_name in ("KAYAK", "Kiwi", "Expedia")),
    )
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

    if matched_explicit_total:
        price_scope, scope_unc = PriceScope.TOTAL_ITINERARY.value, []
    else:
        price_scope, scope_unc = _parse_price_scope(block)
    # Guard Kiwi/OTA 'for N passengers' against passenger count mismatch
    for_n_m = _FOR_N_PAX_RE.search(block)
    if for_n_m and price_scope == PriceScope.TOTAL_ITINERARY.value and not matched_explicit_total:
        stated_n = int(for_n_m.group(1))
        offer_pax_total = _passenger_total_from_signature(passenger_signature)
        if offer_pax_total is not None and stated_n != offer_pax_total:
            price_scope = PriceScope.UNKNOWN.value
            scope_unc = [
                f"price_scope (card states for {stated_n} passengers, but offer pax total is {offer_pax_total}; confirm)"
            ]
    if price_scope == PriceScope.UNKNOWN.value and source_name == "Google Flights" and ctx.get("total_for_all_pax"):
        pax_n = ctx.get("pax_count_hint")
        pax_word = "passenger" if pax_n == 1 else "passengers"
        offer_pax_total = _passenger_total_from_signature(passenger_signature)
        if offer_pax_total is not None and pax_n is not None and offer_pax_total != pax_n:
            uncertain.append(
                f"price_scope (same-page header says for {pax_n} {pax_word}, but offer pax total is {offer_pax_total}; confirm)"
            )
        else:
            price_scope = PriceScope.TOTAL_ITINERARY.value
            scope_unc = []
            uncertain.append(
                f"price_scope (inferred TOTAL_ITINERARY from same-page header: for {pax_n} {pax_word}; confirm)"
            )
    uncertain.extend(scope_unc)

    out_dur, ret_dur, total_dur, layover_inc, dur_unc = _parse_durations_and_layover(block)
    if is_gf_card and out_dur is not None and ret_dur is None:
        layover_inc = "YES"  # Google Flights leg duration already includes shown layovers
    # KAYAK / Kiwi / Expedia round-trip cards display outbound & return leg durations separately;
    # sum them safely when two leg durations and round-trip indicators exist and not "flight time only".
    has_two_legs = (
        len(TIME_RANGE_ANYLINE_RE.findall(block)) >= 2
        or len(route_matches) >= 2
        or ("outbound" in low_block and "inbound" in low_block)
        or "round trip" in low_block
        or "round-trip" in low_block
        or "roundtrip" in low_block
        or "return" in low_block
    )
    if (
        source_name in ("KAYAK", "Kiwi", "Expedia")
        and out_dur is not None
        and ret_dur is not None
        and total_dur is None
        and layover_inc != "NO"
        and has_two_legs
    ):
        total_dur = out_dur + ret_dur
        layover_inc = "YES"
        dur_unc = [u for u in dur_unc if not u.startswith("layover_included")]
    uncertain.extend(dur_unc)

    # On full-page KAYAK single-adult round-trip searches, KAYAK omits '/ person' and 'total'
    # because the displayed round-trip fare for 1 adult IS the total itinerary price.
    if (
        price_scope == PriceScope.UNKNOWN.value
        and source_name == "KAYAK"
        and ctx.get("has_fullpage_header")
        and _is_single_adult_pax(passenger_signature)
        and has_two_legs
        and out_dur is not None
        and ret_dur is not None
        and ret_default is not None
        and not _PER_PERSON_SLASH_LINE_RE.search(block)
    ):
        price_scope = PriceScope.TOTAL_ITINERARY.value
        uncertain = [u for u in uncertain if not u.startswith("price_scope (confirm TOTAL_ITINERARY")]
        uncertain.append("price_scope (single-adult KAYAK round-trip card; treated as TOTAL_ITINERARY; confirm)")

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
            if source_detected == "Google Flights":
                page_context = _extract_google_flights_page_context(content)
                raw_blocks = _split_google_flights_blocks(content)
            elif source_detected == "Kiwi":
                page_context = None
                raw_blocks = _split_kiwi_blocks(content)
            elif source_detected == "KAYAK":
                page_context = _extract_kayak_page_context(content)
                if page_context.get("loading_pct") is not None and page_context["loading_pct"] < 100:
                    warnings.append(
                        f"KAYAK results were still loading ({page_context['loading_pct']}% complete); captured visible cards only."
                    )
                raw_blocks = _split_kayak_blocks(content)
            elif source_detected == "Expedia":
                page_context = _extract_expedia_page_context(content)
                raw_blocks = _split_expedia_blocks(content)
            else:
                page_context = None
                raw_blocks = _split_text_blocks(content)
            filtered_blocks: list[str] = []
            skipped_chrome = 0
            for blk in raw_blocks:
                if source_detected == "Google Flights" and _is_page_chrome_block(blk):
                    skipped_chrome += 1
                    continue
                if source_detected == "KAYAK" and (
                    _is_kayak_noise_or_loading_block(blk)
                    or re.search(r"(?im)^\s*ad\s*$", blk)
                    or _AD_MARKER_RE.search(blk)
                ):
                    skipped_chrome += 1
                    continue
                if source_detected == "Expedia" and _is_expedia_filter_block(blk):
                    skipped_chrome += 1
                    continue
                if source_detected == "Kiwi":
                    has_dur_b = bool(DURATION_RE.search(blk)) or bool(DURATION_MIN_ONLY_RE.search(blk))
                    has_rt_b = bool(_extract_route_matches(blk))
                    if _is_kiwi_filter_sidebar_block(blk, has_dur_b, has_rt_b):
                        skipped_chrome += 1
                        continue
                filtered_blocks.append(blk)
            if skipped_chrome > 0:
                warnings.append(
                    f"Detected full-page {source_detected} paste: skipped {skipped_chrome} non-offer header/footer/ad/filter section(s)."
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
