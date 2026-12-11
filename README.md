# AgentWeather

AgentWeather is a local-first, provenance-aware 24-hour weather forecasting system for five Karachi areas. It includes weather ingestion, time-safe feature generation, model comparison, a forecast ledger, a deterministic LangGraph workflow, drift safeguards, and a read-only Streamlit dashboard.

The system is complete as a local development build. It does not claim verified AQI forecasts, live model performance, or production deployment. See [Project Progress](docs/project_management/PROJECT_PROGRESS.md) for the exact external gates.

## Project scope

- One forecast point exactly 24 hours after its origin for Clifton Beach, Saddar, North Nazimabad, Malir/Jinnah Airport, and Kemari/Port.
- Eight outputs: AQI, temperature, precipitation amount, rain probability, humidity, UV Index, wind speed, and wind direction.
- A five-year weather backfill using ERA5 for consistent hourly temperature, humidity, precipitation, and wind. Historical forecast records separately supply UV and precipitation probability where available.
- One model set per output across all locations, chronological train/validation/protected-test partitions, a 24-hour persistence baseline, guarded promotion, and validation permutation importance.
- Four deterministic LangGraph agents: Forecast, Alert, Weather Report, and Drift, coordinated by a supervisor.
- A public-safe, read-only local dashboard with explicit freshness, provenance, partial/unavailable states, and empty states.

## Development setup

Requirements: Python 3.11 and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync --locked --group dev
uv run agentweather config-check
```

The project reads `.env` from the repository root and gives process environment values precedence. `.env` is ignored by Git. The example file includes a local database path and keeps automatic drift retraining disabled.

## Local data workflow

The free Open-Meteo API is limited to non-commercial use and requires attribution. The commands that ingest or forecast data require an explicit flag so the operator first verifies that the intended use complies with the current [terms](https://open-meteo.com/en/terms). The source returns grid-cell model data, not measurements at each named neighborhood.

Run the five-year backfill after verifying the source terms:

```powershell
uv run agentweather weather-backfill --years 5 --confirm-open-meteo-noncommercial-use
```

Run one hourly forecast/agent cycle after verifying the source terms:

```powershell
uv run agentweather workflow --run-type hourly --confirm-open-meteo-noncommercial-use
```

Train all available targets, or select one target:

```powershell
uv run agentweather train
uv run agentweather train --target temperature_c
```

The training command reports insufficient data rather than inventing records. AQI training remains blocked until complete, licensed pollutant observations and an approved station-to-area map are available. UV and rain-probability model training also remains blocked until suitable independent observations and a validated rain-event threshold are available. Other eligible weather models use ERA5 reanalysis labels, so even a locally promoted model is experimental and its score is not an independent station-observation accuracy estimate.

Run the daily training/report path or inspect drift and local state:

```powershell
uv run agentweather workflow --run-type daily
uv run agentweather drift-check
uv run agentweather status
```

Local records are stored in `data/agentweather.sqlite3`; model artifacts are stored alongside the database. SQLite, artifacts, and LangGraph checkpoints are local-development storage only. They are not durable on a GitHub-hosted runner.

To inspect one source response without saving records, use `weather-preview` with timezone-aware UTC bounds no more than 48 hours apart:

```powershell
uv run agentweather weather-preview --kind forecast --location-id saddar --start 2026-12-10T00:00:00Z --end 2026-12-11T00:00:00Z
```

The preview reports record counts, missingness, and returned grid coordinates. It does not print measurement values or persist data.

## AQI source discovery

OpenAQ integration is currently limited to metadata and summary-only history probes. They do not feed AQI labels or model training. A catalog lookup needs `OPENAQ_API_KEY` in the ignored local `.env` file:

```powershell
uv run agentweather aqi-source-probe --radius-m 25000
```

Use candidate IDs from a current owner-reviewed catalog capture with `aqi-sensor-history-probe`. The command emits hourly coverage, missingness, and gap summaries only. Do not treat a nearby catalog result as an approved station assignment. The user-provided probe evidence to date does not establish complete multi-pollutant coverage or source approval.

The AQI calculation module implements the configured U.S. EPA method/version and strict pollutant-window provenance checks. Calculations are available to callers supplying valid records and policy, but production AQI labels and public AQI forecasts remain disabled.

## Dashboard

Start the dashboard from the repository root:

```powershell
uv run streamlit run dashboard/streamlit_app.py
```

It reads SQLite for display. Changing the selected area fetches and saves a new forecast for that area; the refresh button does the same for the current selection. The dashboard presents one 24-hour forecast point and labels provider forecasts separately from trained AgentWeather models. U.S. AQI and UV are fetched from Open-Meteo's CAMS Global air-quality forecast; AQI is a roughly 45 km model-grid estimate, not a station observation. The requested palette is set in `.streamlit/config.toml`: maroon `#790D16`, tan `#E5D3AF`, cream `#F5EFE1`, and blue `#AEC4D4`.

## Verification

```powershell
uv run ruff check src tests dashboard
uv run ruff format --check src tests dashboard
uv run mypy
uv run python -m compileall -q src dashboard tests
uv run python -m unittest discover -s tests -v
```

GitHub Actions runs the same checks on pushes and pull requests. There is no live-provider integration test and no scheduled ingestion job enabled.

## Production gates

- **Station AQI:** no station-to-area mapping or independent observation history is configured. The dashboard's CAMS Global AQI is explicitly an area-model forecast and cannot be treated as a monitor reading.
- **Weather terms:** owner verification that the intended public project and any redistribution fit Open-Meteo's current use terms; attribution must remain visible.
- **Durability:** an approved remote database, feature store, artifact store, and LangGraph checkpointer. Hopsworks credentials in `.env` are configuration only; no Hopsworks connector is enabled.
- **Deployment and automation:** a durable read-only dashboard data path, provider secrets, workflow persistence/recovery, and verified hosting. No production deployment or schedule is claimed.
- **Drift retraining:** independent matured observation labels and calibrated thresholds; it remains disabled by default.

The optional Groq and Hopsworks environment variables are reserved configuration values. The local build does not call those services. Never commit `.env`, API keys, local databases, model artifacts, or raw probe outputs.

## References

- [Presentation guide: HLD, agents, models, and user journey](docs/presentation/AGENTWEATHER_PRESENTATION_GUIDE.md)

- [Approved requirements and technical design](docs/requirements/PRD.md)
- [Approved Low-Level Design](docs/design/LLD.md)
- [Project progress and remaining gates](docs/project_management/PROJECT_PROGRESS.md)
- [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api)
- [Open-Meteo Historical Forecast API](https://open-meteo.com/en/docs/historical-forecast-api)
- [Open-Meteo Air Quality API](https://open-meteo.com/en/docs/air-quality-api)
- [U.S. EPA AQI categories and breakpoints](https://www.epa.gov/outdoor-air-quality-data/airdata-basic-information)
- [U.S. EPA UV Index scale](https://www.epa.gov/sites/default/files/documents/what_is_uvindex.pdf)
- [Open-Meteo terms](https://open-meteo.com/en/terms)
