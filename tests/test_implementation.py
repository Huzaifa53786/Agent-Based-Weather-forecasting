"""Local regression checks for the completed AgentWeather implementation."""

from __future__ import annotations

import math
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from agentweather.agents.workflow import run_workflow
from agentweather.aqi import (
    AqiMethodError,
    AqiSourceProvenance,
    HourlyConcentration,
    PollutantWindow,
    build_daily_maximum_window,
    build_pollutant_window,
    calculate_us_epa_overall_aqi,
    calculate_us_epa_so2_daily_subindex,
    calculate_us_epa_subindex,
)
from agentweather.config import ProjectSettings, load_location_registry
from agentweather.domain import Location, SourceQuery, SourceValue
from agentweather.drift.monitor import should_retrain
from agentweather.errors import SourceFetchError
from agentweather.models.training import train_target
from agentweather.pipeline.features import (
    build_origin_features,
    build_supervised_dataset,
)
from agentweather.sources.open_meteo import OpenMeteoWeatherAdapter
from agentweather.storage.sqlite import (
    connect_readonly,
    database_summary,
    latest_forecasts,
    list_events,
    persist_source_values,
    read_weather_rows,
)

ROOT = Path(__file__).resolve().parents[1]


class ImplementationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.database_path = Path(self.temp_dir.name) / "agentweather.sqlite3"
        self.registry = load_location_registry(ROOT / "config" / "locations.toml")

    def test_open_meteo_parser_preserves_timestamp_units_and_grid(self) -> None:
        adapter = OpenMeteoWeatherAdapter("forecast")
        location = Location("saddar", "Saddar", 24.86, 67.03, "Asia/Karachi")
        start = datetime(2026, 12, 10, tzinfo=UTC)
        end = start + timedelta(hours=1)
        query = SourceQuery(location, start, end, ("temperature_c",))
        payload = {
            "latitude": 24.875,
            "longitude": 67.0,
            "hourly": {"time": ["2026-12-10T00:00"], "temperature_2m": [28.5]},
            "hourly_units": {"temperature_2m": "°C"},
        }
        values = adapter._parse_payload(
            payload, query, [("temperature_c", "temperature_2m")], start, end
        )
        self.assertEqual(len(values), 1)
        self.assertEqual(values[0].value, Decimal("28.5"))
        self.assertEqual(values[0].grid_latitude, 24.875)
        self.assertEqual(values[0].semantics, "forecast")

    def test_archive_rejects_forecast_only_variables(self) -> None:
        adapter = OpenMeteoWeatherAdapter("archive")
        with self.assertRaisesRegex(ValueError, "unsupported"):
            adapter._selected_variables(("precipitation_probability_pct",))
        historical_forecast = OpenMeteoWeatherAdapter("historical_forecast")
        self.assertEqual(
            historical_forecast._selected_variables(("uv_index",)),
            [("uv_index", "uv_index")],
        )

    def test_open_meteo_uv_index_unit_label_is_case_insensitive(self) -> None:
        adapter = OpenMeteoWeatherAdapter("forecast")
        location = Location("saddar", "Saddar", 24.86, 67.03, "Asia/Karachi")
        start = datetime(2026, 12, 10, tzinfo=UTC)
        end = start + timedelta(hours=1)
        query = SourceQuery(location, start, end, ("uv_index",))
        payload = {
            "latitude": 24.875,
            "longitude": 67.0,
            "hourly": {"time": ["2026-12-10T00:00"], "uv_index": [5.0]},
            "hourly_units": {"uv_index": "UV Index"},
        }
        values = adapter._parse_payload(payload, query, [("uv_index", "uv_index")], start, end)
        self.assertEqual(values[0].unit, "index")

    def test_live_forecast_keeps_core_metrics_if_uv_unit_is_rejected(self) -> None:
        from agentweather.pipeline.forecasting import OUTPUTS, run_forecast_agent

        origin = datetime(2026, 12, 11, 12, tzinfo=UTC)

        def fake_fetch(_adapter: OpenMeteoWeatherAdapter, query: SourceQuery) -> list[SourceValue]:
            if "uv_index" in query.variables:
                raise SourceFetchError(
                    "Open-Meteo returned an unexpected unit for uv_index: got 'unknown'"
                )
            return [
                SourceValue(
                    location_id=query.location.location_id,
                    source_id="open_meteo",
                    source_product="open_meteo_forecast_best_match",
                    event_time_utc=origin + timedelta(hours=24),
                    fetched_at_utc=origin,
                    variable=variable,
                    value=Decimal("1"),
                    unit=OUTPUTS[variable],
                    semantics="forecast",
                )
                for variable in query.variables
            ]

        with patch(
            "agentweather.pipeline.ingestion.OpenMeteoWeatherAdapter.fetch",
            autospec=True,
            side_effect=fake_fetch,
        ):
            result = run_forecast_agent(
                self.registry,
                self.database_path,
                origin_utc=origin,
                fetch_live=True,
            )

        self.assertEqual(result["available_count"], 30)
        self.assertEqual(result["source_fallback_count"], 30)
        self.assertEqual(result["ingestion"]["error_count"], 5)
        clifton = latest_forecasts(self.database_path, location_id="clifton_beach")
        statuses = {item["metric"]: item["status"] for item in clifton}
        self.assertEqual(statuses["temperature_c"], "provider_forecast")
        self.assertEqual(statuses["uv_index"], "unavailable")

    def test_storage_upserts_are_idempotent_and_retain_lineage(self) -> None:
        moment = datetime(2026, 12, 10, tzinfo=UTC)
        row = SourceValue(
            location_id="saddar",
            source_id="open_meteo",
            source_product="open_meteo_era5",
            event_time_utc=moment,
            fetched_at_utc=moment,
            variable="temperature_c",
            value=Decimal("26.1"),
            unit="°C",
            semantics="reanalysis",
            grid_latitude=24.875,
            grid_longitude=67.0,
            source_metadata=(("attribution", "Weather data by Open-Meteo.com"),),
        )
        self.assertEqual(persist_source_values(self.database_path, [row]), 1)
        self.assertEqual(persist_source_values(self.database_path, [row]), 1)
        stored = read_weather_rows(self.database_path)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["grid_latitude"], 24.875)
        self.assertEqual(database_summary(self.database_path)["weather_rows"], 1)

    def test_wal_dashboard_reader_does_not_block_backfill_writes(self) -> None:
        start = datetime(2026, 12, 10, tzinfo=UTC)
        initial = SourceValue(
            location_id="saddar",
            source_id="open_meteo",
            source_product="era5",
            event_time_utc=start,
            fetched_at_utc=start,
            variable="temperature_c",
            value=Decimal("27.0"),
            unit="°C",
            semantics="reanalysis",
        )
        persist_source_values(self.database_path, [initial])
        reader = connect_readonly(self.database_path)
        self.addCleanup(reader.close)
        reader.execute("BEGIN")
        self.assertEqual(reader.execute("SELECT COUNT(*) FROM weather_values").fetchone()[0], 1)

        next_hour = SourceValue(
            location_id="saddar",
            source_id="open_meteo",
            source_product="era5",
            event_time_utc=start + timedelta(hours=1),
            fetched_at_utc=start + timedelta(hours=1),
            variable="temperature_c",
            value=Decimal("27.2"),
            unit="°C",
            semantics="reanalysis",
        )
        persist_source_values(self.database_path, [next_hour])
        self.assertEqual(reader.execute("SELECT COUNT(*) FROM weather_values").fetchone()[0], 1)
        reader.commit()
        self.assertEqual(len(read_weather_rows(self.database_path)), 2)

    def test_supervised_dataset_never_bridges_missing_hours(self) -> None:
        start = pd.Timestamp("2026-01-01T00:00:00Z")
        times = [start + pd.Timedelta(hours=hour) for hour in range(48) if hour != 24]
        frame = pd.DataFrame(
            {
                "location_id": "saddar",
                "event_time_utc": times,
                "temperature_c": [float(hour) for hour in range(48) if hour != 24],
            }
        )
        dataset = build_supervised_dataset(
            frame,
            self.registry.locations,
            target="temperature_c",
            horizon_hours=24,
        )
        self.assertTrue(not dataset.empty)
        self.assertTrue(
            all(
                pd.Timestamp(target) - pd.Timestamp(origin) == pd.Timedelta(hours=24)
                for origin, target in zip(
                    dataset["origin_time_utc"], dataset["target_time_utc"], strict=True
                )
            )
        )
        self.assertNotIn(start.isoformat(), set(dataset["origin_time_utc"]))

    def test_wind_direction_features_encode_angles_as_vectors(self) -> None:
        start = pd.Timestamp("2026-01-01T00:00:00Z")
        frame = pd.DataFrame(
            {
                "location_id": "clifton_beach",
                "event_time_utc": [
                    start,
                    start + pd.Timedelta(hours=1),
                    start + pd.Timedelta(hours=2),
                ],
                "wind_direction_deg": [359.0, 0.0, 1.0],
            }
        )
        features = build_origin_features(
            frame,
            (self.registry.locations[0],),
            (start + pd.Timedelta(hours=2)).to_pydatetime(),
        ).iloc[0]
        self.assertAlmostEqual(
            float(features["wind_direction_sin_current"]), math.sin(math.radians(1)), places=6
        )
        self.assertAlmostEqual(
            float(features["wind_direction_cos_current"]), math.cos(math.radians(1)), places=6
        )
        self.assertLess(abs(float(features["wind_direction_sin_mean_3h"])), 0.01)
        self.assertGreater(float(features["wind_direction_cos_mean_3h"]), 0.99)

    def test_drift_retraining_safeguards_are_explicit(self) -> None:
        blocked = should_retrain(
            confirmed_drift=True,
            matured_count=100,
            last_triggered_at_utc=None,
            runs_today=0,
            training_active=False,
            automatic_enabled=False,
            reference_available=True,
        )
        self.assertFalse(blocked.requested)
        self.assertFalse(blocked.safeguards["automatic_retraining_enabled"])
        allowed = should_retrain(
            confirmed_drift=True,
            matured_count=100,
            last_triggered_at_utc=None,
            runs_today=0,
            training_active=False,
            automatic_enabled=True,
            reference_available=True,
        )
        self.assertTrue(allowed.requested)

    def test_unverified_target_training_is_blocked_and_recorded(self) -> None:
        for target in ("aqi", "uv_index", "precipitation_probability_pct"):
            with self.subTest(target=target):
                result = train_target(self.registry, self.database_path, target)
                self.assertEqual(result["status"], "blocked")
                self.assertTrue(result["reason"])
        self.assertEqual(
            len(list_events(self.database_path, event_type="training")),
            3,
        )

    def test_epa_2026_pm25_breakpoints_and_truncation(self) -> None:
        good = calculate_us_epa_subindex(self._pm25_window("9.0"))
        boundary = calculate_us_epa_subindex(self._pm25_window("9.1"))
        truncated = calculate_us_epa_subindex(self._pm25_window("35.49"))
        self.assertEqual((good.index, good.category), (50, "Good"))
        self.assertEqual((boundary.index, boundary.category), (51, "Moderate"))
        self.assertEqual(truncated.concentration_truncated, Decimal("35.4"))
        self.assertEqual(truncated.index, 100)
        self.assertEqual(truncated.method_version, "us_epa_2026")

    def test_ozone_one_hour_policy_and_high_eight_hour_gate(self) -> None:
        ozone_1h = PollutantWindow(
            pollutant="o3",
            concentration=Decimal("0.125"),
            unit="ppm",
            averaging_period="1h",
            averaging_basis="daily_max_1h",
        )
        with self.assertRaises(AqiMethodError):
            calculate_us_epa_subindex(ozone_1h)
        self.assertEqual(calculate_us_epa_subindex(ozone_1h, allow_ozone_1h=True).index, 101)
        ozone_8h = PollutantWindow(
            pollutant="o3",
            concentration=Decimal("0.201"),
            unit="ppm",
            averaging_period="8h",
            averaging_basis="daily_max_8h_running_average",
        )
        with self.assertRaises(AqiMethodError):
            calculate_us_epa_subindex(ozone_8h)

    def test_so2_daily_rule_returns_fixed_200_edge_case(self) -> None:
        provenance = self._aqi_provenance()
        hourly = PollutantWindow(
            pollutant="so2",
            concentration=Decimal("305"),
            unit="ppb",
            averaging_period="1h",
            averaging_basis="daily_max_1h",
            provenance=provenance,
        )
        daily = PollutantWindow(
            pollutant="so2",
            concentration=Decimal("304"),
            unit="ppb",
            averaging_period="24h",
            averaging_basis="24h_block_average",
            provenance=provenance,
        )
        result = calculate_us_epa_so2_daily_subindex(hourly, daily)
        self.assertEqual((result.index, result.category), (200, "Unhealthy"))

    def test_pollutant_window_requires_complete_hours_and_matching_provenance(self) -> None:
        start = datetime(2026, 12, 10, tzinfo=UTC)
        end = start + timedelta(hours=8)
        provenance = self._aqi_provenance()
        samples = [
            HourlyConcentration(
                interval_end_utc=start + timedelta(hours=hour),
                concentration=Decimal(str(hour)),
                unit="ppm",
                provenance=provenance,
            )
            for hour in range(1, 9)
        ]
        window = build_pollutant_window("co", samples, window_start_utc=start, window_end_utc=end)
        self.assertEqual(window.concentration, Decimal("4.5"))
        with self.assertRaises(AqiMethodError):
            build_pollutant_window("co", samples[:-1], window_start_utc=start, window_end_utc=end)
        mixed = [*samples[:-1], samples[-1]]
        mixed[-1] = HourlyConcentration(
            interval_end_utc=mixed[-1].interval_end_utc,
            concentration=mixed[-1].concentration,
            unit=mixed[-1].unit,
            provenance=self._aqi_provenance(station_id="different-station"),
        )
        with self.assertRaises(AqiMethodError):
            build_pollutant_window("co", mixed, window_start_utc=start, window_end_utc=end)

    def test_ozone_daily_max_uses_complete_local_start_hour_candidates(self) -> None:
        from zoneinfo import ZoneInfo

        report_date = datetime(2026, 12, 10).date()
        timezone_name = "Asia/Karachi"
        local_start = datetime.combine(
            report_date, datetime.min.time(), tzinfo=ZoneInfo(timezone_name)
        )
        day_start_utc = local_start.astimezone(UTC)
        provenance = self._aqi_provenance()
        elevated_ends = {day_start_utc + timedelta(hours=hour) for hour in range(13, 21)}
        samples = [
            HourlyConcentration(
                interval_end_utc=day_start_utc + timedelta(hours=hour),
                concentration=Decimal("0.1")
                if day_start_utc + timedelta(hours=hour) in elevated_ends
                else Decimal("0"),
                unit="ppm",
                provenance=provenance,
            )
            for hour in range(8, 32)
        ]
        window = build_daily_maximum_window(
            "o3",
            "8h",
            samples,
            reporting_date=report_date,
            timezone_name=timezone_name,
        )
        self.assertEqual(window.concentration, Decimal("0.1"))
        self.assertEqual(window.window_start_utc, day_start_utc + timedelta(hours=12))

    def test_overall_aqi_requires_explicit_coverage_and_source_provenance(self) -> None:
        window = self._pm25_window("35.4", provenance=self._aqi_provenance())
        with self.assertRaises(AqiMethodError):
            calculate_us_epa_overall_aqi((window,), required_pollutants=())
        with self.assertRaises(AqiMethodError):
            calculate_us_epa_overall_aqi(
                (self._pm25_window("35.4"),), required_pollutants=("pm2_5",)
            )
        with self.assertRaises(AqiMethodError):
            calculate_us_epa_overall_aqi((window,), required_pollutants=("pm2_5", "pm10"))
        estimate = calculate_us_epa_overall_aqi((window,), required_pollutants=("pm2_5",))
        self.assertEqual(estimate.index, 100)
        self.assertEqual(estimate.driver_pollutants, ("pm2_5",))

    @staticmethod
    def _aqi_provenance(*, station_id: str = "station-1") -> AqiSourceProvenance:
        return AqiSourceProvenance(
            location_id="saddar",
            source_id="test-source",
            source_product="synthetic-hourly-means",
            semantics="observation",
            station_id=station_id,
        )

    @classmethod
    def _pm25_window(
        cls, concentration: str, *, provenance: AqiSourceProvenance | None = None
    ) -> PollutantWindow:
        return PollutantWindow(
            pollutant="pm2_5",
            concentration=Decimal(concentration),
            unit="ug_m3",
            averaging_period="24h",
            averaging_basis="24h_block_average",
            provenance=provenance,
        )

    def test_daily_langgraph_run_checkpoints_and_reports_without_network(self) -> None:
        settings = ProjectSettings.from_environment(
            {
                "AGENTWEATHER_CONFIG_DIR": str(ROOT / "config"),
                "AGENTWEATHER_DB_PATH": str(self.database_path),
                "BACKFILL_WEATHER_YEARS": "5",
                "AQI_STANDARD": "us_epa_method",
                "AQI_METHOD_VERSION": "us_epa_2026",
                "AGENTWEATHER_LOG_LEVEL": "INFO",
                "AUTOMATIC_DRIFT_RETRAINING_ENABLED": "false",
            }
        )
        result = run_workflow(
            self.registry,
            settings,
            run_type="daily",
            origin_utc=datetime(2026, 12, 10, tzinfo=UTC),
        )
        self.assertEqual(result["agent_status"]["supervisor"], "routed_training")
        self.assertEqual(result["agent_status"]["report"], "partial")
        self.assertEqual(len(list_events(self.database_path, event_type="workflow")), 1)
        self.assertEqual(len(list_events(self.database_path, event_type="report")), 1)

    def test_forecast_ledger_writes_one_target_per_metric_and_location(self) -> None:
        from agentweather.pipeline.forecasting import OUTPUTS, run_forecast_agent

        origin = datetime(2026, 12, 10, tzinfo=UTC)
        target = origin + timedelta(hours=24)
        values = []
        for location in self.registry.locations:
            for metric, unit in OUTPUTS.items():
                if metric == "aqi":
                    continue
                value = 300 if metric == "wind_direction_deg" else 1
                values.append(
                    SourceValue(
                        location_id=location.location_id,
                        source_id="open_meteo",
                        source_product="open_meteo_forecast_best_match",
                        event_time_utc=target,
                        fetched_at_utc=origin,
                        variable=metric,
                        value=Decimal(str(value)),
                        unit=unit,
                        semantics="forecast",
                    )
                )
        persist_source_values(self.database_path, values)
        result = run_forecast_agent(
            self.registry,
            self.database_path,
            origin_utc=origin,
            run_id="forecast-test",
            fetch_live=False,
        )
        self.assertEqual(result["forecast_count"], 40)
        self.assertEqual(result["available_count"], 35)
        self.assertEqual(result["target_time_utc"], target.isoformat())
        clifton_records = latest_forecasts(self.database_path, location_id="clifton_beach")
        self.assertEqual(len(clifton_records), len(OUTPUTS))
        self.assertTrue(all(row["location_id"] == "clifton_beach" for row in clifton_records))
        forecasts = list_events(self.database_path, event_type="forecast")
        self.assertEqual(forecasts[0]["status"], "partial")

    def test_training_compares_models_and_registers_provenance(self) -> None:
        from agentweather.storage.sqlite import list_models

        start = datetime(2025, 12, 1, tzinfo=UTC)
        rows = []
        for location_index, location in enumerate(self.registry.locations):
            for hour in range(600):
                event_time = start + timedelta(hours=hour)
                daily_cycle = 2 * math.sin(2 * math.pi * hour / 24)
                temperature = 18 + location_index + 0.03 * hour + daily_cycle
                rows.append(
                    SourceValue(
                        location_id=location.location_id,
                        source_id="open_meteo",
                        source_product="open_meteo_era5",
                        event_time_utc=event_time,
                        fetched_at_utc=event_time,
                        variable="temperature_c",
                        value=Decimal(str(temperature)),
                        unit="°C",
                        semantics="reanalysis",
                    )
                )
        persist_source_values(self.database_path, rows)
        result = train_target(self.registry, self.database_path, "temperature_c")
        self.assertIn(result["status"], {"active", "rejected"})
        self.assertIn("validation_naive_baseline", result)
        self.assertIn("protected_test", result)
        models = list_models(self.database_path, target="temperature_c")
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["evaluation"]["row_counts"]["test"] > 0, True)
        self.assertEqual(models[0]["evaluation"]["training_label_semantics"], "reanalysis")
        self.assertIn(
            "independent station-observation",
            models[0]["evaluation"]["validation_interpretation"],
        )
        self.assertEqual(
            models[0]["evaluation"]["promotion_gate"]["deployment_status"],
            "experimental local candidate; external validation is required",
        )
        if result["status"] == "active":
            from agentweather.models.prediction import predict_active_models

            predictions = predict_active_models(
                self.registry,
                self.database_path,
                start + timedelta(hours=599),
            )
            self.assertEqual(predictions["temperature_c"]["status"], "available")
            self.assertEqual(
                len(predictions["temperature_c"]["predictions"]),
                len(self.registry.locations),
            )


if __name__ == "__main__":
    unittest.main()
