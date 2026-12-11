"""Small immutable records shared by source and pipeline modules."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol

DataSemantics = Literal[
    "observation",
    "reanalysis",
    "historical_forecast",
    "forecast",
    "model_estimate",
]


@dataclass(frozen=True, slots=True)
class Location:
    location_id: str
    name: str
    latitude: float
    longitude: float
    timezone: str


@dataclass(frozen=True, slots=True)
class SourceQuery:
    location: Location
    start_utc: datetime
    end_utc: datetime
    variables: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SourceValue:
    location_id: str
    source_id: str
    source_product: str
    event_time_utc: datetime
    fetched_at_utc: datetime
    variable: str
    value: Decimal | None
    unit: str
    semantics: DataSemantics
    station_id: str | None = None
    grid_latitude: float | None = None
    grid_longitude: float | None = None
    source_metadata: tuple[tuple[str, str], ...] = ()
    quality_status: str = "valid"


class SourceAdapter(Protocol):
    def fetch(self, query: SourceQuery) -> Sequence[SourceValue]: ...
