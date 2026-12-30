"""SQLite (WAL mode) persistence layer for Flight Scout Option A.

Stores searches, deep-link batches/items, FX cache, imported flight offers,
price history snapshots, import reconciliation logs, and real-world source
verification records.
"""

from __future__ import annotations

import json
import os
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from app.models import (
    DeepLinkBatch,
    DeepLinkItem,
    FlightOffer,
    FxRateRecord,
    PassengerComposition,
    SearchPlan,
)
from app.utils.security import sanitize_text_for_log, utc_now_iso

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS searches (
    search_id TEXT PRIMARY KEY,
    origin TEXT NOT NULL,
    destinations_json TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    target_stay_days INTEGER NOT NULL,
    stay_tolerance_days INTEGER NOT NULL,
    passengers_json TEXT NOT NULL,
    value_per_hour_czk REAL NOT NULL,
    theoretical_combinations INTEGER NOT NULL,
    link_represented_combinations INTEGER NOT NULL,
    manual_researched_combinations INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deep_link_batches (
    batch_id TEXT PRIMARY KEY,
    search_id TEXT NOT NULL,
    batch_index INTEGER NOT NULL,
    priority_tier TEXT NOT NULL,
    label TEXT NOT NULL,
    description TEXT NOT NULL,
    covered_combinations INTEGER NOT NULL,
    FOREIGN KEY (search_id) REFERENCES searches(search_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS deep_link_items (
    link_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    search_id TEXT NOT NULL,
    source TEXT NOT NULL,
    destination TEXT NOT NULL,
    departure_date TEXT NOT NULL,
    return_date TEXT NOT NULL,
    stay_days INTEGER NOT NULL,
    priority_tier TEXT NOT NULL,
    url TEXT NOT NULL,
    supported_params_json TEXT NOT NULL,
    unsupported_params_json TEXT NOT NULL,
    covered_combinations INTEGER NOT NULL,
    omitted_combinations INTEGER NOT NULL,
    caveat TEXT NOT NULL,
    opened_or_researched INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (batch_id) REFERENCES deep_link_batches(batch_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS fx_rates (
    currency TEXT PRIMARY KEY,
    czk_per_unit TEXT NOT NULL,
    source TEXT NOT NULL,
    rate_date TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_batches (
    import_batch_id TEXT PRIMARY KEY,
    search_id TEXT,
    autorun_run_id TEXT,
    source_name TEXT NOT NULL,
    capture_date TEXT NOT NULL,
    input_format TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    candidate_blocks_detected INTEGER NOT NULL,
    parsed_offers_count INTEGER NOT NULL,
    needs_review_count INTEGER NOT NULL,
    unparseable_blocks_json TEXT NOT NULL,
    warnings_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS offers (
    offer_id TEXT PRIMARY KEY,
    search_id TEXT,
    import_batch_id TEXT NOT NULL,
    autorun_run_id TEXT,
    source_name TEXT NOT NULL,
    capture_date TEXT NOT NULL,
    input_format TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    origin_requested TEXT NOT NULL,
    destination_requested TEXT,
    origin_actual TEXT,
    destination_actual TEXT,
    airport_mismatch INTEGER NOT NULL DEFAULT 0,
    airport_mismatch_reason TEXT,
    departure_date TEXT,
    return_date TEXT,
    outbound_airline TEXT NOT NULL,
    return_airline TEXT NOT NULL,
    operating_airline TEXT NOT NULL,
    outbound_flight_numbers_json TEXT NOT NULL,
    return_flight_numbers_json TEXT NOT NULL,
    outbound_duration_min INTEGER,
    return_duration_min INTEGER,
    layover_included TEXT NOT NULL,
    total_journey_duration_min INTEGER,
    outbound_stops INTEGER,
    return_stops INTEGER,
    baggage_info TEXT NOT NULL,
    fare_conditions TEXT NOT NULL,
    passenger_signature TEXT NOT NULL,
    price_original TEXT,
    currency_original TEXT,
    price_scope TEXT NOT NULL,
    price_czk TEXT,
    fx_source TEXT,
    fx_rate_date TEXT,
    fx_rate_used TEXT,
    fx_fetched_at TEXT,
    freshness TEXT NOT NULL,
    source_url TEXT,
    source_url_type TEXT NOT NULL DEFAULT 'NONE',
    uncertain_fields_json TEXT NOT NULL,
    needs_review INTEGER NOT NULL DEFAULT 0,
    quality_level TEXT NOT NULL DEFAULT 'UNVERIFIED',
    quality_reasons_json TEXT NOT NULL DEFAULT '[]',
    raw_excerpt TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    FOREIGN KEY (import_batch_id) REFERENCES import_batches(import_batch_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS offer_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    new_offer_id TEXT NOT NULL,
    previous_offer_id TEXT,
    match_type TEXT NOT NULL,
    previous_price_czk TEXT,
    new_price_czk TEXT,
    price_delta_czk TEXT,
    currency_original TEXT,
    previous_price_original TEXT,
    new_price_original TEXT,
    original_price_delta TEXT,
    previous_fx_rate TEXT,
    new_fx_rate TEXT,
    fx_changed INTEGER,
    price_change_note TEXT,
    previous_duration_min INTEGER,
    new_duration_min INTEGER,
    duration_delta_min INTEGER,
    previous_captured_at TEXT,
    reasons_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (new_offer_id) REFERENCES offers(offer_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS source_verifications (
    verification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name TEXT NOT NULL,
    capture_date TEXT NOT NULL,
    input_format TEXT NOT NULL,
    parsed_count INTEGER NOT NULL,
    unresolved_fields_json TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_offers_route_dates
    ON offers(origin_actual, destination_actual, departure_date, return_date);
CREATE INDEX IF NOT EXISTS idx_offers_search
    ON offers(search_id);
CREATE INDEX IF NOT EXISTS idx_links_search
    ON deep_link_items(search_id);
"""


def connect_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    try:
        if db_path.exists():
            os.chmod(db_path, 0o600)
    except OSError:
        pass
    return conn


OFFER_MATCHES_MIGRATIONS: tuple[tuple[str, str], ...] = (
    ("currency_original", "TEXT"),
    ("previous_price_original", "TEXT"),
    ("new_price_original", "TEXT"),
    ("original_price_delta", "TEXT"),
    ("previous_fx_rate", "TEXT"),
    ("new_fx_rate", "TEXT"),
    ("fx_changed", "INTEGER"),
    ("price_change_note", "TEXT"),
)


IMPORT_BATCHES_MIGRATIONS: tuple[tuple[str, str], ...] = (
    ("autorun_run_id", "TEXT"),
)


OFFERS_MIGRATIONS: tuple[tuple[str, str], ...] = (
    ("source_url_type", "TEXT NOT NULL DEFAULT 'NONE'"),
    ("quality_level", "TEXT NOT NULL DEFAULT 'UNVERIFIED'"),
    ("quality_reasons_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("autorun_run_id", "TEXT"),
)


def init_db(db_path: Path) -> None:
    conn = connect_db(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        existing_batch_cols = {
            str(r["name"])
            for r in conn.execute("PRAGMA table_info(import_batches);").fetchall()
        }
        for col_name, col_type in IMPORT_BATCHES_MIGRATIONS:
            if col_name not in existing_batch_cols:
                conn.execute(f"ALTER TABLE import_batches ADD COLUMN {col_name} {col_type};")

        existing_match_cols = {
            str(r["name"])
            for r in conn.execute("PRAGMA table_info(offer_matches);").fetchall()
        }
        for col_name, col_type in OFFER_MATCHES_MIGRATIONS:
            if col_name not in existing_match_cols:
                conn.execute(f"ALTER TABLE offer_matches ADD COLUMN {col_name} {col_type};")

        existing_offer_cols = {
            str(r["name"])
            for r in conn.execute("PRAGMA table_info(offers);").fetchall()
        }
        added_offer_cols: set[str] = set()
        for col_name, col_type in OFFERS_MIGRATIONS:
            if col_name not in existing_offer_cols:
                conn.execute(f"ALTER TABLE offers ADD COLUMN {col_name} {col_type};")
                added_offer_cols.add(col_name)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_offers_autorun ON offers(autorun_run_id);")
        if "source_url_type" in added_offer_cols:
            conn.execute(
                "UPDATE offers SET source_url_type = 'SEARCH_URL' "
                "WHERE source_url IS NOT NULL AND TRIM(source_url) != '' AND source_url_type = 'NONE';"
            )
        if "quality_level" in added_offer_cols:
            conn.execute(
                "UPDATE offers SET quality_level = CASE WHEN needs_review = 0 THEN 'VERIFIED' ELSE 'UNVERIFIED' END;"
            )
    finally:
        conn.close()


class FlightScoutRepository:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        init_db(db_path)

    def _conn(self) -> sqlite3.Connection:
        return connect_db(self.db_path)

    # --- Search plans & deep-link batches ---

    def save_search_with_batches(self, plan: SearchPlan, batches: list[DeepLinkBatch]) -> None:
        conn = self._conn()
        try:
            conn.execute("BEGIN")
            conn.execute(
                """
                INSERT INTO searches (
                    search_id, origin, destinations_json, window_start, window_end,
                    target_stay_days, stay_tolerance_days, passengers_json,
                    value_per_hour_czk, theoretical_combinations,
                    link_represented_combinations, manual_researched_combinations,
                    notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan.search_id,
                    plan.origin,
                    json.dumps(plan.destinations),
                    plan.window_start,
                    plan.window_end,
                    plan.target_stay_days,
                    plan.stay_tolerance_days,
                    json.dumps(plan.passengers.to_dict()),
                    plan.value_per_hour_czk,
                    plan.theoretical_combinations,
                    plan.link_represented_combinations,
                    plan.manual_researched_combinations,
                    plan.notes,
                    plan.created_at,
                ),
            )
            for batch in batches:
                conn.execute(
                    """
                    INSERT INTO deep_link_batches (
                        batch_id, search_id, batch_index, priority_tier,
                        label, description, covered_combinations
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        batch.batch_id,
                        plan.search_id,
                        batch.batch_index,
                        batch.priority_tier,
                        batch.label,
                        batch.description,
                        batch.covered_combinations,
                    ),
                )
                for link in batch.links:
                    conn.execute(
                        """
                        INSERT INTO deep_link_items (
                            link_id, batch_id, search_id, source, destination,
                            departure_date, return_date, stay_days, priority_tier,
                            url, supported_params_json, unsupported_params_json,
                            covered_combinations, omitted_combinations, caveat,
                            opened_or_researched
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            link.link_id,
                            batch.batch_id,
                            plan.search_id,
                            link.source,
                            link.destination,
                            link.departure_date,
                            link.return_date,
                            link.stay_days,
                            link.priority_tier,
                            link.url,
                            json.dumps(link.supported_params),
                            json.dumps(link.unsupported_params),
                            link.covered_combinations,
                            link.omitted_combinations,
                            link.caveat,
                            1 if link.opened_or_researched else 0,
                        ),
                    )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def list_searches(self, limit: int = 20) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM searches ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_search_dict(r) for r in rows]
        finally:
            conn.close()

    def get_search_detail(self, search_id: str) -> Optional[dict[str, Any]]:
        conn = self._conn()
        try:
            s_row = conn.execute(
                "SELECT * FROM searches WHERE search_id = ?", (search_id,)
            ).fetchone()
            if not s_row:
                return None
            search_dict = self._row_to_search_dict(s_row)
            b_rows = conn.execute(
                "SELECT * FROM deep_link_batches WHERE search_id = ? ORDER BY batch_index ASC",
                (search_id,),
            ).fetchall()
            batches = []
            for b in b_rows:
                l_rows = conn.execute(
                    "SELECT * FROM deep_link_items WHERE batch_id = ? ORDER BY departure_date ASC, destination ASC",
                    (b["batch_id"],),
                ).fetchall()
                batches.append(
                    {
                        "batch_id": b["batch_id"],
                        "batch_index": b["batch_index"],
                        "priority_tier": b["priority_tier"],
                        "label": b["label"],
                        "description": b["description"],
                        "covered_combinations": b["covered_combinations"],
                        "links": [
                            {
                                "link_id": l["link_id"],
                                "source": l["source"],
                                "destination": l["destination"],
                                "departure_date": l["departure_date"],
                                "return_date": l["return_date"],
                                "stay_days": l["stay_days"],
                                "priority_tier": l["priority_tier"],
                                "url": l["url"],
                                "supported_params": json.loads(l["supported_params_json"]),
                                "unsupported_params": json.loads(l["unsupported_params_json"]),
                                "covered_combinations": l["covered_combinations"],
                                "omitted_combinations": l["omitted_combinations"],
                                "caveat": l["caveat"],
                                "opened_or_researched": bool(l["opened_or_researched"]),
                            }
                            for l in l_rows
                        ],
                    }
                )
            search_dict["batches"] = batches
            return search_dict
        finally:
            conn.close()

    def mark_link_researched(self, link_id: str, researched: bool = True) -> Optional[dict[str, Any]]:
        conn = self._conn()
        try:
            conn.execute("BEGIN")
            row = conn.execute(
                "SELECT search_id, destination, departure_date, return_date FROM deep_link_items WHERE link_id = ?",
                (link_id,),
            ).fetchone()
            if not row:
                conn.execute("ROLLBACK")
                return None
            conn.execute(
                "UPDATE deep_link_items SET opened_or_researched = ? WHERE link_id = ?",
                (1 if researched else 0, link_id),
            )
            # Count distinct manually researched (destination, dep, ret) date pairs for this search
            count_row = conn.execute(
                """
                SELECT COUNT(DISTINCT destination || '|' || departure_date || '|' || return_date) AS c
                FROM deep_link_items
                WHERE search_id = ? AND opened_or_researched = 1
                """,
                (row["search_id"],),
            ).fetchone()
            manual_count = int(count_row["c"]) if count_row else 0
            conn.execute(
                "UPDATE searches SET manual_researched_combinations = ? WHERE search_id = ?",
                (manual_count, row["search_id"]),
            )
            conn.execute("COMMIT")
            return {"search_id": row["search_id"], "manual_researched_combinations": manual_count}
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def _row_to_search_dict(self, r: sqlite3.Row) -> dict[str, Any]:
        pax_data = json.loads(r["passengers_json"])
        return {
            "search_id": r["search_id"],
            "origin": r["origin"],
            "destinations": json.loads(r["destinations_json"]),
            "window_start": r["window_start"],
            "window_end": r["window_end"],
            "target_stay_days": r["target_stay_days"],
            "stay_tolerance_days": r["stay_tolerance_days"],
            "passengers": pax_data,
            "value_per_hour_czk": r["value_per_hour_czk"],
            "theoretical_combinations": r["theoretical_combinations"],
            "link_represented_combinations": r["link_represented_combinations"],
            "manual_researched_combinations": r["manual_researched_combinations"],
            "notes": r["notes"],
            "created_at": r["created_at"],
        }

    # --- FX cache ---

    def save_fx_rates(self, records: list[FxRateRecord]) -> None:
        conn = self._conn()
        try:
            conn.execute("BEGIN")
            for rec in records:
                conn.execute(
                    """
                    INSERT INTO fx_rates (currency, czk_per_unit, source, rate_date, fetched_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(currency) DO UPDATE SET
                        czk_per_unit = excluded.czk_per_unit,
                        source = excluded.source,
                        rate_date = excluded.rate_date,
                        fetched_at = excluded.fetched_at
                    """,
                    (rec.currency.upper(), str(rec.czk_per_unit), rec.source, rec.rate_date, rec.fetched_at),
                )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_fx_rate(self, currency: str) -> Optional[FxRateRecord]:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT * FROM fx_rates WHERE currency = ?",
                (currency.upper(),),
            ).fetchone()
            if not row:
                return None
            return FxRateRecord(
                currency=row["currency"],
                czk_per_unit=Decimal(row["czk_per_unit"]),
                source=row["source"],
                rate_date=row["rate_date"],
                fetched_at=row["fetched_at"],
                is_cached=True,
            )
        finally:
            conn.close()

    def list_fx_rates(self) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            rows = conn.execute("SELECT * FROM fx_rates ORDER BY currency ASC").fetchall()
            return [
                {
                    "currency": r["currency"],
                    "czk_per_unit": r["czk_per_unit"],
                    "source": r["source"],
                    "rate_date": r["rate_date"],
                    "fetched_at": r["fetched_at"],
                }
                for r in rows
            ]
        finally:
            conn.close()

    # --- Offers, imports, matches & source verification ---

    def save_import_batch(
        self,
        import_batch_id: str,
        search_id: Optional[str],
        source_name: str,
        capture_date: str,
        input_format: str,
        verification_status: str,
        candidate_blocks_detected: int,
        parsed_offers_count: int,
        needs_review_count: int,
        unparseable_blocks: list[str],
        warnings: list[str],
        offers: list[FlightOffer],
        matches: list[dict[str, Any]],
        record_source_verification: bool = False,
        autorun_run_id: Optional[str] = None,
    ) -> None:
        now = utc_now_iso()
        conn = self._conn()
        try:
            conn.execute("BEGIN")
            conn.execute(
                """
                INSERT INTO import_batches (
                    import_batch_id, search_id, autorun_run_id, source_name, capture_date,
                    input_format, verification_status, candidate_blocks_detected,
                    parsed_offers_count, needs_review_count,
                    unparseable_blocks_json, warnings_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    import_batch_id,
                    search_id,
                    autorun_run_id,
                    source_name,
                    capture_date,
                    input_format,
                    verification_status,
                    candidate_blocks_detected,
                    parsed_offers_count,
                    needs_review_count,
                    json.dumps(unparseable_blocks),
                    json.dumps(warnings),
                    now,
                ),
            )
            for offer in offers:
                self._insert_offer_row(conn, offer)
            for m in matches:
                fx_flag = None if m.get("fx_changed") is None else (1 if m.get("fx_changed") else 0)
                conn.execute(
                    """
                    INSERT INTO offer_matches (
                        new_offer_id, previous_offer_id, match_type,
                        previous_price_czk, new_price_czk, price_delta_czk,
                        currency_original, previous_price_original, new_price_original,
                        original_price_delta, previous_fx_rate, new_fx_rate,
                        fx_changed, price_change_note,
                        previous_duration_min, new_duration_min, duration_delta_min,
                        previous_captured_at, reasons_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        m["new_offer_id"],
                        m.get("previous_offer_id"),
                        m["match_type"],
                        m.get("previous_price_czk"),
                        m.get("new_price_czk"),
                        m.get("price_delta_czk"),
                        m.get("currency_original"),
                        m.get("previous_price_original"),
                        m.get("new_price_original"),
                        m.get("original_price_delta"),
                        m.get("previous_fx_rate"),
                        m.get("new_fx_rate"),
                        fx_flag,
                        m.get("price_change_note"),
                        m.get("previous_duration_min"),
                        m.get("new_duration_min"),
                        m.get("duration_delta_min"),
                        m.get("previous_captured_at"),
                        json.dumps(m.get("reasons", [])),
                        now,
                    ),
                )
            if record_source_verification:
                unresolved = sorted({f for o in offers for f in o.uncertain_fields})
                conn.execute(
                    """
                    INSERT INTO source_verifications (
                        source_name, capture_date, input_format, parsed_count,
                        unresolved_fields_json, verification_status, notes, recorded_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        source_name,
                        capture_date,
                        input_format,
                        parsed_offers_count,
                        json.dumps(unresolved),
                        verification_status,
                        "Recorded from manual import confirmation.",
                        now,
                    ),
                )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def _insert_offer_row(self, conn: sqlite3.Connection, o: FlightOffer) -> None:
        conn.execute(
            """
            INSERT INTO offers (
                offer_id, search_id, import_batch_id, autorun_run_id, source_name, capture_date,
                input_format, verification_status, origin_requested, destination_requested,
                origin_actual, destination_actual, airport_mismatch, airport_mismatch_reason,
                departure_date, return_date, outbound_airline, return_airline, operating_airline,
                outbound_flight_numbers_json, return_flight_numbers_json,
                outbound_duration_min, return_duration_min, layover_included,
                total_journey_duration_min, outbound_stops, return_stops,
                baggage_info, fare_conditions, passenger_signature,
                price_original, currency_original, price_scope, price_czk,
                fx_source, fx_rate_date, fx_rate_used, fx_fetched_at,
                freshness, source_url, source_url_type,
                uncertain_fields_json, needs_review,
                quality_level, quality_reasons_json,
                raw_excerpt, imported_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?,
                ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?,
                ?, ?,
                ?, ?
            )
            """,
            (
                o.offer_id,
                o.search_id,
                o.import_batch_id,
                o.autorun_run_id,
                o.source_name,
                o.capture_date,
                o.input_format,
                o.verification_status,
                o.origin_requested,
                o.destination_requested,
                o.origin_actual,
                o.destination_actual,
                1 if o.airport_mismatch else 0,
                o.airport_mismatch_reason,
                o.departure_date,
                o.return_date,
                o.outbound_airline,
                o.return_airline,
                o.operating_airline,
                json.dumps(o.outbound_flight_numbers),
                json.dumps(o.return_flight_numbers),
                o.outbound_duration_min,
                o.return_duration_min,
                o.layover_included,
                o.total_journey_duration_min,
                o.outbound_stops,
                o.return_stops,
                o.baggage_info,
                o.fare_conditions,
                o.passenger_signature,
                str(o.price_original) if o.price_original is not None else None,
                o.currency_original,
                o.price_scope,
                str(o.price_czk) if o.price_czk is not None else None,
                o.fx_source,
                o.fx_rate_date,
                str(o.fx_rate_used) if o.fx_rate_used is not None else None,
                o.fx_fetched_at,
                o.freshness,
                o.source_url,
                o.source_url_type,
                json.dumps(o.uncertain_fields),
                1 if o.needs_review else 0,
                o.quality_level,
                json.dumps(o.quality_reasons),
                o.raw_excerpt,
                o.imported_at,
            ),
        )

    def update_offer_fields(self, offer_id: str, updates: dict[str, Any]) -> Optional[FlightOffer]:
        allowed = {
            "price_scope",
            "price_original",
            "currency_original",
            "price_czk",
            "fx_source",
            "fx_rate_date",
            "fx_rate_used",
            "fx_fetched_at",
            "outbound_airline",
            "return_airline",
            "operating_airline",
            "outbound_duration_min",
            "return_duration_min",
            "layover_included",
            "total_journey_duration_min",
            "outbound_stops",
            "return_stops",
            "baggage_info",
            "fare_conditions",
            "departure_date",
            "return_date",
            "origin_actual",
            "destination_actual",
            "airport_mismatch",
            "airport_mismatch_reason",
            "source_url",
            "source_url_type",
            "uncertain_fields",
            "needs_review",
            "quality_level",
            "quality_reasons",
        }
        fields = []
        values = []
        for k, v in updates.items():
            if k not in allowed:
                continue
            if k == "uncertain_fields":
                fields.append("uncertain_fields_json = ?")
                values.append(json.dumps(v))
            elif k == "quality_reasons":
                fields.append("quality_reasons_json = ?")
                values.append(json.dumps(v))
            elif k in ("airport_mismatch", "needs_review"):
                fields.append(f"{k} = ?")
                values.append(1 if v else 0)
            elif isinstance(v, Decimal):
                fields.append(f"{k} = ?")
                values.append(str(v))
            else:
                fields.append(f"{k} = ?")
                values.append(v)
        if not fields:
            return self.get_offer(offer_id)
        values.append(offer_id)
        conn = self._conn()
        try:
            conn.execute(f"UPDATE offers SET {', '.join(fields)} WHERE offer_id = ?", tuple(values))
        finally:
            conn.close()
        return self.get_offer(offer_id)

    def get_offer(self, offer_id: str) -> Optional[FlightOffer]:
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM offers WHERE offer_id = ?", (offer_id,)).fetchone()
            return self._row_to_offer(row) if row else None
        finally:
            conn.close()

    def list_offers(self, search_id: Optional[str] = None, exclude_batch_id: Optional[str] = None) -> list[FlightOffer]:
        conn = self._conn()
        try:
            clauses = []
            params: list[Any] = []
            if search_id:
                clauses.append("search_id = ?")
                params.append(search_id)
            if exclude_batch_id:
                clauses.append("import_batch_id != ?")
                params.append(exclude_batch_id)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"SELECT * FROM offers {where} ORDER BY imported_at DESC",
                tuple(params),
            ).fetchall()
            return [self._row_to_offer(r) for r in rows]
        finally:
            conn.close()

    def list_import_batches(self, limit: int = 30) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM import_batches ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [
                {
                    "import_batch_id": r["import_batch_id"],
                    "search_id": r["search_id"],
                    "autorun_run_id": r["autorun_run_id"] if "autorun_run_id" in r.keys() else None,
                    "source_name": r["source_name"],
                    "capture_date": r["capture_date"],
                    "input_format": r["input_format"],
                    "verification_status": r["verification_status"],
                    "candidate_blocks_detected": r["candidate_blocks_detected"],
                    "parsed_offers_count": r["parsed_offers_count"],
                    "needs_review_count": r["needs_review_count"],
                    "unparseable_blocks": json.loads(r["unparseable_blocks_json"]),
                    "warnings": json.loads(r["warnings_json"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
        finally:
            conn.close()

    def list_matches(self, limit: int = 100) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM offer_matches ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [
                {
                    "new_offer_id": r["new_offer_id"],
                    "previous_offer_id": r["previous_offer_id"],
                    "match_type": r["match_type"],
                    "previous_price_czk": r["previous_price_czk"],
                    "new_price_czk": r["new_price_czk"],
                    "price_delta_czk": r["price_delta_czk"],
                    "currency_original": r["currency_original"],
                    "previous_price_original": r["previous_price_original"],
                    "new_price_original": r["new_price_original"],
                    "original_price_delta": r["original_price_delta"],
                    "previous_fx_rate": r["previous_fx_rate"],
                    "new_fx_rate": r["new_fx_rate"],
                    "fx_changed": None if r["fx_changed"] is None else bool(r["fx_changed"]),
                    "price_change_note": r["price_change_note"],
                    "previous_duration_min": r["previous_duration_min"],
                    "new_duration_min": r["new_duration_min"],
                    "duration_delta_min": r["duration_delta_min"],
                    "previous_captured_at": r["previous_captured_at"],
                    "reasons": json.loads(r["reasons_json"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
        finally:
            conn.close()

    def list_source_verifications(self) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM source_verifications ORDER BY recorded_at DESC"
            ).fetchall()
            return [
                {
                    "verification_id": r["verification_id"],
                    "source_name": r["source_name"],
                    "capture_date": r["capture_date"],
                    "input_format": r["input_format"],
                    "parsed_count": r["parsed_count"],
                    "unresolved_fields": json.loads(r["unresolved_fields_json"]),
                    "verification_status": r["verification_status"],
                    "notes": r["notes"],
                    "recorded_at": r["recorded_at"],
                }
                for r in rows
            ]
        finally:
            conn.close()

    def _row_to_offer(self, r: sqlite3.Row) -> FlightOffer:
        keys = set(r.keys())
        source_url = r["source_url"]
        raw_url_type = r["source_url_type"] if "source_url_type" in keys else None
        if raw_url_type in ("DIRECT_URL", "SEARCH_URL"):
            source_url_type = raw_url_type
        elif source_url:
            source_url_type = "SEARCH_URL"
        else:
            source_url_type = "NONE"
        quality_level = r["quality_level"] if "quality_level" in keys and r["quality_level"] else (
            "PARTIALLY_VERIFIED" if r["needs_review"] else "VERIFIED"
        )
        raw_reasons = r["quality_reasons_json"] if "quality_reasons_json" in keys else "[]"
        try:
            quality_reasons = json.loads(raw_reasons or "[]")
        except Exception:
            quality_reasons = []
        return FlightOffer(
            offer_id=r["offer_id"],
            search_id=r["search_id"],
            import_batch_id=r["import_batch_id"],
            autorun_run_id=r["autorun_run_id"] if "autorun_run_id" in keys else None,
            source_name=r["source_name"],
            capture_date=r["capture_date"],
            input_format=r["input_format"],
            verification_status=r["verification_status"],
            origin_requested=r["origin_requested"],
            destination_requested=r["destination_requested"],
            origin_actual=r["origin_actual"],
            destination_actual=r["destination_actual"],
            airport_mismatch=bool(r["airport_mismatch"]),
            airport_mismatch_reason=r["airport_mismatch_reason"],
            departure_date=r["departure_date"],
            return_date=r["return_date"],
            outbound_airline=r["outbound_airline"],
            return_airline=r["return_airline"],
            operating_airline=r["operating_airline"],
            outbound_flight_numbers=json.loads(r["outbound_flight_numbers_json"]),
            return_flight_numbers=json.loads(r["return_flight_numbers_json"]),
            outbound_duration_min=r["outbound_duration_min"],
            return_duration_min=r["return_duration_min"],
            layover_included=r["layover_included"],
            total_journey_duration_min=r["total_journey_duration_min"],
            outbound_stops=r["outbound_stops"],
            return_stops=r["return_stops"],
            baggage_info=r["baggage_info"],
            fare_conditions=r["fare_conditions"],
            passenger_signature=r["passenger_signature"],
            price_original=Decimal(r["price_original"]) if r["price_original"] is not None else None,
            currency_original=r["currency_original"],
            price_scope=r["price_scope"],
            price_czk=Decimal(r["price_czk"]) if r["price_czk"] is not None else None,
            fx_source=r["fx_source"],
            fx_rate_date=r["fx_rate_date"],
            fx_rate_used=Decimal(r["fx_rate_used"]) if r["fx_rate_used"] is not None else None,
            fx_fetched_at=r["fx_fetched_at"],
            freshness=r["freshness"],
            source_url=source_url,
            source_url_type=source_url_type,
            uncertain_fields=json.loads(r["uncertain_fields_json"]),
            needs_review=bool(r["needs_review"]),
            quality_level=quality_level,
            quality_reasons=quality_reasons,
            raw_excerpt=r["raw_excerpt"],
            imported_at=r["imported_at"],
        )

    def query_explorer_offers(
        self,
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
        """Strictly read-only Data Explorer query against SQLite (mode=ro, zero writes)."""
        safe_limit = max(1, min(int(limit or 50), 200))
        safe_offset = max(0, int(offset or 0))
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            search_rows = conn.execute(
                "SELECT search_id, origin, destinations_json, window_start, window_end, passengers_json, created_at "
                "FROM searches ORDER BY created_at DESC LIMIT 100"
            ).fetchall()
            search_labels: dict[str, str] = {}
            available_searches: list[dict[str, str]] = []
            for sr in search_rows:
                dests = ", ".join(json.loads(sr["destinations_json"] or "[]"))
                pax_obj = json.loads(sr["passengers_json"] or "{}")
                pax_short = f"A{pax_obj.get('adults', 1)}|C{len(pax_obj.get('child_ages') or [])}"
                lbl = f"{sr['origin']} → {dests} ({sr['window_start']} – {sr['window_end']}, {pax_short})"
                search_labels[sr["search_id"]] = lbl
                available_searches.append({"search_id": sr["search_id"], "label": lbl})

            all_sources = [r[0] for r in conn.execute("SELECT DISTINCT source_name FROM offers ORDER BY source_name ASC").fetchall() if r[0]]
            all_pax = [r[0] for r in conn.execute("SELECT DISTINCT passenger_signature FROM offers ORDER BY passenger_signature ASC").fetchall() if r[0]]
            all_qualities = [r[0] for r in conn.execute("SELECT DISTINCT quality_level FROM offers WHERE quality_level IS NOT NULL ORDER BY quality_level ASC").fetchall() if r[0]]
            all_scopes = [r[0] for r in conn.execute("SELECT DISTINCT price_scope FROM offers WHERE price_scope IS NOT NULL ORDER BY price_scope ASC").fetchall() if r[0]]

            clauses: list[str] = []
            params: list[Any] = []
            if search_id:
                clauses.append("search_id = ?")
                params.append(search_id)
            if pax_signature:
                clauses.append("passenger_signature = ?")
                params.append(pax_signature)
            if source:
                clauses.append("source_name = ?")
                params.append(source)
            if quality_level:
                clauses.append("UPPER(COALESCE(quality_level, 'UNVERIFIED')) = ?")
                params.append(quality_level.strip().upper())
            if price_scope:
                clauses.append("UPPER(COALESCE(price_scope, 'UNKNOWN')) = ?")
                params.append(price_scope.strip().upper())
            if needs_review is not None:
                clauses.append("needs_review = ?")
                params.append(1 if needs_review else 0)
            if min_czk is not None:
                clauses.append("price_czk IS NOT NULL AND CAST(price_czk AS REAL) >= ?")
                params.append(float(min_czk))
            if max_czk is not None:
                clauses.append("price_czk IS NOT NULL AND CAST(price_czk AS REAL) <= ?")
                params.append(float(max_czk))
            if q and q.strip():
                like = f"%{q.strip()}%"
                clauses.append(
                    "(offer_id LIKE ? OR COALESCE(outbound_airline,'') LIKE ? OR COALESCE(return_airline,'') LIKE ? "
                    "OR COALESCE(origin_actual,'') LIKE ? OR COALESCE(destination_actual,'') LIKE ? "
                    "OR COALESCE(origin_requested,'') LIKE ? OR COALESCE(destination_requested,'') LIKE ? "
                    "OR COALESCE(raw_excerpt,'') LIKE ?)"
                )
                params.extend([like] * 8)

            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            total_matching = int(conn.execute(f"SELECT COUNT(*) FROM offers {where_sql}", tuple(params)).fetchone()[0])
            needs_review_count = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM offers {where_sql} {'AND' if where_sql else 'WHERE'} needs_review = 1",
                    tuple(params),
                ).fetchone()[0]
            )
            by_quality = {
                str(r[0] or "UNVERIFIED").upper(): int(r[1])
                for r in conn.execute(
                    f"SELECT COALESCE(quality_level, 'UNVERIFIED'), COUNT(*) FROM offers {where_sql} GROUP BY UPPER(COALESCE(quality_level, 'UNVERIFIED'))",
                    tuple(params),
                ).fetchall()
            }
            by_scope = {
                str(r[0] or "UNKNOWN").upper(): int(r[1])
                for r in conn.execute(
                    f"SELECT COALESCE(price_scope, 'UNKNOWN'), COUNT(*) FROM offers {where_sql} GROUP BY UPPER(COALESCE(price_scope, 'UNKNOWN'))",
                    tuple(params),
                ).fetchall()
            }
            by_source = {
                str(r[0] or "Unknown"): int(r[1])
                for r in conn.execute(
                    f"SELECT COALESCE(source_name, 'Unknown'), COUNT(*) FROM offers {where_sql} GROUP BY source_name ORDER BY COUNT(*) DESC",
                    tuple(params),
                ).fetchall()
            }

            rows = conn.execute(
                f"SELECT * FROM offers {where_sql} ORDER BY imported_at DESC LIMIT ? OFFSET ?",
                tuple(params) + (safe_limit, safe_offset),
            ).fetchall()

            items: list[dict[str, Any]] = []
            for r in rows:
                offer = self._row_to_offer(r)
                d = offer.to_dict()
                d["search_label"] = search_labels.get(offer.search_id, offer.search_id)
                d["raw_excerpt"] = sanitize_text_for_log(offer.raw_excerpt or "", max_bytes=1600)
                items.append(d)

            return {
                "read_only": True,
                "total_matching": total_matching,
                "limit": safe_limit,
                "offset": safe_offset,
                "summary": {
                    "total_matching": total_matching,
                    "needs_review_count": needs_review_count,
                    "by_quality": by_quality,
                    "by_scope": by_scope,
                    "by_source": by_source,
                },
                "filter_options": {
                    "searches": available_searches,
                    "sources": all_sources,
                    "pax_signatures": all_pax,
                    "quality_levels": all_qualities or ["VERIFIED", "PARTIALLY_VERIFIED", "UNVERIFIED"],
                    "price_scopes": all_scopes or ["TOTAL_ITINERARY", "PER_PASSENGER", "UNKNOWN"],
                },
                "items": items,
            }
        finally:
            conn.close()
