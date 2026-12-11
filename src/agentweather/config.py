"""Project settings and approved location configuration."""

from __future__ import annotations

import math
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SUPPORTED_AQI_STANDARD = "us_epa_method"
SUPPORTED_AQI_METHOD_VERSION = "us_epa_2026"
_ENVIRONMENT_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _local_environment_values(path: Path) -> dict[str, str]:
    """Read simple KEY=value entries from an optional local .env file."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ValueError("Unable to read local .env file") from exc

    parsed: dict[str, str] = {}
    for line_number, line in enumerate(lines, start=1):
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry.startswith("export "):
            entry = entry[len("export ") :].lstrip()

        key, separator, raw_value = entry.partition("=")
        key = key.strip()
        if not separator or not _ENVIRONMENT_KEY.fullmatch(key):
            raise ValueError(f"Invalid .env assignment on line {line_number}")

        raw_value = raw_value.strip()
        if raw_value.startswith(("'", '"')):
            quote = raw_value[0]
            closing_quote = raw_value.find(quote, 1)
            if closing_quote < 0:
                raise ValueError(f"Unclosed quote in .env assignment on line {line_number}")
            value = raw_value[1:closing_quote]
            trailing = raw_value[closing_quote + 1 :].strip()
            if trailing and not trailing.startswith("#"):
                raise ValueError(f"Unexpected text in .env assignment on line {line_number}")
        else:
            comment_start = re.search(r"\s+#", raw_value)
            value = raw_value[: comment_start.start()] if comment_start else raw_value
            value = value.strip()
        parsed[key] = value
    return parsed


def _environment_values(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    if environ is not None:
        return environ
    values = _local_environment_values(Path.cwd() / ".env")
    values.update(os.environ)
    return values


@dataclass(frozen=True, slots=True)
class ProjectSettings:
    """Non-secret settings with optional, repr-safe provider credentials."""

    environment: str
    log_level: str
    config_dir: Path
    database_path: Path
    weather_backfill_years: int
    aqi_standard: str
    aqi_method_version: str
    automatic_drift_retraining_enabled: bool
    openaq_api_key: str | None = field(default=None, repr=False)
    groq_api_key: str | None = field(default=None, repr=False)
    hopsworks_api_key: str | None = field(default=None, repr=False)
    hopsworks_project_name: str | None = field(default=None, repr=False)
    hopsworks_host: str | None = field(default=None, repr=False)

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> ProjectSettings:
        """Parse process settings and local .env values without exposing secrets."""
        values = _environment_values(environ)
        config_value = values.get("AGENTWEATHER_CONFIG_DIR", "config")
        config_dir = Path(config_value).expanduser()
        if not config_dir.is_absolute():
            config_dir = Path.cwd() / config_dir
        database_value = values.get("AGENTWEATHER_DB_PATH", "data/agentweather.sqlite3")
        database_path = Path(database_value).expanduser()
        if not database_path.is_absolute():
            database_path = Path.cwd() / database_path

        try:
            backfill_years = int(values.get("BACKFILL_WEATHER_YEARS", "5"))
        except ValueError as exc:
            raise ValueError("BACKFILL_WEATHER_YEARS must be an integer") from exc
        if not 1 <= backfill_years <= 5:
            raise ValueError("BACKFILL_WEATHER_YEARS must be between 1 and 5")

        aqi_standard = values.get("AQI_STANDARD", SUPPORTED_AQI_STANDARD).strip().lower()
        if aqi_standard != SUPPORTED_AQI_STANDARD:
            raise ValueError(f"AQI_STANDARD must be {SUPPORTED_AQI_STANDARD!r}")

        aqi_method_version = (
            values.get("AQI_METHOD_VERSION", SUPPORTED_AQI_METHOD_VERSION).strip().lower()
        )
        if aqi_method_version != SUPPORTED_AQI_METHOD_VERSION:
            raise ValueError(f"AQI_METHOD_VERSION must be {SUPPORTED_AQI_METHOD_VERSION!r}")

        log_level = values.get("AGENTWEATHER_LOG_LEVEL", "INFO").strip().upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("AGENTWEATHER_LOG_LEVEL must be a standard Python log level")

        retraining_value = values.get("AUTOMATIC_DRIFT_RETRAINING_ENABLED", "false").strip().lower()
        if retraining_value not in {"true", "false"}:
            raise ValueError("AUTOMATIC_DRIFT_RETRAINING_ENABLED must be true or false")

        def optional_secret(name: str) -> str | None:
            value = values.get(name, "").strip()
            return value or None

        return cls(
            environment=values.get("AGENTWEATHER_ENV", "development").strip().lower(),
            log_level=log_level,
            config_dir=config_dir,
            database_path=database_path,
            weather_backfill_years=backfill_years,
            aqi_standard=aqi_standard,
            aqi_method_version=aqi_method_version,
            automatic_drift_retraining_enabled=retraining_value == "true",
            openaq_api_key=optional_secret("OPENAQ_API_KEY"),
            groq_api_key=optional_secret("GROQ_API_KEY"),
            hopsworks_api_key=optional_secret("HOPSWORKS_API_KEY"),
            hopsworks_project_name=optional_secret("HOPSWORKS_PROJECT_NAME"),
            hopsworks_host=optional_secret("HOPSWORKS_HOST"),
        )


@dataclass(frozen=True, slots=True)
class CityConfig:
    city_id: str
    name: str
    country_code: str
    timezone: str


@dataclass(frozen=True, slots=True)
class LocationConfig:
    location_id: str
    name: str
    latitude: float
    longitude: float


@dataclass(frozen=True, slots=True)
class LocationRegistry:
    city: CityConfig
    locations: tuple[LocationConfig, ...]


def _require_mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a TOML table")
    return value


def load_location_registry(path: Path) -> LocationRegistry:
    """Load and validate the static city and five-area registry."""
    try:
        with path.open("rb") as config_file:
            raw = tomllib.load(config_file)
    except OSError as exc:
        raise ValueError(f"Unable to read location configuration: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Invalid TOML in location configuration: {path}") from exc

    city_data = _require_mapping(raw.get("city"), "city")
    city = CityConfig(
        city_id=str(city_data.get("id", "")).strip(),
        name=str(city_data.get("name", "")).strip(),
        country_code=str(city_data.get("country_code", "")).strip().upper(),
        timezone=str(city_data.get("timezone", "")).strip(),
    )
    if not all((city.city_id, city.name, city.country_code, city.timezone)):
        raise ValueError("City id, name, country_code, and timezone are required")
    try:
        ZoneInfo(city.timezone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown city timezone: {city.timezone}") from exc

    raw_locations = raw.get("locations")
    if not isinstance(raw_locations, list) or not raw_locations:
        raise ValueError("At least one location must be configured")

    locations: list[LocationConfig] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw_locations):
        item_data = _require_mapping(item, f"locations[{index}]")
        try:
            latitude = float(item_data["latitude"])
            longitude = float(item_data["longitude"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Location at index {index} needs numeric coordinates") from exc
        location = LocationConfig(
            location_id=str(item_data.get("id", "")).strip(),
            name=str(item_data.get("name", "")).strip(),
            latitude=latitude,
            longitude=longitude,
        )
        if not location.location_id or not location.name:
            raise ValueError(f"Location at index {index} needs an id and name")
        if location.location_id in seen_ids:
            raise ValueError(f"Duplicate location id: {location.location_id}")
        if not math.isfinite(latitude) or not -90 <= latitude <= 90:
            raise ValueError(f"Invalid latitude for {location.location_id}")
        if not math.isfinite(longitude) or not -180 <= longitude <= 180:
            raise ValueError(f"Invalid longitude for {location.location_id}")
        seen_ids.add(location.location_id)
        locations.append(location)

    if city.city_id != "karachi":
        raise ValueError("The approved project city id is 'karachi'")
    if len(locations) != 5:
        raise ValueError("The approved project scope requires exactly five Karachi locations")

    return LocationRegistry(city=city, locations=tuple(locations))
