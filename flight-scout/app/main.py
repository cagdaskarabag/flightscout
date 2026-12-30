"""FastAPI web application for Flight Scout Option A.

Strictly local-only (127.0.0.1:8000), zero API keys, zero external AI,
zero browser scraping. Protects POST mutations with Host/Origin + CSRF token checks.
"""

from __future__ import annotations

import os
import secrets
import signal
import threading
import uuid
from dataclasses import replace
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import (
    ALLOWED_HOSTS,
    ALLOWED_ORIGINS,
    DATA_DIR,
    DB_PATH,
    APP_VERSION,
    DEFAULT_CURRENCY,
    DEFAULT_ORIGIN,
    DEFAULT_VALUE_PER_HOUR_CZK,
    MAX_DESTINATIONS,
    MAX_IMPORT_BYTES,
    MAX_PASSENGERS_TOTAL,
    MAX_WINDOW_DAYS,
    REPORTS_DIR,
    STATIC_DIR,
    migrate_legacy_state,
)
from app.db import FlightScoutRepository
from app.models import (
    BaggageStatus,
    PassengerComposition,
    PriceScope,
    SearchPlan,
    SourceUrlType,
    VerificationStatus,
)
from app.reporting.reporter import RunReporter, prune_old_reports
from app.services.airports import resolve_airport_input, search_airports
from app.services.auto_runner import (
    AutoRunner,
    AutoRunLinkTask,
    assess_parallel_capacity,
)
from app.services.deeplinks import SOURCES_SUPPORTED, generate_prioritized_batches
from app.services.export_report import build_ai_decision_prompt, build_shareable_html_report
from app.services.fx import FxService
from app.services.matching import match_offer_against_history
from app.services.parsers import classify_offer_quality, parse_smart_import
from app.services.ranking import isolate_and_rank_for_search
from app.utils.security import (
    default_future_window,
    parse_decimal_safe,
    parse_iso_date,
    today_iso,
    utc_now_iso,
    validate_date_window,
    validate_host_and_origin,
    validate_iata,
)

# Per-process CSRF token served to localhost UI for POST mutations
CSRF_TOKEN = secrets.token_urlsafe(32)


def _resolve_reporter() -> RunReporter:
    env_dir = os.environ.get("FLIGHT_SCOUT_REPORT_DIR")
    run_dir = Path(env_dir) if env_dir else None
    return RunReporter(REPORTS_DIR, run_dir=run_dir)


migrate_legacy_state()
repo = FlightScoutRepository(DB_PATH)
fx_service = FxService(repo)
reporter: Optional[RunReporter] = None


def _auto_import_callback(task: AutoRunLinkTask, visible_text: str) -> dict[str, Any]:
    return _run_import_pipeline(
        raw_content=visible_text,
        input_format="text",
        source_name=task.source,
        capture_date=today_iso(),
        search_id=task.search_id,
        origin_default=task.origin,
        dest_default=task.destination,
        dep_default=task.departure_date,
        ret_default=task.return_date,
        passenger_signature=task.passenger_signature,
        verification_status=VerificationStatus.REAL_CAPTURE_VERIFIED.value,
        record_source_verification=True,
        source_url_default=task.url,
        source_url_type_default=SourceUrlType.SEARCH_URL.value,
        autorun_run_id=task.run_id,
    )


