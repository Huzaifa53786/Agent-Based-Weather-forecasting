"""Open-Meteo CAMS global U.S. AQI and UV forecast adapter."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from agentweather.domain import SourceQuery, SourceValue
from agentweather.errors import SourceFetchError

ENDPOINT = "https://air-quality-api.open-meteo.com/v1/air-quality"
SOURCE_PRODUCT = "open_meteo_cams_global_air_quality_forecast"
ATTRIBUTION = "Air quality data from CAMS Global via Open-Meteo.com"

# AQI pollutant sub-indices are returned by Open-Meteo in its U.S. AQI scale.
# ``aqi`` is composed from the largest available pollutant sub-index.
_FIELDS: dict[str, tuple[str, str]] = {
    "aqi": ("us_aqi", "U.S. AQI"),
    "aqi_pm2_5": ("us_aqi_pm2_5", "U.S. AQI"),
    "aqi_pm10": ("us_aqi_pm10", "U.S. AQI"),
    "aqi_no2": ("us_aqi_nitrogen_dioxide", "U.S. AQI"),
    "aqi_ozone": ("us_aqi_ozone", "U.S. AQI"),
    "aqi_so2": ("us_aqi_sulphur_dioxide", "U.S. AQI"),
    "aqi_co": ("us_aqi_carbon_monoxide", "U.S. AQI"),
    "uv_index_cams": ("uv_index", "index"),
}
_AQI_COMPONENTS = tuple(name for name in _FIELDS if name.startswith("aqi_") and name != "aqi")


class OpenMeteoAirQualityAdapter:
    """Fetch model-grid AQI sub-indices and UV for one configured area."""

    def __init__(self, *, timeout_seconds: float = 30.0) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero")
        self.timeout_seconds = timeout_seconds

    def fetch(self, query: SourceQuery) -> list[SourceValue]:
        if query.start_utc.tzinfo is None or query.end_utc.tzinfo is None:
            raise ValueError("Air-quality query times must be timezone-aware")
        if query.start_utc >= query.end_utc:
            raise ValueError("Air-quality query start must be earlier than its end")
        if len(set(query.variables)) != len(query.variables):
            raise ValueError("Air-quality query variables must be unique")
        unsupported = set(query.variables) - set(_FIELDS)
        if unsupported:
            raise ValueError(f"Unsupported air-quality variables: {', '.join(sorted(unsupported))}")
        if not query.variables:
            return []

        requested_fields = [_FIELDS[name][0] for name in query.variables]
        # The aggregate is audited against the six pollutant-specific U.S. AQI
        # values even when a caller only asks for the aggregate.
        fields = list(
            dict.fromkeys([*requested_fields, *(_FIELDS[name][0] for name in _AQI_COMPONENTS)])
        )
        params = {
            "latitude": format(query.location.latitude, ".6f"),
            "longitude": format(query.location.longitude, ".6f"),
            "hourly": ",".join(fields),
            "forecast_hours": "72",
            "timezone": "GMT",
            "timeformat": "iso8601",
            "domains": "cams_global",
        }
        request = Request(
            f"{ENDPOINT}?{urlencode(params)}",
            headers={"User-Agent": "AgentWeather/0.1 (+public research project)"},
        )
        payload: Any = None
        for attempt in range(3):
            try:
                with urlopen(request, timeout=self.timeout_seconds) as response:
                    try:
                        payload = json.loads(response.read())
                    except json.JSONDecodeError as exc:
                        raise SourceFetchError(
                            "Open-Meteo air-quality response was not valid JSON"
                        ) from exc
                break
            except HTTPError as exc:
                if attempt < 2 and (exc.code == 429 or 500 <= exc.code < 600):
                    time.sleep(min(4.0, 0.5 * (2**attempt)))
                    continue
                raise SourceFetchError(
                    f"Open-Meteo air-quality API returned HTTP {exc.code}"
                ) from exc
            except (URLError, TimeoutError, OSError) as exc:
                if attempt < 2:
                    time.sleep(0.5 * (2**attempt))
                    continue
                raise SourceFetchError(
                    "Open-Meteo air-quality request failed after three attempts"
                ) from exc
        return self._parse(payload, query, fields)

    def _parse(self, payload: Any, query: SourceQuery, fields: list[str]) -> list[SourceValue]:
        if not isinstance(payload, dict):
            raise SourceFetchError("Open-Meteo air-quality response must be a JSON object")
        if payload.get("error"):
            reason = payload.get("reason")
            message = reason if isinstance(reason, str) else "provider rejected the query"
            raise SourceFetchError(f"Open-Meteo air-quality query error: {message}")
        hourly, units = payload.get("hourly"), payload.get("hourly_units")
        if not isinstance(hourly, dict) or not isinstance(units, dict):
            raise SourceFetchError("Air-quality response is missing hourly values or units")
        raw_times = hourly.get("time")
        if not isinstance(raw_times, list) or not all(
            isinstance(value, str) for value in raw_times
        ):
            raise SourceFetchError("Air-quality response has an invalid time axis")
        times = [_parse_time(value) for value in raw_times]
        if times != sorted(set(times)):
            raise SourceFetchError("Air-quality timestamps must be unique and increasing")

        series: dict[str, list[Decimal | None]] = {}
        field_to_variable = {field: variable for variable, (field, _) in _FIELDS.items()}
        for field in fields:
            values = hourly.get(field)
            if not isinstance(values, list) or len(values) != len(times):
                raise SourceFetchError(f"Air-quality response has an invalid {field} series")
            variable = field_to_variable[field]
            unit = units.get(field)
            if not _unit_matches(variable, unit):
                raise SourceFetchError(f"Unexpected unit for air-quality field {field}: {unit!r}")
            series[variable] = [_parse_number(value, field) for value in values]

        fetched_at = datetime.now(UTC)
        grid_latitude = _coordinate(payload.get("latitude"))
        grid_longitude = _coordinate(payload.get("longitude"))
        records: list[SourceValue] = []
        for index, event_time in enumerate(times):
            if event_time < query.start_utc.astimezone(
                UTC
            ) or event_time >= query.end_utc.astimezone(UTC):
                continue
            component_values: dict[str, Decimal] = {}
            for variable in _AQI_COMPONENTS:
                values = series.get(variable)
                value = values[index] if values is not None else None
                if value is not None:
                    component_values[variable] = value
            provider_aggregate = series.get("aqi", [None] * len(times))[index]
            component_max = max(component_values.values()) if component_values else None
            if (
                provider_aggregate is not None
                and component_max is not None
                and abs(provider_aggregate - component_max) > Decimal("1")
            ):
                aggregate_value = None
                aggregate_quality = "provider_component_mismatch"
            else:
                aggregate_value = component_max if component_max is not None else provider_aggregate
                aggregate_quality = "valid" if aggregate_value is not None else "missing"
            driver_pollutants = [
                variable.removeprefix("aqi_")
                for variable, value in component_values.items()
                if value == component_max
            ]
            component_json = json.dumps(
                {name: float(value) for name, value in component_values.items()},
                sort_keys=True,
            )
            for variable in query.variables:
                value = aggregate_value if variable == "aqi" else series[variable][index]
                if variable == "aqi":
                    unit = "AQI"
                    quality_status = aggregate_quality
                else:
                    unit = _FIELDS[variable][1]
                    quality_status = "valid" if value is not None else "missing"
                records.append(
                    SourceValue(
                        location_id=query.location.location_id,
                        source_id="open_meteo",
                        source_product=SOURCE_PRODUCT,
                        event_time_utc=event_time,
                        fetched_at_utc=fetched_at,
                        variable=variable,
                        value=value,
                        unit=unit,
                        semantics="forecast",
                        grid_latitude=grid_latitude,
                        grid_longitude=grid_longitude,
                        source_metadata=(
                            ("attribution", ATTRIBUTION),
                            ("license", "CC BY 4.0; free API use is non-commercial"),
                            ("terms_url", "https://open-meteo.com/en/terms"),
                            ("api_documentation", "https://open-meteo.com/en/docs/air-quality-api"),
                            ("domain", "cams_global"),
                            ("grid_resolution_km", "about 45"),
                            (
                                "aqi_method",
                                "Open-Meteo U.S. AQI pollutant sub-indices; aggregate=max",
                            ),
                            ("aqi_standard", "us_epa_method"),
                            ("aqi_driver_pollutants", ",".join(driver_pollutants)),
                            ("aqi_subindices_json", component_json),
                        ),
                        quality_status=quality_status,
                    )
                )
        return records


def _parse_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SourceFetchError("Open-Meteo returned an invalid air-quality timestamp") from exc
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _parse_number(value: Any, field: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SourceFetchError(f"Open-Meteo returned a non-numeric {field} value")
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise SourceFetchError(f"Open-Meteo returned an invalid {field} value") from exc
    if not number.is_finite() or number < 0:
        raise SourceFetchError(f"Open-Meteo returned a non-finite or negative {field} value")
    return number


def _unit_matches(variable: str, actual: Any) -> bool:
    if not isinstance(actual, str):
        return False
    normalized = "".join(character for character in actual.casefold() if character.isalnum())
    if variable == "uv_index_cams":
        return normalized in {"index", "uvindex"}
    return normalized in {"usaqi", "usairqualityindex", "usindex"}


def _coordinate(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)
