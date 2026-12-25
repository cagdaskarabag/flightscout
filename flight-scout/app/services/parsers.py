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

# Currency tokens (unambiguous ISO or clear local symbols)
PRICE_PATTERNS = [
    re.compile(r"(?i)\b(CZK|EUR|USD|GBP|TRY|PLN|CHF|HUF)\s*([0-9][0-9\s.,\u00a0]*)"),
    re.compile(r"(?i)([0-9][0-9\s.,\u00a0]*)\s*(CZK|EUR|USD|GBP|TRY|PLN|CHF|HUF|Kč|€|£)\b"),
    re.compile(r"(€|£|Kč)\s*([0-9][0-9\s.,\u00a0]*)"),
    re.compile(r"(\$)([0-9][0-9\s.,\u00a0]*)"),  # ambiguous dollar flagged as uncertain!
]
SYMBOL_TO_ISO = {"Kč": "CZK", "kč": "CZK", "€": "EUR", "£": "GBP"}

DURATION_RE = re.compile(r"(?i)\b(\d{1,2})\s*(?:h|hr|hrs|hod|sa)\s*(?:(\d{1,2})\s*(?:m|min|dk))?\b")
DURATION_MIN_ONLY_RE = re.compile(r"(?i)\b(\d{2,4})\s*min\b")
STOPS_NONSTOP_RE = re.compile(r"(?i)\b(non[\s-]?stop|direct|přímý|direkt|aktarmasız)\b")
STOPS_NUM_RE = re.compile(r"(?i)\b(\d)\s*(?:stops?|přestup\w*|aktarma|transfer\w*)\b")
FLIGHT_NUM_RE = re.compile(r"\b([A-Z]{2}|[A-Z]\d|\d[A-Z])\s?(\d{2,4})\b")
ROUTE_RE = re.compile(r"\b([A-Z]{3})\s*(?:->|→|–|-|to)\s*([A-Z]{3})\b")
DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")

