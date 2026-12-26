"""Prioritized deep-link batch generator with explicit coverage & parameter honesty.

NEVER claims a deep-link encodes combinations or parameters that the target site
URL format does not support. Keeps theoretical, link-represented, and manually
researched coverage strictly separated.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Iterable
from urllib.parse import quote, urlencode

from app.config import DEFAULT_BATCH_SIZE
from app.models import DeepLinkBatch, DeepLinkItem, PassengerComposition
from app.utils.security import validate_https_url

SOURCES_SUPPORTED = ("Google Flights", "Skyscanner", "KAYAK", "Kiwi", "Expedia")


def compute_theoretical_date_pairs(
    window_start: date,
    window_end: date,
    target_stay_days: int,
    stay_tolerance_days: int,
) -> list[tuple[date, date, int]]:
    """Return every (departure_date, return_date, stay_days) in the theoretical matrix."""
    min_stay = max(1, target_stay_days - stay_tolerance_days)
    max_stay = max(min_stay, target_stay_days + stay_tolerance_days)
    pairs: list[tuple[date, date, int]] = []
    cur = window_start
    while cur <= window_end:
        for stay in range(min_stay, max_stay + 1):
            ret = cur + timedelta(days=stay)
            pairs.append((cur, ret, stay))
        cur += timedelta(days=1)
    return pairs


def _build_google_flights_url(
    origin: str,
    destination: str,
    dep: date,
    ret: date,
    pax: PassengerComposition,
) -> tuple[str, list[str], list[str], str]:
    # Honest URL encoding: Google Flights ?q= supports natural query text, NOT deterministic exact child-age params.
    parts = [
        f"Flights to {destination} from {origin} on {dep.isoformat()} through {ret.isoformat()}",
        f"{pax.adults} adult{'s' if pax.adults != 1 else ''}",
    ]
    if pax.children_count > 0:
        parts.append(f"{pax.children_count} child{'ren' if pax.children_count != 1 else ''}")
    if pax.infants_lap > 0:
        parts.append(f"{pax.infants_lap} infant on lap")
    if pax.infants_seat > 0:
        parts.append(f"{pax.infants_seat} infant in seat")
    query = " ".join(parts)
    url = "https://www.google.com/travel/flights?" + urlencode({"q": query, "curr": "CZK", "hl": "en"})
    supported = ["origin", "destination", "departure_date", "return_date", "currency_hint_CZK"]
    unsupported = ["stay_tolerance_window", "departure_window_sweep", "baggage_filter"]
    if pax.children_count > 0:
        unsupported.append("exact_child_ages (verify ages inside Google Flights UI)")
    if pax.infants_lap > 0 or pax.infants_seat > 0:
        unsupported.append("infant_seat_assignment_confirmation")
    caveat = (
        "Google Flights URL uses natural-language ?q= hint; verify exact dates, airports "
        "(e.g., IST vs SAW), passenger ages, and currency on the loaded page."
    )
    return url, supported, unsupported, caveat


def _build_skyscanner_url(
    origin: str,
    destination: str,
    dep: date,
    ret: date,
    pax: PassengerComposition,
) -> tuple[str, list[str], list[str], str]:
    dep_yy = dep.strftime("%y%m%d")
    ret_yy = ret.strftime("%y%m%d")
    params: dict[str, str] = {"adultsv2": str(pax.adults)}
    supported = ["origin", "destination", "departure_date", "return_date", "adults"]
    unsupported = ["stay_tolerance_window", "departure_window_sweep", "baggage_filter"]
    if pax.child_ages:
        params["childrenv2"] = "|".join(str(a) for a in pax.child_ages)
        supported.append("children_ages")
    if pax.infants_lap > 0 or pax.infants_seat > 0:
        unsupported.append("infants_lap_vs_seat_distinction (add/verify inside Skyscanner UI)")
    url = (
        f"https://www.skyscanner.cz/transport/flights/"
        f"{quote(origin.lower())}/{quote(destination.lower())}/{dep_yy}/{ret_yy}/?"
        + urlencode(params)
    )
    caveat = (
        "Skyscanner URL encodes one exact date pair only. Verify infant options, airport codes, "
        "baggage, and total vs. per-passenger price before copying results."
    )
    return url, supported, unsupported, caveat


def _build_kayak_url(
    origin: str,
    destination: str,
    dep: date,
    ret: date,
    pax: PassengerComposition,
) -> tuple[str, list[str], list[str], str]:
    pax_seg = f"{pax.adults}adults"
    supported = ["origin", "destination", "departure_date", "return_date", "adults"]
    unsupported = ["stay_tolerance_window", "departure_window_sweep", "baggage_filter"]
    children_parts: list[str] = []
    if pax.child_ages:
        children_parts.extend(str(a) for a in pax.child_ages)
        supported.append("children_ages")
    if pax.infants_lap > 0:
        children_parts.extend("1L" for _ in range(pax.infants_lap))
        supported.append("infants_lap")
    if pax.infants_seat > 0:
        children_parts.extend("1S" for _ in range(pax.infants_seat))
        supported.append("infants_seat")
    if children_parts:
        path = f"https://www.kayak.com/flights/{quote(origin)}-{quote(destination)}/{dep.isoformat()}/{ret.isoformat()}/{pax_seg}/children-{'-'.join(children_parts)}"
    else:
        path = f"https://www.kayak.com/flights/{quote(origin)}-{quote(destination)}/{dep.isoformat()}/{ret.isoformat()}/{pax_seg}"
    url = path + "?sort=bestflight_a"
    caveat = (
        "KAYAK URL encodes one exact date pair. Verify local display currency (often USD/EUR), "
        "child/infant encoding, and baggage fees after page load."
    )
    return url, supported, unsupported, caveat


def _build_kiwi_url(
    origin: str,
    destination: str,
    dep: date,
    ret: date,
    pax: PassengerComposition,
) -> tuple[str, list[str], list[str], str]:
    params: dict[str, str] = {
        "from": origin.upper(),
        "to": destination.upper(),
        "departure": dep.isoformat(),
        "return": ret.isoformat(),
        "adults": str(pax.adults),
        "currency": "CZK",
    }
    supported = ["origin", "destination", "departure_date", "return_date", "adults", "currency_hint_CZK"]
    unsupported = ["stay_tolerance_window", "departure_window_sweep", "baggage_filter"]
    if pax.children_count > 0:
        params["children"] = str(pax.children_count)
        supported.append("children_count")
        unsupported.append("exact_child_ages (verify ages inside Kiwi UI)")
    total_infants = pax.infants_lap + pax.infants_seat
    if total_infants > 0:
        params["infants"] = str(total_infants)
        supported.append("infants_count")
        unsupported.append("infants_lap_vs_seat_distinction (verify inside Kiwi UI)")
    url = "https://www.kiwi.com/deep?" + urlencode(params)
    caveat = "Kiwi.com /deep link resolves IATA codes cleanly and encodes dates, passenger counts, and CZK currency hint."
    return url, supported, unsupported, caveat


def _build_expedia_url(
    origin: str,
    destination: str,
    dep: date,
    ret: date,
    pax: PassengerComposition,
) -> tuple[str, list[str], list[str], str]:
    pax_parts = [f"adults:{pax.adults}"]
    supported = ["origin", "destination", "departure_date", "return_date", "adults"]
    unsupported = ["stay_tolerance_window", "departure_window_sweep", "baggage_filter"]
    if pax.child_ages:
        ages_str = ";".join(str(a) for a in pax.child_ages)
        pax_parts.append(f"children:{pax.children_count}[{ages_str}]")
        supported.append("children_ages")
    if pax.infants_lap > 0 or pax.infants_seat > 0:
        pax_parts.append(f"infantinlap:{'Y' if pax.infants_lap > 0 else 'N'}")
        unsupported.append("infants_lap_vs_seat_exact_count (verify inside Expedia UI)")
    query_params = {
        "flight-type": "on",
        "mode": "search",
        "trip": "roundtrip",
        "leg1": f"from:{origin},to:{destination},departure:{dep.isoformat()}TANYT",
        "leg2": f"from:{destination},to:{origin},departure:{ret.isoformat()}TANYT",
        "passengers": ",".join(pax_parts),
    }
    url = "https://www.expedia.com/Flights-Search?" + urlencode(query_params)
    caveat = "Expedia URL encodes one exact date pair. Verify passenger breakdown, USD/EUR display currency, and baggage fees."
    return url, supported, unsupported, caveat


def build_source_link(
    source: str,
    origin: str,
    destination: str,
    dep: date,
    ret: date,
    pax: PassengerComposition,
) -> tuple[str, list[str], list[str], str]:
    if source == "Google Flights":
        return _build_google_flights_url(origin, destination, dep, ret, pax)
    if source == "Skyscanner":
        return _build_skyscanner_url(origin, destination, dep, ret, pax)
    if source == "KAYAK":
        return _build_kayak_url(origin, destination, dep, ret, pax)
    if source == "Kiwi":
        return _build_kiwi_url(origin, destination, dep, ret, pax)
    if source == "Expedia":
        return _build_expedia_url(origin, destination, dep, ret, pax)
    raise ValueError(f"Unsupported deep-link source: {source!r}")


def _prioritize_dates(
    window_start: date,
    window_end: date,
    target_stay_days: int,
    stay_tolerance_days: int,
    max_anchor_dates: int = 4,
    max_shoulder_dates: int = 6,
) -> list[tuple[date, date, int, str]]:
    """Select high-value, non-overwhelming representative departure/return pairs.

    Priority tiers:
      1. ANCHOR: window start, midpoint, near-end, and preferred weekend departure at exact target stay.
      2. SHOULDER: evenly spaced intermediate departures at target stay + min/max tolerance bucket checks.
      3. EXTENDED: remaining sampled stay-length offsets if tolerance > 0.
    """
    span_days = (window_end - window_start).days + 1
    chosen: list[tuple[date, date, int, str]] = []
    seen_pairs: set[tuple[date, date]] = set()

    def add(dep: date, stay: int, tier: str) -> None:
        if dep < window_start or dep > window_end:
            return
        safe_stay = max(1, stay)
        ret = dep + timedelta(days=safe_stay)
        key = (dep, ret)
        if key not in seen_pairs:
            seen_pairs.add(key)
            chosen.append((dep, ret, safe_stay, tier))

    # Tier 1: Anchor dates at target stay
    if span_days == 1:
        add(window_start, target_stay_days, "ANCHOR")
    else:
        mid = window_start + timedelta(days=(span_days - 1) // 2)
        q1 = window_start + timedelta(days=max(0, (span_days - 1) // 4))
        q3 = window_start + timedelta(days=max(0, (3 * (span_days - 1)) // 4))
        for d in (window_start, mid, q3, q1, window_end):
            if len([c for c in chosen if c[3] == "ANCHOR"]) < max_anchor_dates:
                add(d, target_stay_days, "ANCHOR")

    # Tier 2: Shoulder departures (every ~7 days or evenly spaced) + stay tolerance boundary check
    step = max(1, span_days // max(1, max_shoulder_dates))
    cur = window_start
    while cur <= window_end and len([c for c in chosen if c[3] == "SHOULDER"]) < max_shoulder_dates:
        add(cur, target_stay_days, "SHOULDER")
        cur += timedelta(days=step)

    # Tier 3: Stay-length bucket boundaries on the anchor midpoint
    if stay_tolerance_days > 0:
        anchor_dep = window_start + timedelta(days=(span_days - 1) // 2)
        low_stay = max(1, target_stay_days - stay_tolerance_days)
        high_stay = target_stay_days + stay_tolerance_days
        add(anchor_dep, low_stay, "EXTENDED")
        add(anchor_dep, high_stay, "EXTENDED")
        if span_days >= 14:
            add(window_start, low_stay, "EXTENDED")
            add(window_end, high_stay, "EXTENDED")

    return chosen


def generate_prioritized_batches(
    origin: str,
    destinations: list[str],
    window_start: date,
    window_end: date,
    target_stay_days: int,
    stay_tolerance_days: int,
    pax: PassengerComposition,
    sources: Iterable[str] = ("Google Flights", "Skyscanner"),
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> tuple[int, int, list[DeepLinkBatch]]:
    """Build grouped, prioritized deep-link batches with honest coverage accounting.

    Returns:
      (theoretical_combinations, link_represented_combinations, batches)
    """
    source_list = [s for s in sources if s in SOURCES_SUPPORTED] or ["Google Flights", "Skyscanner"]
    all_pairs = compute_theoretical_date_pairs(window_start, window_end, target_stay_days, stay_tolerance_days)
    theoretical_total = len(destinations) * len(all_pairs)

    prioritized_pairs = _prioritize_dates(
        window_start, window_end, target_stay_days, stay_tolerance_days
    )
    link_represented_unique: set[tuple[str, str, str]] = set()
    tier_items: dict[str, list[DeepLinkItem]] = {"ANCHOR": [], "SHOULDER": [], "EXTENDED": []}

    for dest in destinations:
        for dep, ret, stay_days, tier in prioritized_pairs:
            link_represented_unique.add((dest, dep.isoformat(), ret.isoformat()))
            for src in source_list:
                url, supported, unsupported, caveat = build_source_link(
                    src, origin, dest, dep, ret, pax
                )
                safe_url = validate_https_url(url)
                if not safe_url:
                    continue
                item = DeepLinkItem(
                    link_id=f"lnk_{uuid.uuid4().hex[:10]}",
                    source=src,
                    destination=dest,
                    departure_date=dep.isoformat(),
                    return_date=ret.isoformat(),
                    stay_days=stay_days,
                    priority_tier=tier,
                    url=safe_url,
                    supported_params=supported,
                    unsupported_params=unsupported,
                    covered_combinations=1,  # Each URL encodes exactly 1 (dest, dep, ret) tuple
                    omitted_combinations=max(0, theoretical_total - 1),
                    caveat=caveat,
                    opened_or_researched=False,
                )
                tier_items[tier].append(item)

    link_represented_total = len(link_represented_unique)

    tier_meta = {
        "ANCHOR": (
            "Anchor Dates (Priority 1)",
            "Start, midpoint, and end of your departure window at exact target stay duration.",
        ),
        "SHOULDER": (
            "Shoulder Windows (Priority 2)",
            "Spaced intermediate departure dates across the window at target stay duration.",
        ),
        "EXTENDED": (
            "Stay-Length Buckets (Priority 3)",
            "Shortest and longest stay-duration boundary checks from your tolerance range.",
        ),
    }

    batches: list[DeepLinkBatch] = []
    b_idx = 1
    safe_batch_size = max(1, min(batch_size, 12))
    for tier in ("ANCHOR", "SHOULDER", "EXTENDED"):
        items = tier_items[tier]
        if not items:
            continue
        title, desc = tier_meta[tier]
        for start in range(0, len(items), safe_batch_size):
            chunk = items[start : start + safe_batch_size]
            unique_in_batch = len({(c.destination, c.departure_date, c.return_date) for c in chunk})
            part_num = (start // safe_batch_size) + 1
            total_parts = (len(items) + safe_batch_size - 1) // safe_batch_size
            suffix = f" — Part {part_num}/{total_parts}" if total_parts > 1 else ""
            batches.append(
                DeepLinkBatch(
                    batch_id=f"bat_{uuid.uuid4().hex[:10]}",
                    batch_index=b_idx,
                    priority_tier=tier,
                    label=f"{title}{suffix}",
                    description=desc,
                    covered_combinations=unique_in_batch,
                    links=chunk,
                )
            )
            b_idx += 1

    return theoretical_total, link_represented_total, batches
