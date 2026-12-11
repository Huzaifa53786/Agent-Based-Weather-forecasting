"""Idempotent local SQLite ledger used for development and review."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import uuid4

from agentweather.domain import SourceValue

_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS weather_values (
    location_id TEXT NOT NULL,
    event_time_utc TEXT NOT NULL,
    variable TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_product TEXT NOT NULL,
    fetched_at_utc TEXT NOT NULL,
    value TEXT,
    unit TEXT NOT NULL,
    semantics TEXT NOT NULL,
    station_id TEXT,
    grid_latitude REAL,
    grid_longitude REAL,
    source_metadata_json TEXT NOT NULL,
    quality_status TEXT NOT NULL,
    PRIMARY KEY (location_id, event_time_utc, variable, source_id, source_product)
);
CREATE INDEX IF NOT EXISTS ix_weather_time ON weather_values(event_time_utc);
CREATE INDEX IF NOT EXISTS ix_weather_location_variable
    ON weather_values(location_id, variable, event_time_utc);
CREATE TABLE IF NOT EXISTS forecasts (
    forecast_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    origin_time_utc TEXT NOT NULL,
    target_time_utc TEXT NOT NULL,
    metric TEXT NOT NULL,
    value REAL,
    unit TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT,
    source_id TEXT,
    model_version TEXT,
    provenance_json TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    UNIQUE (location_id, origin_time_utc, target_time_utc, metric, run_id)
);
CREATE INDEX IF NOT EXISTS ix_forecasts_target ON forecasts(target_time_utc, location_id);
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    occurred_at_utc TEXT NOT NULL,
    run_id TEXT,
    location_id TEXT,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_events_type_time ON events(event_type, occurred_at_utc);
CREATE TABLE IF NOT EXISTS model_registry (
    model_version TEXT PRIMARY KEY,
    target TEXT NOT NULL,
    algorithm TEXT NOT NULL,
    artifact_path TEXT NOT NULL,
    feature_schema_json TEXT NOT NULL,
    evaluation_json TEXT NOT NULL,
    training_start_utc TEXT NOT NULL,
    training_end_utc TEXT NOT NULL,
    code_revision TEXT,
    eligible INTEGER NOT NULL,
    promoted_at_utc TEXT,
    status TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_models_target ON model_registry(target, created_at_utc);
"""

_SCHEMA_INIT_LOCK = Lock()
_INITIALIZED_DATABASES: set[Path] = set()


