# AgentWeather

AgentWeather is a local-first, provenance-aware 24-hour weather forecasting system for five Karachi areas. It includes weather ingestion, time-safe feature generation, model comparison, a forecast ledger, deterministic LangGraph agents, drift safeguards, and an interactive Streamlit dashboard.

The [public presentation demo](https://agent-based-weather-forecasting-bx8whwzq6lbkmipixp4xrj.streamlit.app/) runs on Streamlit Community Cloud from `main`. It does not claim station-verified AQI, live model performance, or durable production hosting. The dashboard shows modeled CAMS Global AQI estimates and clearly distinguishes them from station readings. See [Project Progress](docs/project_management/PROJECT_PROGRESS.md) for the remaining external gates.

## Project scope

- One forecast point exactly 24 hours after its origin for Clifton Beach, Saddar, North Nazimabad, Malir/Jinnah Airport, and Kemari/Port.
- Eight outputs: AQI, temperature, precipitation amount, rain probability, humidity, UV Index, wind speed, and wind direction.
- A five-year weather backfill using ERA5 for consistent hourly temperature, humidity, precipitation, and wind. Historical forecast records separately supply UV and precipitation probability where available.
- Three candidate model families compared per eligible target across the five locations, with chronological partitions, a 24-hour persistence baseline, guarded promotion, and validation permutation importance. AQI, UV, and rain-probability training remain gated on suitable labels.
- Four deterministic LangGraph agents: Forecast, Alert, Weather Report, and Drift, coordinated by a supervisor.
- A local dashboard with per-area refresh and explicit freshness, provenance, partial/unavailable states, and empty states.

## HLD: system architecture

These diagrams show the current implementation. The detailed [High-Level Design](docs/design/HLD.md), [Low-Level Design](docs/design/LLD.md), and [presentation guide](docs/presentation/AGENTWEATHER_PRESENTATION_GUIDE.md) include responsibilities, interfaces, model gates, and operational limits.

~~~mermaid
flowchart LR
    User[User or operator] --> Dashboard[Streamlit dashboard]
    CLI[AgentWeather CLI] --> Supervisor[LangGraph supervisor]
    Dashboard -->|Area selection or refresh| Forecast[Forecast agent]
    Supervisor -->|Hourly or recovery| Forecast
    Supervisor -->|Daily| Training[Training workflow node]

    Forecast --> WeatherAdapter[Weather adapter]
    Forecast --> AirAdapter[Air-quality adapter]
    WeatherAdapter --> WeatherAPI[Open-Meteo weather API]
    WeatherAPI --> WeatherAdapter
    AirAdapter --> CAMS[CAMS Global via Open-Meteo]
    CAMS --> AirAdapter
    Forecast -->|Source rows and +24-hour forecast| DB[(Local SQLite)]

    Forecast --> Alerts[Alert agent]
    Alerts --> Rules[alert_rules.toml]
    Alerts -->|Checks and notices| DB
    Alerts -->|Batch workflow| Drift[Drift agent]
    Alerts -.->|Dashboard refresh| Report[Weather Report agent]
    Drift --> Report
    Drift -.->|Only when safeguards allow| Training
    Training --> Registry[SQLite model registry]
    Training --> Artifacts[Local Joblib artifacts]
    Report --> DB
    DB -->|Read by dashboard pages| Dashboard

    CLI -.->|Metadata and coverage probes only| OpenAQ[OpenAQ]
~~~

## LLD: forecast refresh sequence

~~~mermaid
sequenceDiagram
    actor User
    participant UI as Streamlit dashboard
    participant F as Forecast agent
    participant W as Open-Meteo weather adapter
    participant AQ as CAMS air-quality adapter
    participant DB as SQLite
    participant A as Alert agent
    participant C as Alert rules
    participant R as Weather Report agent

    User->>UI: Select area or press refresh
    UI->>F: Refresh selected area
    F->>W: Request weather forecast inputs
    W-->>F: Weather values, timestamps, and grid provenance
    F->>AQ: Request U.S. AQI components and UV
    AQ-->>F: CAMS values, timestamps, and grid provenance
    F->>DB: Persist source rows and +24-hour forecast ledger
    UI->>A: Evaluate this area's latest forecast
    A->>DB: Read latest forecast records
    A->>C: Load AQI and UV thresholds
    A->>DB: Write evaluations and triggered notices
    UI->>R: Generate forecast summary
    R->>DB: Read forecasts and active notices
    R->>DB: Save readable report paragraph
    UI->>DB: Read records for dashboard pages
    DB-->>UI: Forecast, source status, alert checks, and report
~~~

Dashboard refreshes run Forecast → Alerts → Report for the selected area. The batch hourly CLI route additionally runs Drift before the report; the daily route runs eligible training and then a report.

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

The AQI calculation module implements the configured U.S. EPA method/version for callers with valid pollutant records and policy. Station-based AQI training remains gated because the project has no approved complete pollutant station map. The dashboard's separate CAMS Global U.S. AQI model forecast is available as an explicitly labeled area estimate, not as a station reading.

## Dashboard

Start the dashboard from the repository root:

```powershell
uv run streamlit run dashboard/streamlit_app.py
```

The dashboard reads SQLite for display. Changing the selected area fetches and saves a new forecast for that area; the refresh button does the same for the current selection. It presents one 24-hour forecast point and labels provider forecasts separately from trained AgentWeather models. U.S. AQI and UV are fetched from Open-Meteo's CAMS Global air-quality forecast; AQI is a roughly 45 km model-grid estimate, not a station observation. The requested palette is set in the Streamlit config: maroon #790D16, tan #E5D3AF, cream #F5EFE1, and blue #AEC4D4.

## Public demo deployment

The dashboard entry point is `dashboard/streamlit_app.py`. The [public demo](https://agent-based-weather-forecasting-bx8whwzq6lbkmipixp4xrj.streamlit.app/) deploys the `main` branch on Streamlit Community Cloud. The repository includes `pyproject.toml` and `uv.lock` for deployment dependencies. The dashboard does not require OpenAQ, Groq, or Hopsworks credentials; it fetches weather forecasts from Open-Meteo when an area is selected or refreshed.

This is a public presentation demo. Streamlit Community Cloud local storage is not durable, so SQLite forecasts and workflow state may be lost when the app is restarted or rebuilt ([storage guidance](https://docs.streamlit.io/develop/concepts/connections/connecting-to-data)). Durable shared storage, scheduled ingestion, and production hosting are not configured. Review Open-Meteo's current terms for the intended use before any commercial deployment.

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
- **Durability and automation:** the public demo host does not provide durable SQLite storage for this project. An external database/checkpointer, durable artifact storage, and scheduled ingestion are not configured.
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
