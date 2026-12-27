"""Core stdlib dataclasses and enums for Flight Scout Option A.

Compatible with Python 3.11 and Python 3.12+. Never fabricates unknown values.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Any, Optional


class PriceScope(str, Enum):
    TOTAL_ITINERARY = "TOTAL_ITINERARY"
    PER_PASSENGER = "PER_PASSENGER"
    UNKNOWN = "UNKNOWN"


class FreshnessStatus(str, Enum):
    LIVE = "LIVE"
    CACHED = "CACHED"
    HISTORICAL = "HISTORICAL"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"


class VerificationStatus(str, Enum):
    UNVERIFIED_FIXTURE = "UNVERIFIED_FIXTURE"
    REAL_CAPTURE_VERIFIED = "REAL_CAPTURE_VERIFIED"
    USER_ENTERED = "USER_ENTERED"


class BaggageStatus(str, Enum):
    CHECKED_INCLUDED = "CHECKED_INCLUDED"
    CABIN_ONLY = "CABIN_ONLY"
    PERSONAL_ITEM_ONLY = "PERSONAL_ITEM_ONLY"
    UNKNOWN = "UNKNOWN"


class MatchType(str, Enum):
    EXACT = "EXACT"
    APPROXIMATE = "APPROXIMATE"
    NON_COMPARABLE = "NON_COMPARABLE"


class RunStatus(str, Enum):
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class QualityLevel(str, Enum):
    VERIFIED = "VERIFIED"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    UNVERIFIED = "UNVERIFIED"


class SourceUrlType(str, Enum):
    DIRECT_URL = "DIRECT_URL"
    SEARCH_URL = "SEARCH_URL"
    NONE = "NONE"


@dataclass(frozen=True)
class PassengerComposition:
    adults: int = 1
    child_ages: tuple[int, ...] = ()
    infants_lap: int = 0
    infants_seat: int = 0

    @property
    def children_count(self) -> int:
        return len(self.child_ages)

    @property
    def total_travelers(self) -> int:
        return self.adults + self.children_count + self.infants_lap + self.infants_seat

    def signature(self) -> str:
        ages = ",".join(str(a) for a in sorted(self.child_ages)) if self.child_ages else "none"
        return f"A{self.adults}|C{self.children_count}[{ages}]|IL{self.infants_lap}|IS{self.infants_seat}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "adults": self.adults,
            "child_ages": list(self.child_ages),
            "infants_lap": self.infants_lap,
            "infants_seat": self.infants_seat,
            "total_travelers": self.total_travelers,
            "signature": self.signature(),
        }


@dataclass
class SearchPlan:
    search_id: str
    origin: str
    destinations: list[str]
    window_start: str  # YYYY-MM-DD
    window_end: str    # YYYY-MM-DD
    target_stay_days: int
    stay_tolerance_days: int
    passengers: PassengerComposition
    value_per_hour_czk: float
    created_at: str
    theoretical_combinations: int = 0
    link_represented_combinations: int = 0
    manual_researched_combinations: int = 0
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["passengers"] = self.passengers.to_dict()
        return data


@dataclass
class DeepLinkItem:
    link_id: str
    source: str
    destination: str
    departure_date: str
    return_date: str
    stay_days: int
    priority_tier: str  # "ANCHOR" | "SHOULDER" | "EXTENDED"
    url: str
    supported_params: list[str]
    unsupported_params: list[str]
    covered_combinations: int
    omitted_combinations: int
    caveat: str
    opened_or_researched: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DeepLinkBatch:
    batch_id: str
    batch_index: int
    priority_tier: str
    label: str
    description: str
    covered_combinations: int
    links: list[DeepLinkItem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "batch_index": self.batch_index,
            "priority_tier": self.priority_tier,
            "label": self.label,
            "description": self.description,
            "covered_combinations": self.covered_combinations,
            "links": [l.to_dict() for l in self.links],
        }


@dataclass
class FxRateRecord:
    currency: str
    czk_per_unit: Decimal
    source: str          # "CNB" | "ECB" | "MANUAL" | "IDENTITY"
    rate_date: str       # YYYY-MM-DD
    fetched_at: str      # ISO UTC timestamp
    is_cached: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "currency": self.currency,
            "czk_per_unit": str(self.czk_per_unit),
            "source": self.source,
            "rate_date": self.rate_date,
            "fetched_at": self.fetched_at,
            "is_cached": self.is_cached,
        }


@dataclass
class FlightOffer:
    offer_id: str
    search_id: Optional[str]
    import_batch_id: str
    source_name: str               # e.g., "Google Flights", "Skyscanner", "CSV", "Manual"
    capture_date: str              # YYYY-MM-DD
    input_format: str              # "text" | "html" | "csv" | "json" | "manual"
    verification_status: str = VerificationStatus.USER_ENTERED.value
    origin_requested: str = "PRG"
    destination_requested: Optional[str] = None
    origin_actual: Optional[str] = None
    destination_actual: Optional[str] = None
    airport_mismatch: bool = False
    airport_mismatch_reason: Optional[str] = None
    departure_date: Optional[str] = None
    return_date: Optional[str] = None
    outbound_airline: str = "Unknown"
    return_airline: str = "Unknown"
    operating_airline: str = "Unknown"
    outbound_flight_numbers: list[str] = field(default_factory=list)
    return_flight_numbers: list[str] = field(default_factory=list)
    outbound_duration_min: Optional[int] = None
    return_duration_min: Optional[int] = None
    layover_included: str = "UNKNOWN"  # "YES" | "NO" | "UNKNOWN"
    total_journey_duration_min: Optional[int] = None
    outbound_stops: Optional[int] = None
    return_stops: Optional[int] = None
    baggage_info: str = BaggageStatus.UNKNOWN.value
    fare_conditions: str = "Unknown"
    passenger_signature: str = "Unknown"
    price_original: Optional[Decimal] = None
    currency_original: Optional[str] = None
    price_scope: str = PriceScope.UNKNOWN.value
    price_czk: Optional[Decimal] = None
    fx_source: Optional[str] = None
    fx_rate_date: Optional[str] = None
    fx_rate_used: Optional[Decimal] = None
    fx_fetched_at: Optional[str] = None
    freshness: str = FreshnessStatus.HISTORICAL.value
    source_url: Optional[str] = None
    source_url_type: str = SourceUrlType.NONE.value
    uncertain_fields: list[str] = field(default_factory=list)
    needs_review: bool = False
    quality_level: str = QualityLevel.UNVERIFIED.value
    quality_reasons: list[str] = field(default_factory=list)
    raw_excerpt: str = ""
    imported_at: str = ""
    autorun_run_id: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "offer_id": self.offer_id,
            "search_id": self.search_id,
            "import_batch_id": self.import_batch_id,
            "autorun_run_id": self.autorun_run_id,
            "source_name": self.source_name,
            "capture_date": self.capture_date,
            "input_format": self.input_format,
            "verification_status": self.verification_status,
            "origin_requested": self.origin_requested,
            "destination_requested": self.destination_requested,
            "origin_actual": self.origin_actual,
            "destination_actual": self.destination_actual,
            "airport_mismatch": self.airport_mismatch,
            "airport_mismatch_reason": self.airport_mismatch_reason,
            "departure_date": self.departure_date,
            "return_date": self.return_date,
            "outbound_airline": self.outbound_airline,
            "return_airline": self.return_airline,
            "operating_airline": self.operating_airline,
            "outbound_flight_numbers": self.outbound_flight_numbers,
            "return_flight_numbers": self.return_flight_numbers,
            "outbound_duration_min": self.outbound_duration_min,
            "return_duration_min": self.return_duration_min,
            "layover_included": self.layover_included,
            "total_journey_duration_min": self.total_journey_duration_min,
            "outbound_stops": self.outbound_stops,
            "return_stops": self.return_stops,
            "baggage_info": self.baggage_info,
            "fare_conditions": self.fare_conditions,
            "passenger_signature": self.passenger_signature,
            "price_original": str(self.price_original) if self.price_original is not None else None,
            "currency_original": self.currency_original,
            "price_scope": self.price_scope,
            "price_czk": str(self.price_czk) if self.price_czk is not None else None,
            "fx_source": self.fx_source,
            "fx_rate_date": self.fx_rate_date,
            "fx_rate_used": str(self.fx_rate_used) if self.fx_rate_used is not None else None,
            "fx_fetched_at": self.fx_fetched_at,
            "freshness": self.freshness,
            "source_url": self.source_url,
            "source_url_type": self.source_url_type,
            "uncertain_fields": self.uncertain_fields,
            "needs_review": self.needs_review,
            "quality_level": self.quality_level,
            "quality_reasons": self.quality_reasons,
            "raw_excerpt": self.raw_excerpt,
            "imported_at": self.imported_at,
        }


@dataclass
class ParseReconciliation:
    source_detected: str
    input_format: str
    candidate_blocks_detected: int
    parsed_offers_count: int
    needs_review_count: int
    unparseable_blocks: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MatchResult:
    new_offer_id: str
    previous_offer_id: Optional[str]
    match_type: str  # MatchType value
    previous_price_czk: Optional[str]
    new_price_czk: Optional[str]
    price_delta_czk: Optional[str]
    previous_duration_min: Optional[int]
    new_duration_min: Optional[int]
    duration_delta_min: Optional[int]
    previous_captured_at: Optional[str]
    reasons: list[str] = field(default_factory=list)
    currency_original: Optional[str] = None
    previous_price_original: Optional[str] = None
    new_price_original: Optional[str] = None
    original_price_delta: Optional[str] = None
    previous_fx_rate: Optional[str] = None
    new_fx_rate: Optional[str] = None
    fx_changed: Optional[bool] = None
    price_change_note: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