auto_runner = AutoRunner(
    profile_dir=DATA_DIR / "browser_profile",
    import_callback=_auto_import_callback,
    mark_researched_callback=lambda link_id: repo.mark_link_researched(link_id, researched=True),
    log_info=lambda msg: reporter.log_info(msg) if reporter else None,
    log_error=lambda msg: reporter.log_error(msg) if reporter else None,
    ready_timeout_s=45.0,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global reporter
    prune_old_reports(REPORTS_DIR)
    reporter = _resolve_reporter()
    reporter.log_info("Flight Scout Option A+ server started (local-only, zero API keys, visible Playwright mode available).")
    try:
        yield
    finally:
        auto_runner.stop()
        auto_runner.close_login_browser()
        pid_file = DATA_DIR / "flight_scout.pid"
        try:
            if pid_file.exists() and pid_file.read_text(encoding="utf-8").strip() == str(os.getpid()):
                pid_file.unlink()
        except OSError:
            pass
        if reporter:
            reporter.finalize(status="SUCCESS", summary="Clean server shutdown.", exit_code=0)


app = FastAPI(
    title="Flight Scout — Option A+",
    version=APP_VERSION,
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
)


# --- Localhost security middleware ---

@app.middleware("http")
async def localhost_security_middleware(request: Request, call_next):
    host = request.headers.get("host")
    origin = request.headers.get("origin")
    if not validate_host_and_origin(host, origin, ALLOWED_HOSTS, ALLOWED_ORIGINS):
        return JSONResponse({"detail": "Forbidden host or origin (localhost only)."}, status_code=403)
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        token = request.headers.get("x-csrf-token")
        if not token or not secrets.compare_digest(token, CSRF_TOKEN):
            return JSONResponse({"detail": "Invalid or missing CSRF token."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'self';"
    )
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# --- Request schemas ---

class CreateSearchRequest(BaseModel):
    origin: str = DEFAULT_ORIGIN
    destinations: list[str] = Field(..., min_length=1, max_length=MAX_DESTINATIONS)
    window_start: str
    window_end: str
    target_stay_days: int = Field(7, ge=1, le=60)
    stay_tolerance_days: int = Field(2, ge=0, le=10)
    adults: int = Field(1, ge=1, le=MAX_PASSENGERS_TOTAL)
    child_ages: list[int] = Field(default_factory=list)
    infants_lap: int = Field(0, ge=0, le=4)
    infants_seat: int = Field(0, ge=0, le=4)
    value_per_hour_czk: float = Field(DEFAULT_VALUE_PER_HOUR_CZK, ge=0, le=10000)
    sources: list[str] = Field(default_factory=lambda: ["Google Flights", "Skyscanner"])
    notes: str = ""


class LinkStatusRequest(BaseModel):
    researched: bool = True


class ImportPayloadRequest(BaseModel):
    search_id: Optional[str] = None
    raw_content: str = Field(..., min_length=1)
    input_format: str = "auto"
    source_name: str = "auto"
    capture_date: Optional[str] = None
    origin_default: str = DEFAULT_ORIGIN
    destination_default: Optional[str] = None
    departure_date_default: Optional[str] = None
    return_date_default: Optional[str] = None
    passenger_signature: str = "A1|C0[none]|IL0|IS0"
    verification_status: str = VerificationStatus.USER_ENTERED.value
    record_source_verification: bool = False
    source_url_default: Optional[str] = None
    source_url_type_default: Optional[str] = None


class OfferUpdateRequest(BaseModel):
    price_scope: Optional[str] = None
    price_original: Optional[str] = None
    currency_original: Optional[str] = None
    outbound_airline: Optional[str] = None
    return_airline: Optional[str] = None
    operating_airline: Optional[str] = None
    outbound_duration_min: Optional[int] = Field(None, ge=1, le=4320)
    return_duration_min: Optional[int] = Field(None, ge=1, le=4320)
    layover_included: Optional[str] = None
    outbound_stops: Optional[int] = Field(None, ge=0, le=6)
    return_stops: Optional[int] = Field(None, ge=0, le=6)
    baggage_info: Optional[str] = None
    fare_conditions: Optional[str] = None
    origin_actual: Optional[str] = None
    destination_actual: Optional[str] = None
    departure_date: Optional[str] = None
    return_date: Optional[str] = None


class ManualFxRequest(BaseModel):
    currency: str
    czk_per_unit: str
    rate_date: Optional[str] = None


class AutoRunStartRequest(BaseModel):
    search_id: str
    batch_id: Optional[str] = None
    run_all_batches: bool = True
    max_links: Optional[int] = Field(None, ge=1, le=200)
    auto_skip_captcha: bool = True
    stop_on_captcha: bool = True
    pacing_mode: str = "slow"  # slow (90-180s), moderate (40-80s), gentle (15-30s)
    skip_sources: list[str] = Field(default_factory=list)


# --- Routes ---

@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/bootstrap")
def get_bootstrap() -> dict[str, Any]:
    w_start, w_end = default_future_window()
    return {
        "version": APP_VERSION,
        "csrf_token": CSRF_TOKEN,
        "defaults": {
            "origin": DEFAULT_ORIGIN,
            "destination": "IST",
            "window_start": w_start,
            "window_end": w_end,
            "target_stay_days": 7,
            "stay_tolerance_days": 2,
            "value_per_hour_czk": DEFAULT_VALUE_PER_HOUR_CZK,
            "currency": DEFAULT_CURRENCY,
            "supported_sources": list(SOURCES_SUPPORTED),
            "auto_skip_captcha": True,
            "stop_on_captcha": True,
        },
        "searches": repo.list_searches(limit=15),
        "fx_rates": repo.list_fx_rates(),
        "source_verifications": repo.list_source_verifications(),
        "import_batches": repo.list_import_batches(limit=15),
        "auto_status": auto_runner.get_status(),
        "system_resources": assess_parallel_capacity(),
    }


@app.get("/api/airports")
def lookup_airports(q: str = "", limit: int = 8) -> dict[str, Any]:
    return {"query": q, "results": search_airports(q, limit=max(1, min(20, limit)))}


@app.post("/api/searches")
def create_search(req: CreateSearchRequest) -> dict[str, Any]:
    try:
        origin = validate_iata(resolve_airport_input(req.origin, "origin"), "origin")
        destinations = []
        for d in req.destinations:
            code = validate_iata(resolve_airport_input(d, "destination"), "destination")
            if code == origin:
                raise ValueError(f"Destination {code} cannot equal origin {origin}.")
            if code not in destinations:
                destinations.append(code)
        if not destinations:
            raise ValueError("Provide at least one destination.")
        w_start, w_end = validate_date_window(req.window_start, req.window_end, max_days=MAX_WINDOW_DAYS)
        for age in req.child_ages:
            if not (2 <= age <= 17):
                raise ValueError(f"Child age {age} out of valid range (2–17).")
        pax = PassengerComposition(
            adults=req.adults,
            child_ages=tuple(req.child_ages),
            infants_lap=req.infants_lap,
            infants_seat=req.infants_seat,
        )
        if pax.total_travelers > MAX_PASSENGERS_TOTAL:
            raise ValueError(f"Total travelers ({pax.total_travelers}) exceeds max {MAX_PASSENGERS_TOTAL}.")
        if pax.infants_lap > pax.adults:
            raise ValueError("Lap infants cannot exceed number of adults.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    theoretical, link_rep, batches = generate_prioritized_batches(
        origin=origin,
        destinations=destinations,
        window_start=w_start,
        window_end=w_end,
        target_stay_days=req.target_stay_days,
        stay_tolerance_days=req.stay_tolerance_days,
        pax=pax,
        sources=req.sources,
    )
    plan = SearchPlan(
        search_id=f"srch_{uuid.uuid4().hex[:10]}",
        origin=origin,
        destinations=destinations,
        window_start=w_start.isoformat(),
        window_end=w_end.isoformat(),
        target_stay_days=req.target_stay_days,
        stay_tolerance_days=req.stay_tolerance_days,
        passengers=pax,
        value_per_hour_czk=req.value_per_hour_czk,
        created_at=utc_now_iso(),
        theoretical_combinations=theoretical,
        link_represented_combinations=link_rep,
        manual_researched_combinations=0,
        notes=req.notes.strip()[:500],
    )
    repo.save_search_with_batches(plan, batches)
    if reporter:
        reporter.log_info(
            f"Created search {plan.search_id}: {origin}->{','.join(destinations)} "
            f"(theoretical={theoretical}, link_represented={link_rep}, batches={len(batches)})."
        )
    return repo.get_search_detail(plan.search_id) or plan.to_dict()


@app.get("/api/searches")
def list_searches() -> list[dict[str, Any]]:
    return repo.list_searches()


@app.get("/api/searches/{search_id}")
def get_search(search_id: str) -> dict[str, Any]:
    detail = repo.get_search_detail(search_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Search not found.")
    return detail


@app.post("/api/links/{link_id}/status")
def mark_link_status(link_id: str, req: LinkStatusRequest) -> dict[str, Any]:
    res = repo.mark_link_researched(link_id, researched=req.researched)
    if not res:
        raise HTTPException(status_code=404, detail="Deep-link item not found.")
    return res


def _run_import_pipeline(
    raw_content: str,
    input_format: str,
    source_name: str,
    capture_date: str,
    search_id: Optional[str],
    origin_default: str,
    dest_default: Optional[str],
    dep_default: Optional[str],
    ret_default: Optional[str],
    passenger_signature: str,
    verification_status: str,
    record_source_verification: bool,
    source_url_default: Optional[str] = None,
    source_url_type_default: Optional[str] = None,
    autorun_run_id: Optional[str] = None,
) -> dict[str, Any]:
    if len(raw_content.encode("utf-8", errors="replace")) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Import exceeds 2 MiB size limit.")

    try:
        origin_clean = validate_iata(resolve_airport_input(origin_default, "origin_default"), "origin_default")
        dest_clean = validate_iata(resolve_airport_input(dest_default, "destination_default"), "destination_default") if dest_default else None
        cap_date = parse_iso_date(capture_date, "capture_date").isoformat()
        dep_clean = parse_iso_date(dep_default, "departure_date_default").isoformat() if dep_default else None
        ret_clean = parse_iso_date(ret_default, "return_date_default").isoformat() if ret_default else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    allowed_ver = {v.value for v in VerificationStatus}
    ver_status = verification_status if verification_status in allowed_ver else VerificationStatus.USER_ENTERED.value

    batch_id = f"imp_{uuid.uuid4().hex[:10]}"
    offers, recon = parse_smart_import(
        raw_content=raw_content,
        input_format=input_format,
        source_hint=source_name,
        capture_date=cap_date,
        import_batch_id=batch_id,
        search_id=search_id,
        origin_default=origin_clean,
        dest_default=dest_clean,
        dep_default=dep_clean,
        ret_default=ret_clean,
        passenger_signature=passenger_signature,
        verification_status=ver_status,
        source_url_default=source_url_default,
        source_url_type_default=source_url_type_default,
    )

    # Convert to CZK using cached CNB/ECB/Manual FX (never fabricates rates!)
    fx_warnings: list[str] = []
    for offer in offers:
        if autorun_run_id:
            offer.autorun_run_id = autorun_run_id
        if offer.price_original is not None and offer.currency_original:
            czk, rate = fx_service.convert_to_czk(offer.price_original, offer.currency_original, allow_network=False)
            if czk is not None and rate is not None:
                offer.price_czk = czk
                offer.fx_source = rate.source
                offer.fx_rate_date = rate.rate_date
                offer.fx_rate_used = rate.czk_per_unit
                offer.fx_fetched_at = rate.fetched_at
            else:
                fx_warnings.append(f"No cached FX rate for {offer.currency_original}; refresh FX or enter manual rate.")
                if "price_czk (missing FX rate)" not in offer.uncertain_fields:
                    offer.uncertain_fields.append("price_czk (missing FX rate)")
        q_level, q_reasons, needs_rev = classify_offer_quality(offer, require_fx_czk=True)
        offer.quality_level = q_level
        offer.quality_reasons = q_reasons
        offer.needs_review = needs_rev
    recon.needs_review_count = sum(1 for o in offers if o.needs_review)
    recon.warnings.extend(sorted(set(fx_warnings)))

    # Comparable history matching against previously stored snapshots (exclude same batch & same Auto-Run session)
    previous = [
        o
        for o in repo.list_offers(exclude_batch_id=batch_id)
        if not (autorun_run_id and o.autorun_run_id == autorun_run_id)
    ]
    matches = [match_offer_against_history(o, previous).to_dict() for o in offers]

    repo.save_import_batch(
        import_batch_id=batch_id,
        search_id=search_id,
        source_name=recon.source_detected,
        capture_date=cap_date,
        input_format=recon.input_format,
        verification_status=ver_status,
        candidate_blocks_detected=recon.candidate_blocks_detected,
        parsed_offers_count=recon.parsed_offers_count,
        needs_review_count=recon.needs_review_count,
        unparseable_blocks=recon.unparseable_blocks,
        warnings=recon.warnings,
        offers=offers,
        matches=matches,
        record_source_verification=record_source_verification,
        autorun_run_id=autorun_run_id,
    )

    if reporter:
        reporter.log_info(
            f"Import {batch_id} ({recon.source_detected}/{recon.input_format}): "
            f"candidates={recon.candidate_blocks_detected}, parsed={recon.parsed_offers_count}, "
            f"needs_review={recon.needs_review_count}."
        )
        if recon.unparseable_blocks or recon.needs_review_count > 0 or recon.parsed_offers_count == 0:
            diag_body = (
                f"Source: {recon.source_detected}\nFormat: {recon.input_format}\n"
                f"Candidates: {recon.candidate_blocks_detected}, Parsed: {recon.parsed_offers_count}\n"
                f"Warnings: {recon.warnings}\n"
            )
            if recon.unparseable_blocks:
                diag_body += "Unparseable:\n" + "\n---\n".join(recon.unparseable_blocks) + "\n"
            if recon.parsed_offers_count == 0:
                diag_body += f"RawLength: {len(raw_content)}\n"
                diag_body += "CapturedExcerpt:\n" + raw_content[:6000]
                if len(raw_content) > 4000:
                    res_idx = -1
                    for marker in ("Latest arrival", "Earliest arrival", "Latest departure", "Go to next result", "Outbound", "Departing flights"):
                        idx = raw_content.find(marker)
                        if idx != -1 and (res_idx == -1 or idx < res_idx):
                            res_idx = idx
                    start_at = res_idx if res_idx != -1 else 4000
                    diag_body += f"\n\nResultsAreaExcerpt (from char {start_at}):\n" + raw_content[start_at : start_at + 6000]
            reporter.write_diagnostic(f"{batch_id}_reconciliation.txt", diag_body)

    return {
        "import_batch_id": batch_id,
        "reconciliation": recon.to_dict(),
        "offers": [o.to_dict() for o in offers],
        "matches": matches,
    }


@app.post("/api/imports")
def import_offers(req: ImportPayloadRequest) -> dict[str, Any]:
    return _run_import_pipeline(
        raw_content=req.raw_content,
        input_format=req.input_format,
        source_name=req.source_name,
        capture_date=req.capture_date or today_iso(),
        search_id=req.search_id,
        origin_default=req.origin_default,
        dest_default=req.destination_default,
        dep_default=req.departure_date_default,
        ret_default=req.return_date_default,
        passenger_signature=req.passenger_signature,
        verification_status=req.verification_status,
        record_source_verification=req.record_source_verification,
        source_url_default=req.source_url_default,
        source_url_type_default=req.source_url_type_default,
    )


@app.post("/api/imports/upload")
async def import_offers_upload(
    file: UploadFile = File(...),
    input_format: str = Form("auto"),
    source_name: str = Form("auto"),
    capture_date: Optional[str] = Form(None),
    search_id: Optional[str] = Form(None),
    origin_default: str = Form(DEFAULT_ORIGIN),
    destination_default: Optional[str] = Form(None),
    departure_date_default: Optional[str] = Form(None),
    return_date_default: Optional[str] = Form(None),
    passenger_signature: str = Form("A1|C0[none]|IL0|IS0"),
    verification_status: str = Form(VerificationStatus.USER_ENTERED.value),
    record_source_verification: bool = Form(False),
) -> dict[str, Any]:
    raw_bytes = await file.read(MAX_IMPORT_BYTES + 1)
    if len(raw_bytes) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds 2 MiB limit.")
    text = raw_bytes.decode("utf-8", errors="replace")
    return _run_import_pipeline(
        raw_content=text,
        input_format=input_format,
        source_name=source_name,
        capture_date=capture_date or today_iso(),
        search_id=search_id or None,
        origin_default=origin_default,
        dest_default=destination_default or None,
        dep_default=departure_date_default or None,
        ret_default=return_date_default or None,
        passenger_signature=passenger_signature,
        verification_status=verification_status,
        record_source_verification=record_source_verification,
    )


@app.patch("/api/offers/{offer_id}")
def confirm_offer_fields(offer_id: str, req: OfferUpdateRequest) -> dict[str, Any]:
    existing = repo.get_offer(offer_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Offer not found.")

    updates: dict[str, Any] = {}
    if req.price_scope and req.price_scope in {s.value for s in PriceScope}:
        updates["price_scope"] = req.price_scope
    if req.price_original is not None:
        dec = parse_decimal_safe(req.price_original)
        if dec is None:
            raise HTTPException(status_code=400, detail="Invalid price_original value.")
        updates["price_original"] = dec
    if req.currency_original is not None:
        cur = req.currency_original.strip().upper()
        if len(cur) != 3 or not cur.isalpha():
            raise HTTPException(status_code=400, detail="Invalid 3-letter currency code.")
        updates["currency_original"] = cur

    # Recompute CZK if price/currency updated or missing
    eff_price = updates.get("price_original", existing.price_original)
    eff_cur = updates.get("currency_original", existing.currency_original)
    if eff_price is not None and eff_cur:
        czk, rate = fx_service.convert_to_czk(eff_price, eff_cur, allow_network=False)
        if czk is not None and rate is not None:
            updates["price_czk"] = czk
            updates["fx_source"] = rate.source
            updates["fx_rate_date"] = rate.rate_date
            updates["fx_rate_used"] = rate.czk_per_unit
            updates["fx_fetched_at"] = rate.fetched_at

    for field_name in ("outbound_airline", "return_airline", "operating_airline", "fare_conditions"):
        val = getattr(req, field_name)
        if val is not None and val.strip():
            updates[field_name] = val.strip()[:80]
    if req.baggage_info and req.baggage_info in {b.value for b in BaggageStatus}:
        updates["baggage_info"] = req.baggage_info
    if req.outbound_stops is not None:
        updates["outbound_stops"] = req.outbound_stops
    if req.return_stops is not None:
        updates["return_stops"] = req.return_stops
    if req.origin_actual:
        updates["origin_actual"] = validate_iata(req.origin_actual, "origin_actual")
    if req.destination_actual:
        updates["destination_actual"] = validate_iata(req.destination_actual, "destination_actual")
    if req.departure_date:
        updates["departure_date"] = parse_iso_date(req.departure_date, "departure_date").isoformat()
    if req.return_date:
        updates["return_date"] = parse_iso_date(req.return_date, "return_date").isoformat()

    eff_out_d = req.outbound_duration_min if req.outbound_duration_min is not None else existing.outbound_duration_min
    eff_ret_d = req.return_duration_min if req.return_duration_min is not None else existing.return_duration_min
    eff_lay = req.layover_included if req.layover_included in ("YES", "NO", "UNKNOWN") else existing.layover_included
    if req.outbound_duration_min is not None:
        updates["outbound_duration_min"] = req.outbound_duration_min
    if req.return_duration_min is not None:
        updates["return_duration_min"] = req.return_duration_min
    if req.layover_included in ("YES", "NO", "UNKNOWN"):
        updates["layover_included"] = eff_lay
    if eff_out_d is not None and eff_ret_d is not None and eff_lay == "YES":
        updates["total_journey_duration_min"] = eff_out_d + eff_ret_d
    elif eff_lay == "NO":
        updates["total_journey_duration_min"] = None

    eff_orig = updates.get("origin_actual", existing.origin_actual)
    eff_dest = updates.get("destination_actual", existing.destination_actual)
    mismatch = False
    m_reasons = []
    if eff_orig and eff_orig != existing.origin_requested:
        mismatch = True
        m_reasons.append(f"Origin mismatch: requested {existing.origin_requested}, got {eff_orig}")
    if existing.destination_requested and eff_dest and eff_dest != existing.destination_requested:
        mismatch = True
        m_reasons.append(f"Destination mismatch: requested {existing.destination_requested}, got {eff_dest}")
    updates["airport_mismatch"] = mismatch
    updates["airport_mismatch_reason"] = "; ".join(m_reasons) if m_reasons else None

    probe_fields = {k: v for k, v in updates.items() if k in existing.__dataclass_fields__}
    probe_offer = replace(existing, **probe_fields)
    q_level, q_reasons, needs_rev = classify_offer_quality(probe_offer, require_fx_czk=True)
    updates["quality_level"] = q_level
    updates["quality_reasons"] = q_reasons
    updates["needs_review"] = needs_rev
    if not needs_rev:
        updates["uncertain_fields"] = []

    updated = repo.update_offer_fields(offer_id, updates)
    return updated.to_dict() if updated else {}


@app.get("/api/rankings")
def get_rankings(
    search_id: Optional[str] = None,
    value_per_hour: float = DEFAULT_VALUE_PER_HOUR_CZK,
    destination: Optional[str] = None,
    route: Optional[str] = None,
    source: Optional[str] = None,
    pax_signature: Optional[str] = None,
    include_all: bool = False,
) -> dict[str, Any]:
    if value_per_hour < 0 or value_per_hour > 10000:
        raise HTTPException(status_code=400, detail="value_per_hour must be between 0 and 10000 CZK.")

    all_searches = repo.list_searches(limit=50)
    all_offers = repo.list_offers()
    try:
        result = isolate_and_rank_for_search(
            searches=all_searches,
            all_offers=all_offers,
            search_id=search_id,
            value_per_hour_czk=value_per_hour,
            route=route,
            source=source,
            pax_signature=pax_signature,
            include_all=include_all,
            destination=destination,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    result["filter_meta"]["calculated_at"] = utc_now_iso()
    return result


@app.get("/api/rankings/ai-prompt")
def get_rankings_ai_prompt(
    search_id: Optional[str] = None,
    value_per_hour: float = DEFAULT_VALUE_PER_HOUR_CZK,
    destination: Optional[str] = None,
    route: Optional[str] = None,
    source: Optional[str] = None,
    pax_signature: Optional[str] = None,
    include_all: bool = False,
    preferences: str = "",
) -> dict[str, Any]:
    ranking_data = get_rankings(
        search_id=(search_id or "").strip() or None,
        value_per_hour=value_per_hour,
        destination=(destination or "").strip() or None,
        route=(route or "").strip() or None,
        source=(source or "").strip() or None,
        pax_signature=(pax_signature or "").strip() or None,
        include_all=include_all,
    )
    prompt = build_ai_decision_prompt(ranking_data, repo.list_fx_rates(), user_preferences=preferences)
    return {
        "prompt": prompt,
        "char_count": len(prompt),
        "generated_at": utc_now_iso(),
    }


@app.get("/api/rankings/export")
def export_rankings_html(
    search_id: Optional[str] = None,
    value_per_hour: float = DEFAULT_VALUE_PER_HOUR_CZK,
    destination: Optional[str] = None,
    route: Optional[str] = None,
    source: Optional[str] = None,
    pax_signature: Optional[str] = None,
    include_all: bool = False,
    note: str = "",
) -> HTMLResponse:
    ranking_data = get_rankings(
        search_id=(search_id or "").strip() or None,
        value_per_hour=value_per_hour,
        destination=(destination or "").strip() or None,
        route=(route or "").strip() or None,
        source=(source or "").strip() or None,
        pax_signature=(pax_signature or "").strip() or None,
        include_all=include_all,
    )
    doc = build_shareable_html_report(ranking_data, repo.list_fx_rates(), user_note=note)
    stamp = utc_now_iso()[:10]
    filename = f"flight-scout-report-{stamp}.html"
    return HTMLResponse(
        content=doc,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/api/explorer")
def get_explorer(
    search_id: Optional[str] = None,
    pax_signature: Optional[str] = None,
    source: Optional[str] = None,
    quality_level: Optional[str] = None,
    price_scope: Optional[str] = None,
    needs_review: Optional[bool] = None,
    min_czk: Optional[float] = None,
    max_czk: Optional[float] = None,
    q: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    if min_czk is not None and min_czk < 0:
        raise HTTPException(status_code=400, detail="min_czk must be >= 0.")
    if max_czk is not None and max_czk < 0:
        raise HTTPException(status_code=400, detail="max_czk must be >= 0.")
    if min_czk is not None and max_czk is not None and min_czk > max_czk:
        raise HTTPException(status_code=400, detail="min_czk cannot exceed max_czk.")
    return repo.query_explorer_offers(
        search_id=search_id or None,
        pax_signature=pax_signature or None,
        source=source or None,
        quality_level=quality_level or None,
        price_scope=price_scope or None,
        needs_review=needs_review,
        min_czk=min_czk,
        max_czk=max_czk,
        q=q,
        limit=limit,
        offset=offset,
    )


@app.get("/api/history")
def get_history() -> dict[str, Any]:
    return {
        "import_batches": repo.list_import_batches(limit=30),
        "matches": repo.list_matches(limit=100),
        "source_verifications": repo.list_source_verifications(),
        "offers_count": len(repo.list_offers()),
    }


@app.get("/api/fx")
def get_fx_rates() -> list[dict[str, Any]]:
    return repo.list_fx_rates()


@app.post("/api/fx/refresh")
def refresh_fx_rates() -> dict[str, Any]:
    source, count, warnings = fx_service.refresh_rates()
    if reporter:
        reporter.log_info(f"FX refresh result: source={source}, count={count}, warnings={len(warnings)}")
    return {"source": source, "count": count, "warnings": warnings, "rates": repo.list_fx_rates()}


@app.post("/api/fx/manual")
def set_manual_fx(req: ManualFxRequest) -> dict[str, Any]:
    dec = parse_decimal_safe(req.czk_per_unit)
    if dec is None or dec <= 0:
        raise HTTPException(status_code=400, detail="Invalid FX rate.")
    try:
        r_date = parse_iso_date(req.rate_date, "rate_date").isoformat() if req.rate_date else today_iso()
        rec = fx_service.set_manual_rate(req.currency, dec, r_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return rec.to_dict()


@app.get("/api/auto/status")
def get_auto_status() -> dict[str, Any]:
    st = auto_runner.get_status()
    st["system_resources"] = assess_parallel_capacity()
    return st


@app.post("/api/auto/start")
def start_auto_run(req: AutoRunStartRequest) -> dict[str, Any]:
    detail = repo.get_search_detail(req.search_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Search not found.")
    origin = detail["origin"]
    pax_sig = (detail.get("passengers") or {}).get("signature", "Unknown")

    skip_src_set = {s.strip() for s in (req.skip_sources or []) if s.strip()}
    chosen_links: list[tuple[str, dict[str, Any]]] = []
    batch_label = ""
    batches = detail.get("batches") or []
    cap = req.max_links
    if req.batch_id:
        for b in batches:
            if b["batch_id"] == req.batch_id:
                b_lbl = b.get("label", "Batch")
                links_slice = [lnk for lnk in (b.get("links") or []) if lnk.get("source") not in skip_src_set]
                if cap is not None:
                    links_slice = links_slice[:cap]
                chosen_links = [(b_lbl, lnk) for lnk in links_slice]
                batch_label = b_lbl
                break
        if not chosen_links:
            raise HTTPException(status_code=404, detail="Requested batch not found (or all providers skipped).")
    else:
        for b in batches:
            b_lbl = b.get("label", "Batch")
            for lnk in b.get("links") or []:
                if not lnk.get("opened_or_researched") and lnk.get("source") not in skip_src_set:
                    chosen_links.append((b_lbl, lnk))
                    if cap is not None and len(chosen_links) >= cap:
                        break
            if not req.run_all_batches and chosen_links:
                break
            if cap is not None and len(chosen_links) >= cap:
                break
        if not chosen_links:
            raise HTTPException(status_code=400, detail="All remaining links are already researched or excluded.")
        unique_batches = len({b_lbl for b_lbl, _ in chosen_links})
        skipped_note = f", excluding {', '.join(sorted(skip_src_set))}" if skip_src_set else ""
        batch_label = f"All pending ({len(chosen_links)} links across {unique_batches} batches{skipped_note})"

    tasks = [
        AutoRunLinkTask(
            link_id=lnk["link_id"],
            search_id=req.search_id,
            source=lnk["source"],
            origin=origin,
            destination=lnk["destination"],
            departure_date=lnk["departure_date"],
            return_date=lnk["return_date"],
            passenger_signature=pax_sig,
            url=lnk["url"],
            batch_label=b_lbl,
        )
        for b_lbl, lnk in chosen_links
    ]
    pacing_ranges = {
        "slow": (90.0, 180.0),
        "moderate": (40.0, 80.0),
        "gentle": (15.0, 30.0),
    }
    d_min, d_max = pacing_ranges.get((req.pacing_mode or "slow").lower(), (90.0, 180.0))

    try:
        return auto_runner.start(
            tasks,
            search_id=req.search_id,
            batch_label=batch_label,
            auto_skip_captcha=req.auto_skip_captcha,
            stop_on_captcha=req.stop_on_captcha,
            delay_min_s=d_min,
            delay_max_s=d_max,
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/auto/resume")
def resume_auto_run() -> dict[str, Any]:
    return auto_runner.resume_capture()


@app.post("/api/auto/skip")
def skip_auto_link() -> dict[str, Any]:
    return auto_runner.skip_current()


@app.post("/api/auto/skip-provider")
def skip_auto_provider() -> dict[str, Any]:
    return auto_runner.skip_provider()


@app.post("/api/auto/stop")
def stop_auto_run() -> dict[str, Any]:
    return auto_runner.stop()


class LoginBrowserRequest(BaseModel):
    url: Optional[str] = "https://www.google.com/travel/flights"
    urls: Optional[list[str]] = None


@app.get("/api/browser/login-status")
def get_browser_login_status() -> dict[str, Any]:
    return auto_runner.get_login_status()


@app.post("/api/browser/open-login")
def open_browser_login(req: LoginBrowserRequest) -> dict[str, Any]:
    target_url = req.url or "https://www.google.com/travel/flights"
    try:
        return auto_runner.open_login_browser(target_url, urls=req.urls)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/browser/close-login")
def close_browser_login() -> dict[str, Any]:
    return auto_runner.close_login_browser()



@app.post("/api/shutdown")
def shutdown_server() -> dict[str, Any]:
    """Gracefully stop any active browser run and terminate this local server process."""
    pid = os.getpid()
    if reporter:
        reporter.log_info(f"Shutdown requested from localhost UI (PID {pid}).")
    auto_runner.stop()
    auto_runner.close_login_browser()

    def _terminate_soon() -> None:
        try:
            pid_file = DATA_DIR / "flight_scout.pid"
            if pid_file.exists() and pid_file.read_text(encoding="utf-8").strip() == str(pid):
                pid_file.unlink()
        except OSError:
            pass
        os.kill(pid, signal.SIGTERM)

    timer = threading.Timer(0.35, _terminate_soon)
    timer.daemon = True
    timer.start()
    return {"status": "TERMINATING", "pid": pid}


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
