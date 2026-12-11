"""Open-Meteo weather forecast and ERA5-Land archive adapter.

This adapter only fetches meteorological inputs. Air-quality estimates from
Open-Meteo's CAMS product are intentionally kept outside this module because
they are modeled forecasts, not a verified historical station archive.
"""

from __future__ import annotations

import json
import time
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from agentweather.domain import DataSemantics, SourceQuery, SourceValue
from agentweather.errors import SourceFetchError

AdapterKind = Literal["forecast", "archive", "historical_forecast"]

_ENDPOINTS = {
    "forecast": "https://api.open-meteo.com/v1/forecast",
    "archive": "https://archive-api.open-meteo.com/v1/archive",
    "historical_forecast": "https://historical-forecast-api.open-meteo.com/v1/forecast",
}

_FIELDS: dict[str, tuple[str, str]] = {
    "temperature_c": ("temperature_2m", "°C"),
    "relative_humidity_pct": ("relative_humidity_2m", "%"),
    "precipitation_mm": ("precipitation", "mm"),
    "precipitation_probability_pct": ("precipitation_probability", "%"),
    "wind_speed_m_s": ("wind_speed_10m", "m/s"),
    "wind_direction_deg": ("wind_direction_10m", "°"),
    "uv_index": ("uv_index", "index"),
}

_ARCHIVE_VARIABLES = frozenset(
    {
        "temperature_c",
        "relative_humidity_pct",
        "precipitation_mm",
        "wind_speed_m_s",
        "wind_direction_deg",
    }
)
_HISTORICAL_FORECAST_VARIABLES = frozenset(_FIELDS)