KNOWN_AIRLINES = [
    "Turkish Airlines",
    "Pegasus",
    "AJet",
    "AnadoluJet",
    "Smartwings",
    "Lufthansa",
    "Austrian",
    "Austrian Airlines",
    "LOT",
    "Ryanair",
    "Wizz Air",
    "KLM",
    "Air France",
    "Swiss",
    "British Airways",
    "Qatar Airways",
    "Emirates",
    "SunExpress",
    "Eurowings",
    "Transavia",
    "Vueling",
    "Aegean",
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
    if "google.com/travel/flights" in low or "kg co2e" in low or "round trip" in low and ("nonstop" in low or "hr " in low):
        return "Google Flights"
    if "skyscanner" in low or "cheapest" in low and "best" in low and ("direct" in low or "stops" in low):
        return "Skyscanner"
    if "kayak" in low or "hacker fare" in low:
        return "KAYAK"
    return "Generic Text"


def _parse_price(text: str) -> tuple[Optional[Any], Optional[str], list[str]]:
    uncertain: list[str] = []
    for pat in PRICE_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        g1, g2 = m.group(1), m.group(2)
        if g1 in ("$",):
            amt = parse_decimal_safe(g2)
            uncertain.append("currency_original (ambiguous '$' symbol; confirm USD/CAD/AUD)")
            return amt, "Unknown", uncertain
        if g1 in SYMBOL_TO_ISO or (g1.isalpha() and len(g1) == 3):
            cur = SYMBOL_TO_ISO.get(g1, g1.upper())
            amt = parse_decimal_safe(g2)
            if amt is not None:
                return amt, cur, uncertain
        else:
            cur = SYMBOL_TO_ISO.get(g2, g2.upper())
            amt = parse_decimal_safe(g1)
            if amt is not None:
                return amt, cur, uncertain
    return None, None, ["price_original", "currency_original"]


def _parse_price_scope(text: str) -> tuple[str, list[str]]:
    low = text.lower()
    if any(k in low for k in ("per person", "per passenger", "per adult", "each", "/pax", "za osobu", "kişi başı")):
        return PriceScope.PER_PASSENGER.value, []
    if any(k in low for k in ("total", "for all", "round trip total", "total price", "celkem", "toplam")):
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


def _parse_durations_and_layover(text: str) -> tuple[Optional[int], Optional[int], Optional[int], str, list[str]]:
    uncertain: list[str] = []
    matches = []
    for m in DURATION_RE.finditer(text):
        hrs = int(m.group(1))
        mins = int(m.group(2)) if m.group(2) else 0
        total = hrs * 60 + mins
        if 20 <= total <= 4320:
            matches.append(total)
    if not matches:
        for m in DURATION_MIN_ONLY_RE.finditer(text):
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
    for m in re.finditer(r"(?i)(non[\s-]?stop|direct|přímý|aktarmasız|\b\d\s*(?:stops?|přestup\w*|aktarma|transfer\w*))", text):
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
    price_lines = [i for i, ln in enumerate(lines) if any(p.search(ln) for p in PRICE_PATTERNS)]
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
) -> Optional[FlightOffer]:
    uncertain: list[str] = []

    price_amt, currency, price_unc = _parse_price(block)
    uncertain.extend(price_unc)

    airlines = [m.group(1) for m in AIRLINE_RE.finditer(block)]
    dates = DATE_RE.findall(block)
    route_matches = [
        (m.group(1), m.group(2))
        for m in ROUTE_RE.finditer(block)
        if m.group(1) not in NOT_IATA_WORDS and m.group(2) not in NOT_IATA_WORDS
    ]

    # Decide if block has enough flight signal to count as a parsed offer vs unparseable
    has_signal = (price_amt is not None) or bool(airlines) or bool(route_matches)
    if not has_signal:
        return None

    out_air = airlines[0] if airlines else "Unknown"
    ret_air = airlines[1] if len(airlines) >= 2 else (airlines[0] if airlines and ("round" in block.lower() or "return" in block.lower()) else "Unknown")
    if out_air == "Unknown":
        uncertain.append("outbound_airline")
    if ret_air == "Unknown":
        uncertain.append("return_airline")

    operating = "Unknown"
    op_m = re.search(r"(?i)operated by\s+([A-Za-z][A-Za-z0-9 ]{1,30})", block)
    if op_m:
        operating = op_m.group(1).strip().rstrip(".,;")

    origin_act = route_matches[0][0] if route_matches else origin_default
    dest_act = route_matches[0][1] if route_matches else dest_default
    if not route_matches:
        uncertain.append("route_airports (defaulted from search form; verify actual IATA codes e.g. IST vs SAW)")

    dep_date = dates[0] if dates else dep_default
    ret_date = dates[1] if len(dates) >= 2 else ret_default
    if not dates:
        uncertain.append("dates (defaulted from search form; verify exact departure/return)")

    price_scope, scope_unc = _parse_price_scope(block)
    uncertain.extend(scope_unc)

    out_dur, ret_dur, total_dur, layover_inc, dur_unc = _parse_durations_and_layover(block)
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
    if mismatch:
        uncertain.append(f"airport_mismatch ({mismatch_reason})")

    # Deduplicate uncertain fields preserving order
    seen_u: set[str] = set()
    clean_unc = [u for u in uncertain if not (u in seen_u or seen_u.add(u))]

    needs_review = (
        price_amt is None
        or currency in (None, "Unknown")
        or price_scope == PriceScope.UNKNOWN.value
        or total_dur is None
        or mismatch
        or out_air == "Unknown"
    )

    return FlightOffer(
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
        uncertain_fields=clean_unc,
        needs_review=needs_review,
        raw_excerpt=sanitize_text_for_log(block, max_bytes=2048),
        imported_at=utc_now_iso(),
    )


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
    safe_url = validate_https_url(str(get_any("source_url", "url") or ""))

    out_fn_raw = get_any("outbound_flight_numbers", "outbound_flight_number")
    ret_fn_raw = get_any("return_flight_numbers", "return_flight_number")
    out_fnums = [x.strip() for x in (out_fn_raw if isinstance(out_fn_raw, list) else str(out_fn_raw or "").split(",")) if x.strip()]
    ret_fnums = [x.strip() for x in (ret_fn_raw if isinstance(ret_fn_raw, list) else str(ret_fn_raw or "").split(",")) if x.strip()]

    mismatch, mismatch_reason = _check_airport_mismatch(origin_default, dest_default, origin_act, dest_act)
    if mismatch:
        uncertain.append(f"airport_mismatch ({mismatch_reason})")

    needs_review = (
        price_amt is None
        or currency is None
        or price_scope == PriceScope.UNKNOWN.value
        or total_dur is None
        or mismatch
        or out_air == "Unknown"
    )

    row_src = str(get_any("source", "source_name") or source_name).strip()

    return FlightOffer(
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
        uncertain_fields=uncertain,
        needs_review=needs_review,
        raw_excerpt=sanitize_text_for_log(json.dumps(row, ensure_ascii=False), max_bytes=2048),
        imported_at=utc_now_iso(),
    )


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
            )
            if offer:
                offers.append(offer)
            else:
                unparseable.append(sanitize_text_for_log(blk, 512))

    else:
        blocks = _split_text_blocks(content)
        candidates = len(blocks)
        for blk in blocks:
            offer = _parse_single_text_block(
                blk, source_detected, "text", capture_date, import_batch_id,
                search_id, origin_default, dest_default, dep_default, ret_default,
                passenger_signature, verification_status,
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