def connect(path: Path) -> sqlite3.Connection:
    """Create an initialized local connection with safe row access."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    resolved_path = path.resolve()
    if resolved_path not in _INITIALIZED_DATABASES:
        with _SCHEMA_INIT_LOCK:
            if resolved_path not in _INITIALIZED_DATABASES:
                connection.executescript(_SCHEMA)
                _INITIALIZED_DATABASES.add(resolved_path)
    return connection


def connect_readonly(path: Path) -> sqlite3.Connection:
    """Open an existing database without allowing dashboard-side writes."""
    if not path.is_file():
        raise FileNotFoundError(path)
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


@contextmanager
def session(path: Path, *, readonly: bool = False) -> Iterator[sqlite3.Connection]:
    """Commit/rollback transactions and always close the SQLite handle."""
    connection = connect_readonly(path) if readonly else connect(path)
    try:
        yield connection
        if not readonly:
            connection.commit()
    except BaseException:
        if not readonly:
            connection.rollback()
        raise
    finally:
        connection.close()


def persist_source_values(path: Path, values: list[SourceValue]) -> int:
    """Upsert normalized source records; repeated intervals are safe to replay."""
    rows = [
        (
            value.location_id,
            value.event_time_utc.astimezone(UTC).isoformat(),
            value.variable,
            value.source_id,
            value.source_product,
            value.fetched_at_utc.astimezone(UTC).isoformat(),
            str(value.value) if value.value is not None else None,
            value.unit,
            value.semantics,
            value.station_id,
            value.grid_latitude,
            value.grid_longitude,
            json.dumps(dict(value.source_metadata), sort_keys=True),
            value.quality_status,
        )
        for value in values
    ]
    with session(path) as connection:
        connection.executemany(
            """INSERT INTO weather_values VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(location_id, event_time_utc, variable, source_id, source_product)
               DO UPDATE SET fetched_at_utc=excluded.fetched_at_utc,
                   value=excluded.value, unit=excluded.unit, semantics=excluded.semantics,
                   station_id=excluded.station_id, grid_latitude=excluded.grid_latitude,
                   grid_longitude=excluded.grid_longitude,
                   source_metadata_json=excluded.source_metadata_json,
                   quality_status=excluded.quality_status""",
            rows,
        )
    return len(rows)


def read_weather_rows(
    path: Path,
    *,
    location_id: str | None = None,
    start_utc: datetime | None = None,
    variables: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Return persisted weather rows in event-time order."""
    clauses: list[str] = []
    params: list[Any] = []
    if location_id:
        clauses.append("location_id = ?")
        params.append(location_id)
    if start_utc:
        clauses.append("event_time_utc >= ?")
        params.append(start_utc.astimezone(UTC).isoformat())
    if variables:
        clauses.append(f"variable IN ({','.join('?' for _ in variables)})")
        params.extend(variables)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    if not path.exists():
        return []
    with session(path, readonly=True) as connection:
        rows = connection.execute(
            f"SELECT * FROM weather_values {where} ORDER BY event_time_utc, location_id, variable",
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def record_event(
    path: Path,
    event_type: str,
    status: str,
    payload: dict[str, Any],
    *,
    run_id: str | None = None,
    location_id: str | None = None,
    occurred_at_utc: datetime | None = None,
) -> str:
    """Append one schema-versioned operational event without secret values."""
    event_id = str(uuid4())
    occurred = (occurred_at_utc or datetime.now(UTC)).astimezone(UTC).isoformat()
    safe_payload = {"schema_version": 1, **payload}
    with session(path) as connection:
        connection.execute(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                event_id,
                event_type,
                occurred,
                run_id,
                location_id,
                status,
                json.dumps(safe_payload, sort_keys=True, default=_json_default),
            ),
        )
    return event_id


