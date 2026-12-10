"""Versioned U.S. EPA pollutant windows, sub-indices, and estimates."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Literal, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agentweather.config import SUPPORTED_AQI_METHOD_VERSION
from agentweather.domain import DataSemantics

Pollutant = Literal["pm2_5", "pm10", "o3", "co", "so2", "no2"]
AveragingPeriod = Literal["1h", "8h", "24h"]
AveragingBasis = Literal[
    "24h_block_average",
    "daily_max_1h",
    "daily_max_8h_running_average",
]


class AqiMethodError(ValueError):
    """Input does not satisfy the pinned EPA sub-index method."""


@dataclass(frozen=True, slots=True)
class AqiSourceProvenance:
    """Identity and spatial context for one source contributing to an AQI window."""

    location_id: str
    source_id: str
    source_product: str
    semantics: DataSemantics
    station_id: str | None = None
    latitude: float | None = None
    longitude: float | None = None

    def __post_init__(self) -> None:
        for field_name, value in (
            ("location_id", self.location_id),
            ("source_id", self.source_id),
            ("source_product", self.source_product),
        ):
            if not isinstance(value, str) or not value.strip():
                raise AqiMethodError(f"AQI source provenance requires a non-empty {field_name}")
        if not isinstance(self.semantics, str) or self.semantics not in {
            "observation",
            "reanalysis",
            "historical_forecast",
            "forecast",
            "model_estimate",
        }:
            raise AqiMethodError("AQI source provenance has unsupported data semantics")
        if self.station_id is not None and (
            not isinstance(self.station_id, str) or not self.station_id.strip()
        ):
            raise AqiMethodError("station_id must be non-empty when supplied")
        has_latitude = self.latitude is not None
        has_longitude = self.longitude is not None
        if has_latitude != has_longitude:
            raise AqiMethodError("AQI source coordinates require both latitude and longitude")
        if self.station_id is None and not has_latitude:
            raise AqiMethodError("AQI source provenance requires a station ID or coordinates")
        if has_latitude and has_longitude:
            if (
                isinstance(self.latitude, bool)
                or isinstance(self.longitude, bool)
                or not isinstance(self.latitude, (int, float))
                or not isinstance(self.longitude, (int, float))
                or not math.isfinite(self.latitude)
                or not math.isfinite(self.longitude)
                or not -90 <= self.latitude <= 90
                or not -180 <= self.longitude <= 180
            ):
                raise AqiMethodError("AQI source coordinates are invalid")


@dataclass(frozen=True, slots=True)
class PollutantWindow:
    """One pollutant concentration already aggregated over its stated period."""

    pollutant: Pollutant
    concentration: Decimal
    unit: str
    averaging_period: AveragingPeriod
    averaging_basis: AveragingBasis
    window_start_utc: datetime | None = None
    window_end_utc: datetime | None = None
    provenance: AqiSourceProvenance | None = None


@dataclass(frozen=True, slots=True)
class HourlyConcentration:
    """One hourly mean, timestamped at the end of its UTC interval."""

    interval_end_utc: datetime
    concentration: Decimal | None
    unit: str
    provenance: AqiSourceProvenance | None = None


@dataclass(frozen=True, slots=True)
class AqiSubIndex:
    pollutant: Pollutant
    averaging_period: AveragingPeriod
    index: int
    category: str
    concentration_original: Decimal
    concentration_truncated: Decimal
    unit: str
    method_version: str
    window_start_utc: datetime | None = None
    window_end_utc: datetime | None = None
    provenance: AqiSourceProvenance | None = None


@dataclass(frozen=True, slots=True)
class AqiEstimate:
    """Combined EPA-method estimate and the pollutant indices behind it."""

    index: int
    category: str
    driver_pollutants: tuple[Pollutant, ...]
    required_pollutants: tuple[Pollutant, ...]
    subindices: tuple[AqiSubIndex, ...]
    method_version: str


@dataclass(frozen=True, slots=True)
class _Breakpoint:
    concentration_low: Decimal
    concentration_high: Decimal
    index_low: int
    index_high: int


def build_pollutant_window(
    pollutant: Pollutant,
    hourly_values: Sequence[HourlyConcentration],
    *,
    window_start_utc: datetime,
    window_end_utc: datetime,
) -> PollutantWindow:
    """Build a 1-, 8-, or 24-hour mean from a complete hourly interval.

    Every input timestamp marks the end of one hourly mean. The function only
    accepts exact, contiguous hourly coverage and canonical pollutant units; it
    does not fill missing values or select a daily maximum across windows.
    """
    if pollutant not in _UNITS:
        raise AqiMethodError(f"Unsupported pollutant: {pollutant!r}")
    if window_start_utc.tzinfo is None or window_start_utc.utcoffset() is None:
        raise AqiMethodError("window_start_utc must be timezone-aware")
    if window_end_utc.tzinfo is None or window_end_utc.utcoffset() is None:
        raise AqiMethodError("window_end_utc must be timezone-aware")

    start_utc = window_start_utc.astimezone(UTC)
    end_utc = window_end_utc.astimezone(UTC)
    duration = end_utc - start_utc
    period_by_duration: dict[timedelta, AveragingPeriod] = {
        timedelta(hours=1): "1h",
        timedelta(hours=8): "8h",
        timedelta(hours=24): "24h",
    }
    averaging_period = period_by_duration.get(duration)
    if averaging_period is None:
        raise AqiMethodError("Window duration must be exactly 1, 8, or 24 hours")
    averaging_basis = _BASIS.get((pollutant, averaging_period))
    if averaging_basis is None:
        raise AqiMethodError(
            f"Unsupported EPA averaging period {averaging_period!r} for {pollutant}"
        )
    if start_utc.minute or start_utc.second or start_utc.microsecond:
        raise AqiMethodError("Window boundaries must align to whole UTC hours")

    expected_ends = {
        start_utc + timedelta(hours=hour)
        for hour in range(1, int(duration.total_seconds() // 3600) + 1)
    }
    values_by_end: dict[datetime, Decimal] = {}
    provenances: set[AqiSourceProvenance | None] = set()
    expected_unit = _UNITS[pollutant]
    for sample in hourly_values:
        if sample.interval_end_utc.tzinfo is None or sample.interval_end_utc.utcoffset() is None:
            raise AqiMethodError("Hourly concentration timestamps must be timezone-aware")
        event_time = sample.interval_end_utc.astimezone(UTC)
        if event_time not in expected_ends:
            raise AqiMethodError("Hourly concentration falls outside the requested window")
        if event_time in values_by_end:
            raise AqiMethodError("Duplicate hourly concentration timestamp")
        if sample.unit != expected_unit:
            raise AqiMethodError(
                f"{pollutant} requires normalized unit {expected_unit!r}, got {sample.unit!r}"
            )
        if not isinstance(sample.concentration, Decimal):
            raise AqiMethodError("Hourly concentration must be supplied as Decimal")
        if not sample.concentration.is_finite() or sample.concentration < 0:
            raise AqiMethodError("Hourly concentration must be finite and non-negative")
        values_by_end[event_time] = sample.concentration
        provenances.add(sample.provenance)

    if len(provenances) > 1:
        raise AqiMethodError("Hourly values in one pollutant window must share source provenance")

    missing = expected_ends.difference(values_by_end)
    if missing:
        raise AqiMethodError(
            f"Hourly window is incomplete: {len(missing)} of {len(expected_ends)} values missing"
        )

    concentration = sum(values_by_end.values(), Decimal("0")) / Decimal(len(expected_ends))
    return PollutantWindow(
        pollutant=pollutant,
        concentration=concentration,
        unit=expected_unit,
        averaging_period=averaging_period,
        averaging_basis=averaging_basis,
        window_start_utc=start_utc,
        window_end_utc=end_utc,
        provenance=next(iter(provenances), None),
    )


def build_daily_maximum_window(
    pollutant: Pollutant,
    averaging_period: AveragingPeriod,
    hourly_values: Sequence[HourlyConcentration],
    *,
    reporting_date: date,
    timezone_name: str,
) -> PollutantWindow:
    """Return the daily maximum 1-hour or 8-hour window for one pollutant.

    Ozone 8-hour windows use EPA's 17 local start hours from 07:00 through
    23:00. CO 8-hour windows and supported 1-hour windows use each of the 24
    local start hours. Only complete hourly windows are accepted.
    """
    basis = _BASIS.get((pollutant, averaging_period))
    if basis == "daily_max_1h":
        start_hours = range(24)
    elif pollutant == "o3" and averaging_period == "8h":
        start_hours = range(7, 24)
    elif pollutant == "co" and averaging_period == "8h":
        start_hours = range(24)
    else:
        raise AqiMethodError(
            f"No daily maximum selection rule for {pollutant} {averaging_period}"
        )

    try:
        timezone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise AqiMethodError(f"Unknown timezone: {timezone_name!r}") from exc
    local_day_start = datetime.combine(reporting_date, time.min, tzinfo=timezone)
    local_day_end = datetime.combine(
        reporting_date + timedelta(days=1), time.min, tzinfo=timezone
    )
    day_start_utc = local_day_start.astimezone(UTC)
    day_end_utc = local_day_end.astimezone(UTC)
    if day_end_utc - day_start_utc != timedelta(hours=24):
        raise AqiMethodError("Daily maximum selection requires a 24-hour local day")

    period_hours = int(averaging_period[:-1])
    candidate_bounds = [
        (
            day_start_utc + timedelta(hours=start_hour),
            day_start_utc + timedelta(hours=start_hour + period_hours),
        )
        for start_hour in start_hours
    ]
    expected_ends = {
        start + timedelta(hours=hour)
        for start, _ in candidate_bounds
        for hour in range(1, period_hours + 1)
    }

    expected_unit = _UNITS[pollutant]
    values_by_end: dict[datetime, HourlyConcentration] = {}
    provenances: set[AqiSourceProvenance | None] = set()
    for sample in hourly_values:
        if sample.interval_end_utc.tzinfo is None or sample.interval_end_utc.utcoffset() is None:
            raise AqiMethodError("Hourly concentration timestamps must be timezone-aware")
        event_time = sample.interval_end_utc.astimezone(UTC)
        if event_time not in expected_ends:
            continue
        if event_time in values_by_end:
            raise AqiMethodError("Duplicate hourly concentration timestamp")
        if sample.unit != expected_unit:
            raise AqiMethodError(
                f"{pollutant} requires normalized unit {expected_unit!r}, got {sample.unit!r}"
            )
        if not isinstance(sample.concentration, Decimal):
            raise AqiMethodError("Hourly concentration must be supplied as Decimal")
        if not sample.concentration.is_finite() or sample.concentration < 0:
            raise AqiMethodError("Hourly concentration must be finite and non-negative")
        values_by_end[event_time] = HourlyConcentration(
            interval_end_utc=event_time,
            concentration=sample.concentration,
            unit=sample.unit,
            provenance=sample.provenance,
        )
        provenances.add(sample.provenance)

    if len(provenances) > 1:
        raise AqiMethodError(
            "Hourly values in one pollutant day must share source provenance"
        )

    missing = expected_ends.difference(values_by_end)
    if missing:
        raise AqiMethodError(
            f"Daily maximum windows are incomplete: "
            f"{len(missing)} of {len(expected_ends)} hourly values missing"
        )

    candidates = [
        build_pollutant_window(
            pollutant,
            [
                values_by_end[start + timedelta(hours=hour)]
                for hour in range(1, period_hours + 1)
            ],
            window_start_utc=start,
            window_end_utc=end,
        )
        for start, end in candidate_bounds
    ]
    return max(candidates, key=lambda window: window.concentration)


def _bp(
    concentration_low: str,
    concentration_high: str,
    index_low: int,
    index_high: int,
) -> _Breakpoint:
    return _Breakpoint(
        concentration_low=Decimal(concentration_low),
        concentration_high=Decimal(concentration_high),
        index_low=index_low,
        index_high=index_high,
    )


_BREAKPOINTS: dict[tuple[Pollutant, AveragingPeriod], tuple[_Breakpoint, ...]] = {
    ("pm2_5", "24h"): (
        _bp("0.0", "9.0", 0, 50),
        _bp("9.1", "35.4", 51, 100),
        _bp("35.5", "55.4", 101, 150),
        _bp("55.5", "125.4", 151, 200),
        _bp("125.5", "225.4", 201, 300),
        _bp("225.5", "325.4", 301, 500),
    ),
    ("pm10", "24h"): (
        _bp("0", "54", 0, 50),
        _bp("55", "154", 51, 100),
        _bp("155", "254", 101, 150),
        _bp("255", "354", 151, 200),
        _bp("355", "424", 201, 300),
        _bp("425", "604", 301, 500),
    ),
    ("o3", "8h"): (
        _bp("0.000", "0.054", 0, 50),
        _bp("0.055", "0.070", 51, 100),
        _bp("0.071", "0.085", 101, 150),
        _bp("0.086", "0.105", 151, 200),
        _bp("0.106", "0.200", 201, 300),
    ),
    ("o3", "1h"): (
        _bp("0.125", "0.164", 101, 150),
        _bp("0.165", "0.204", 151, 200),
        _bp("0.205", "0.404", 201, 300),
        _bp("0.405", "0.604", 301, 500),
    ),
    ("co", "8h"): (
        _bp("0.0", "4.4", 0, 50),
        _bp("4.5", "9.4", 51, 100),
        _bp("9.5", "12.4", 101, 150),
        _bp("12.5", "15.4", 151, 200),
        _bp("15.5", "30.4", 201, 300),
        _bp("30.5", "50.4", 301, 500),
    ),
    ("so2", "1h"): (
        _bp("0", "35", 0, 50),
        _bp("36", "75", 51, 100),
        _bp("76", "185", 101, 150),
        _bp("186", "304", 151, 200),
    ),
    ("so2", "24h"): (
        _bp("305", "604", 201, 300),
        _bp("605", "1004", 301, 500),
    ),
    ("no2", "1h"): (
        _bp("0", "53", 0, 50),
        _bp("54", "100", 51, 100),
        _bp("101", "360", 101, 150),
        _bp("361", "649", 151, 200),
        _bp("650", "1249", 201, 300),
        _bp("1250", "2049", 301, 500),
    ),
}

_UNITS: dict[Pollutant, str] = {
    "pm2_5": "ug_m3",
    "pm10": "ug_m3",
    "o3": "ppm",
    "co": "ppm",
    "so2": "ppb",
    "no2": "ppb",
}

_TRUNCATION: dict[Pollutant, Decimal] = {
    "pm2_5": Decimal("0.1"),
    "pm10": Decimal("1"),
    "o3": Decimal("0.001"),
    "co": Decimal("0.1"),
    "so2": Decimal("1"),
    "no2": Decimal("1"),
}

_BASIS: dict[tuple[Pollutant, AveragingPeriod], AveragingBasis] = {
    ("pm2_5", "24h"): "24h_block_average",
    ("pm10", "24h"): "24h_block_average",
    ("o3", "8h"): "daily_max_8h_running_average",
    ("o3", "1h"): "daily_max_1h",
    ("co", "8h"): "daily_max_8h_running_average",
    ("so2", "1h"): "daily_max_1h",
    ("so2", "24h"): "24h_block_average",
    ("no2", "1h"): "daily_max_1h",
}


def calculate_us_epa_subindex(
    window: PollutantWindow,
    *,
    allow_ozone_1h: bool = False,
) -> AqiSubIndex:
    """Calculate one EPA sub-index from a validated, correctly averaged input.

    ``allow_ozone_1h`` must only be enabled when the project method policy
    allows this more precautionary alternative. SO2 1-hour values at or above
    305 ppb and O3 8-hour values above 0.200 ppm need a different EPA window;
    this function rejects those inputs rather than silently capping them.
    """
    concentration = _validate_window_concentration(window)
    if window.pollutant == "o3" and window.averaging_period == "1h" and not allow_ozone_1h:
        raise AqiMethodError("Ozone 1-hour AQI requires an explicitly enabled method policy")

    if window.pollutant == "o3" and window.averaging_period == "1h" and concentration < Decimal(
        "0.125"
    ):
        raise AqiMethodError("Ozone 1-hour values below 0.125 ppm have no EPA AQI sub-index")
    if window.pollutant == "o3" and window.averaging_period == "8h" and concentration > Decimal(
        "0.200"
    ):
        raise AqiMethodError(
            "Ozone 8-hour values above 0.200 ppm require an eligible 1-hour window"
        )
    if window.pollutant == "so2" and window.averaging_period == "1h" and concentration >= Decimal(
        "305"
    ):
        raise AqiMethodError("SO2 1-hour values at or above 305 ppb require the EPA 24-hour rule")
    if window.pollutant == "so2" and window.averaging_period == "24h" and concentration < Decimal(
        "305"
    ):
        raise AqiMethodError("SO2 24-hour values below 305 ppb do not define an EPA sub-index")

    breakpoints = _BREAKPOINTS.get((window.pollutant, window.averaging_period))
    if breakpoints is None:
        raise AqiMethodError(
            f"Unsupported EPA averaging period {window.averaging_period!r} for {window.pollutant}"
        )
    matched = next(
        (
            breakpoint
            for breakpoint in breakpoints
            if breakpoint.concentration_low <= concentration <= breakpoint.concentration_high
        ),
        None,
    )
    if matched is None:
        if concentration > breakpoints[-1].concentration_high:
            # EPA directs values above AQI 500 to continue using the same
            # linear slope as the 301–500 segment.
            matched = breakpoints[-1]
        else:
            raise AqiMethodError("Concentration falls outside the pinned EPA breakpoint table")

    index_value = (
        Decimal(matched.index_high - matched.index_low)
        / (matched.concentration_high - matched.concentration_low)
        * (concentration - matched.concentration_low)
        + Decimal(matched.index_low)
    )
    index = int(index_value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return AqiSubIndex(
        pollutant=window.pollutant,
        averaging_period=window.averaging_period,
        index=index,
        category=_category_for_index(index),
        concentration_original=window.concentration,
        concentration_truncated=concentration,
        unit=window.unit,
        method_version=SUPPORTED_AQI_METHOD_VERSION,
        window_start_utc=window.window_start_utc,
        window_end_utc=window.window_end_utc,
        provenance=window.provenance,
    )


def _validate_window_concentration(window: PollutantWindow) -> Decimal:
    if window.pollutant not in _UNITS:
        raise AqiMethodError(f"Unsupported pollutant: {window.pollutant!r}")
    if not isinstance(window.concentration, Decimal):
        raise AqiMethodError("Pollutant concentration must be supplied as Decimal")
    if not window.concentration.is_finite() or window.concentration < 0:
        raise AqiMethodError("Pollutant concentration must be finite and non-negative")
    expected_unit = _UNITS[window.pollutant]
    if window.unit != expected_unit:
        raise AqiMethodError(
            f"{window.pollutant} requires normalized unit {expected_unit!r}, got {window.unit!r}"
        )
    expected_basis = _BASIS.get((window.pollutant, window.averaging_period))
    if expected_basis is None:
        raise AqiMethodError(
            f"Unsupported EPA averaging period {window.averaging_period!r} for {window.pollutant}"
        )
    if window.averaging_basis != expected_basis:
        raise AqiMethodError(
            f"{window.pollutant} {window.averaging_period} requires basis {expected_basis!r}"
        )
    return window.concentration.quantize(_TRUNCATION[window.pollutant], rounding=ROUND_DOWN)


def calculate_us_epa_so2_daily_subindex(
    daily_max_1h: PollutantWindow | None,
    daily_average_24h: PollutantWindow | None,
) -> AqiSubIndex:
    """Apply EPA's SO2 1-hour/24-hour breakpoint selection rule."""
    if (
        daily_max_1h is not None
        and daily_average_24h is not None
        and daily_max_1h.provenance != daily_average_24h.provenance
    ):
        raise AqiMethodError("SO2 1-hour and 24-hour windows must share source provenance")

    hourly_value: Decimal | None = None
    if daily_max_1h is not None:
        if daily_max_1h.pollutant != "so2" or daily_max_1h.averaging_period != "1h":
            raise AqiMethodError("Expected an SO2 daily maximum 1-hour window")
        hourly_value = _validate_window_concentration(daily_max_1h)

    daily_value: Decimal | None = None
    if daily_average_24h is not None:
        if daily_average_24h.pollutant != "so2" or daily_average_24h.averaging_period != "24h":
            raise AqiMethodError("Expected an SO2 24-hour average window")
        daily_value = _validate_window_concentration(daily_average_24h)

    if daily_value is not None and daily_value >= Decimal("305"):
        if daily_average_24h is None:
            raise AqiMethodError("SO2 24-hour concentration window is required")
        return calculate_us_epa_subindex(daily_average_24h)
    if hourly_value is None or daily_max_1h is None:
        raise AqiMethodError("SO2 requires a valid 1-hour window below the 24-hour rule")
    if hourly_value < Decimal("305"):
        return calculate_us_epa_subindex(daily_max_1h)
    if daily_value is None:
        raise AqiMethodError(
            "SO2 daily maximum 1-hour values at or above 305 ppb require a 24-hour average"
        )

    return AqiSubIndex(
        pollutant="so2",
        averaging_period="1h",
        index=200,
        category=_category_for_index(200),
        concentration_original=daily_max_1h.concentration,
        concentration_truncated=hourly_value,
        unit="ppb",
        method_version=SUPPORTED_AQI_METHOD_VERSION,
        window_start_utc=daily_max_1h.window_start_utc,
        window_end_utc=daily_max_1h.window_end_utc,
        provenance=daily_max_1h.provenance,
    )