class OpenMeteoWeatherAdapter:
    """Fetch UTC hourly weather for one configured Karachi location.

    ``archive`` pins a named reanalysis product. The separate
    ``historical_forecast`` product preserves forecast semantics and exposes
    fields such as UV index and precipitation probability. Deployments must
    comply with the provider's current license and attribution terms.
    """

    def __init__(
        self,
        kind: AdapterKind,
        *,
        timeout_seconds: float = 30.0,
        archive_model: str = "era5",
    ) -> None:
        if kind not in _ENDPOINTS:
            raise ValueError("kind must be 'forecast' or 'archive'")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero")
        if archive_model not in {"era5_land", "era5"}:
            raise ValueError("archive_model must be 'era5_land' or 'era5'")
        self.kind = kind
        self.timeout_seconds = timeout_seconds
        self.archive_model = archive_model

    def fetch(self, query: SourceQuery) -> list[SourceValue]:
        """Fetch records in the half-open UTC interval [start_utc, end_utc)."""
        self._validate_query(query)
        selected = self._selected_variables(query.variables)
        if not selected:
            return []

        start_utc = query.start_utc.astimezone(UTC)
        end_utc = query.end_utc.astimezone(UTC)
        last_included = end_utc - timedelta(microseconds=1)
        params: dict[str, str] = {
            "latitude": format(query.location.latitude, ".6f"),
            "longitude": format(query.location.longitude, ".6f"),
            "hourly": ",".join(field for _, field in selected),
            "start_date": start_utc.date().isoformat(),
            "end_date": last_included.date().isoformat(),
            "timezone": "GMT",
            "timeformat": "iso8601",
            "temperature_unit": "celsius",
            "wind_speed_unit": "ms",
            "precipitation_unit": "mm",
        }
        if self.kind == "archive":
            params["models"] = self.archive_model
        url = f"{_ENDPOINTS[self.kind]}?{urlencode(params)}"
        request = Request(
            url,
            headers={"User-Agent": "AgentWeather/0.1 (+public research project)"},
        )

        payload = None
        for attempt in range(3):
            try:
                with urlopen(request, timeout=self.timeout_seconds) as response:
                    try:
                        payload = json.loads(response.read())
                    except json.JSONDecodeError as exc:
                        raise SourceFetchError("Open-Meteo returned invalid JSON") from exc
                break
            except HTTPError as exc:
                if attempt < 2 and (exc.code == 429 or 500 <= exc.code < 600):
                    retry_after = exc.headers.get("Retry-After", "")
                    try:
                        delay = min(10.0, max(0.2, float(retry_after)))
                    except ValueError:
                        delay = 0.5 * (2**attempt)
                    time.sleep(delay)
                    continue
                raise SourceFetchError(f"Open-Meteo returned HTTP {exc.code}") from exc
            except (URLError, TimeoutError, OSError) as exc:
                if attempt < 2:
                    time.sleep(0.5 * (2**attempt))
                    continue
                raise SourceFetchError("Open-Meteo request failed after three attempts") from exc
        return self._parse_payload(payload, query, selected, start_utc, end_utc)

    def _selected_variables(self, variables: tuple[str, ...]) -> list[tuple[str, str]]:
        if len(set(variables)) != len(variables):
            raise ValueError("SourceQuery variables must be unique")
        available: Collection[str]
        if self.kind == "archive":
            available = _ARCHIVE_VARIABLES
        elif self.kind == "historical_forecast":
            available = _HISTORICAL_FORECAST_VARIABLES
        else:
            available = frozenset(_FIELDS)
        unsupported = set(variables) - available
        if unsupported:
            names = ", ".join(sorted(unsupported))
            raise ValueError(f"Variables are unsupported by Open-Meteo {self.kind}: {names}")
        return [(name, _FIELDS[name][0]) for name in variables]

    def _validate_query(self, query: SourceQuery) -> None:
        if query.start_utc.tzinfo is None or query.start_utc.utcoffset() is None:
            raise ValueError("start_utc must be timezone-aware")
        if query.end_utc.tzinfo is None or query.end_utc.utcoffset() is None:
            raise ValueError("end_utc must be timezone-aware")
        if query.start_utc >= query.end_utc:
            raise ValueError("SourceQuery must have start_utc earlier than end_utc")
        if not -90 <= query.location.latitude <= 90:
            raise ValueError("Location latitude is outside WGS84 bounds")
        if not -180 <= query.location.longitude <= 180:
            raise ValueError("Location longitude is outside WGS84 bounds")

    def _parse_payload(
        self,
        payload: Any,
        query: SourceQuery,
        selected: list[tuple[str, str]],
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[SourceValue]:
        if not isinstance(payload, dict):
            raise SourceFetchError("Open-Meteo response must be a JSON object")
        if payload.get("error"):
            reason = payload.get("reason")
            message = reason if isinstance(reason, str) else "provider rejected the query"
            raise SourceFetchError(f"Open-Meteo query error: {message}")
        hourly = payload.get("hourly")
        units = payload.get("hourly_units")
        if not isinstance(hourly, dict) or not isinstance(units, dict):
            raise SourceFetchError("Open-Meteo response is missing hourly values or units")
        raw_times = hourly.get("time")
        if not isinstance(raw_times, list) or not all(
            isinstance(value, str) for value in raw_times
        ):
            raise SourceFetchError("Open-Meteo response has an invalid hourly time axis")
        times = [self._parse_time(value) for value in raw_times]
        if times != sorted(set(times)):
            raise SourceFetchError("Open-Meteo response times must be unique and increasing")

        fetched_at = datetime.now(UTC)
        grid_latitude = self._optional_coordinate(payload.get("latitude"))
        grid_longitude = self._optional_coordinate(payload.get("longitude"))
        source_product = {
            "forecast": "open_meteo_forecast_best_match",
            "archive": f"open_meteo_{self.archive_model}",
            "historical_forecast": "open_meteo_historical_forecast",
        }[self.kind]
        semantics = cast(
            DataSemantics,
            {
                "forecast": "forecast",
                "archive": "reanalysis",
                "historical_forecast": "historical_forecast",
            }[self.kind],
        )
        records: list[SourceValue] = []

        for variable, field in selected:
            values = hourly.get(field)
            if not isinstance(values, list) or len(values) != len(times):
                raise SourceFetchError(f"Open-Meteo response has an invalid {field} series")
            expected_unit = _FIELDS[variable][1]
            actual_unit = units.get(field)
            if not _unit_matches(variable, actual_unit, expected_unit):
                raise SourceFetchError(
                    f"Open-Meteo returned an unexpected unit for {field}: "
                    f"got {actual_unit!r}, expected {expected_unit!r}"
                )
            for event_time, raw_value in zip(times, values, strict=True):
                if event_time < start_utc or event_time >= end_utc:
                    continue
                value = self._parse_number(raw_value, field)
                records.append(
                    SourceValue(
                        location_id=query.location.location_id,
                        source_id="open_meteo",
                        source_product=source_product,
                        event_time_utc=event_time,
                        fetched_at_utc=fetched_at,
                        variable=variable,
                        value=value,
                        unit=expected_unit,
                        semantics=semantics,
                        grid_latitude=grid_latitude,
                        grid_longitude=grid_longitude,
                        source_metadata=(
                            ("attribution", "Weather data by Open-Meteo.com"),
                            ("license", "CC BY 4.0; free API use is non-commercial"),
                            ("terms_url", "https://open-meteo.com/en/terms"),
                        ),
                        quality_status="valid" if value is not None else "missing",
                    )
                )
        return records

    @staticmethod
    def _parse_time(value: str) -> datetime:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise SourceFetchError("Open-Meteo returned an invalid timestamp") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    @staticmethod
    def _parse_number(value: Any, field: str) -> Decimal | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SourceFetchError(f"Open-Meteo returned a non-numeric value for {field}")
        try:
            number = Decimal(str(value))
        except InvalidOperation as exc:
            raise SourceFetchError(f"Open-Meteo returned an invalid number for {field}") from exc
        if not number.is_finite():
            raise SourceFetchError(f"Open-Meteo returned a non-finite number for {field}")
        return number

    @staticmethod
    def _optional_coordinate(value: Any) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)


def _unit_matches(variable: str, actual: Any, expected: str) -> bool:
    """Match stable unit labels while tolerating provider label capitalization."""
    if actual == expected:
        return True
    if variable == "uv_index" and isinstance(actual, str):
        normalized = " ".join(actual.strip().casefold().replace("_", " ").split())
        return normalized in {"index", "uv index"}
    return False