def list_events(
    path: Path, *, event_type: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    """Read the newest operational events for dashboards and reports."""
    if not path.exists():
        return []
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    with session(path, readonly=True) as connection:
        if event_type:
            rows = connection.execute(
                "SELECT * FROM events WHERE event_type=? ORDER BY occurred_at_utc DESC LIMIT ?",
                (event_type, limit),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM events ORDER BY occurred_at_utc DESC LIMIT ?", (limit,)
            ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        results.append(item)
    return results


def latest_forecasts(path: Path, *, location_id: str | None = None) -> list[dict[str, Any]]:
    """Return the latest forecast run per location, target time, and metric."""
    if not path.exists():
        return []
    clause = "AND f.location_id=?" if location_id else ""
    params: tuple[Any, ...] = (location_id,) if location_id else ()
    with session(path, readonly=True) as connection:
        rows = connection.execute(
            f"""SELECT f.* FROM forecasts f
                JOIN (SELECT location_id, metric, MAX(created_at_utc) AS latest
                      FROM forecasts GROUP BY location_id, metric) x
                  ON f.location_id=x.location_id AND f.metric=x.metric
                 AND f.created_at_utc=x.latest
                WHERE 1=1 {clause} ORDER BY f.location_id, f.metric""",
            params,
        ).fetchall()
    output = []
    for row in rows:
        item = dict(row)
        item["provenance"] = json.loads(item.pop("provenance_json"))
        output.append(item)
    return output


def list_forecast_rows(path: Path, *, limit: int = 100000) -> list[dict[str, Any]]:
    """Read persisted ledger rows for delayed-label evaluation."""
    if not path.exists():
        return []
    if not 1 <= limit <= 500000:
        raise ValueError("limit must be between 1 and 500000")
    with session(path, readonly=True) as connection:
        rows = connection.execute(
            "SELECT * FROM forecasts ORDER BY target_time_utc DESC LIMIT ?", (limit,)
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["provenance"] = json.loads(item.pop("provenance_json"))
        result.append(item)
    return result


def database_summary(path: Path) -> dict[str, int | str | None]:
    """Summarize database coverage without exposing raw measurement values."""
    if not path.exists():
        return {"weather_rows": 0, "locations": 0, "earliest_utc": None, "latest_utc": None}
    with session(path, readonly=True) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS n, COUNT(DISTINCT location_id) AS locations, "
            "MIN(event_time_utc) AS earliest, MAX(event_time_utc) AS latest FROM weather_values"
        ).fetchone()
    return {
        "weather_rows": int(row["n"]),
        "locations": int(row["locations"]),
        "earliest_utc": row["earliest"],
        "latest_utc": row["latest"],
    }


def insert_forecast_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    """Persist forecast points and explicit unavailable states."""
    with session(path) as connection:
        connection.executemany(
            """INSERT OR IGNORE INTO forecasts VALUES
               (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    str(uuid4()),
                    row["run_id"],
                    row["location_id"],
                    row["origin_time_utc"],
                    row["target_time_utc"],
                    row["metric"],
                    row.get("value"),
                    row["unit"],
                    row["status"],
                    row.get("reason"),
                    row.get("source_id"),
                    row.get("model_version"),
                    json.dumps(row.get("provenance", {}), sort_keys=True),
                    row["created_at_utc"],
                )
                for row in rows
            ],
        )


def save_model_record(path: Path, record: dict[str, Any]) -> None:
    """Register a candidate and atomically retire any previous active model."""
    with session(path) as connection:
        if record["promote"]:
            connection.execute(
                "UPDATE model_registry SET status='retired' WHERE target=? AND status='active'",
                (record["target"],),
            )
        connection.execute(
            """INSERT INTO model_registry VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(model_version) DO UPDATE SET
               evaluation_json=excluded.evaluation_json,
               eligible=excluded.eligible,
               promoted_at_utc=excluded.promoted_at_utc,
               status=excluded.status""",
            (
                record["model_version"],
                record["target"],
                record["algorithm"],
                record["artifact_path"],
                json.dumps(record["feature_schema"], sort_keys=True),
                json.dumps(record["evaluation"], sort_keys=True),
                record["training_start_utc"],
                record["training_end_utc"],
                record.get("code_revision"),
                int(record["eligible"]),
                record.get("promoted_at_utc"),
                record["status"],
                record["created_at_utc"],
            ),
        )


def list_models(path: Path, *, target: str | None = None) -> list[dict[str, Any]]:
    """List registered models without deserializing artifacts."""
    if not path.exists():
        return []
    with session(path, readonly=True) as connection:
        if target:
            rows = connection.execute(
                "SELECT * FROM model_registry WHERE target=? ORDER BY created_at_utc DESC",
                (target,),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM model_registry ORDER BY created_at_utc DESC"
            ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["feature_schema"] = json.loads(item.pop("feature_schema_json"))
        item["evaluation"] = json.loads(item.pop("evaluation_json"))
        item["eligible"] = bool(item["eligible"])
        result.append(item)
    return result


def active_model(path: Path, *, target: str) -> dict[str, Any] | None:
    """Return the active model registry row without loading the artifact."""
    models = [record for record in list_models(path, target=target) if record["status"] == "active"]
    return models[0] if models else None


def _json_default(value: Any) -> str:
    if isinstance(value, (datetime, Decimal, Path)):
        return str(value)
    raise TypeError(f"Value of type {type(value).__name__} is not JSON serializable")