def calculate_us_epa_overall_aqi(
    windows: Sequence[PollutantWindow],
    *,
    required_pollutants: Sequence[Pollutant],
    allow_ozone_1h: bool = False,
    require_source_provenance: bool = True,
) -> AqiEstimate:
    """Combine validated sub-indices while enforcing an explicit coverage policy.

    EPA's overall AQI is the maximum pollutant sub-index among pollutants
    measured for the area. ``required_pollutants`` is a separate project policy:
    every listed pollutant must have a valid window before an estimate is emitted.
    By default, every window must also carry source provenance and refer to one
    configured location. Set ``require_source_provenance=False`` only for
    calculations that are not being emitted as traceable project estimates.
    """
    required = tuple(required_pollutants)
    if not required:
        raise AqiMethodError("At least one required pollutant must be configured")
    if any(pollutant not in _UNITS for pollutant in required):
        raise AqiMethodError("Required pollutants contain an unsupported pollutant")
    if len(set(required)) != len(required):
        raise AqiMethodError("Required pollutants must be unique")

    if not windows:
        raise AqiMethodError("At least one validated pollutant window is required")

    if require_source_provenance and any(window.provenance is None for window in windows):
        raise AqiMethodError("Every AQI window must include source provenance")
    provenance_locations = {
        window.provenance.location_id
        for window in windows
        if window.provenance is not None
    }
    if len(provenance_locations) > 1:
        raise AqiMethodError("AQI windows must refer to the same location_id")

    seen_windows: set[tuple[Pollutant, AveragingPeriod]] = set()
    for window in windows:
        window_key = (window.pollutant, window.averaging_period)
        if window_key in seen_windows:
            raise AqiMethodError(
                f"Duplicate pollutant window: {window.pollutant} {window.averaging_period}"
            )
        seen_windows.add(window_key)
        if window.pollutant == "so2" and window.averaging_period not in {"1h", "24h"}:
            raise AqiMethodError("SO2 overall AQI requires a 1-hour or 24-hour window")

    so2_windows = [window for window in windows if window.pollutant == "so2"]
    other_windows = [window for window in windows if window.pollutant != "so2"]
    subindices = [
        calculate_us_epa_subindex(window, allow_ozone_1h=allow_ozone_1h)
        for window in other_windows
    ]
    if so2_windows:
        so2_hourly = next(
            (window for window in so2_windows if window.averaging_period == "1h"),
            None,
        )
        so2_daily = next(
            (window for window in so2_windows if window.averaging_period == "24h"),
            None,
        )
        subindices.append(calculate_us_epa_so2_daily_subindex(so2_hourly, so2_daily))

    available = {subindex.pollutant for subindex in subindices}
    missing = sorted(set(required) - available)
    if missing:
        names = ", ".join(missing)
        raise AqiMethodError(f"Missing required pollutant windows: {names}")

    subindices.sort(key=lambda item: (item.pollutant, item.averaging_period))
    overall_index = max(subindex.index for subindex in subindices)
    drivers = tuple(
        sorted(
            {
                subindex.pollutant
                for subindex in subindices
                if subindex.index == overall_index
            }
        )
    )
    return AqiEstimate(
        index=overall_index,
        category=_category_for_index(overall_index),
        driver_pollutants=drivers,
        required_pollutants=tuple(sorted(required)),
        subindices=tuple(subindices),
        method_version=SUPPORTED_AQI_METHOD_VERSION,
    )


def _category_for_index(index: int) -> str:
    if index <= 50:
        return "Good"
    if index <= 100:
        return "Moderate"
    if index <= 150:
        return "Unhealthy for Sensitive Groups"
    if index <= 200:
        return "Unhealthy"
    if index <= 300:
        return "Very Unhealthy"
    return "Hazardous"
