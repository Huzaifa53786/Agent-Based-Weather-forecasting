# AgentWeather

AgentWeather is a planned forecasting system for six weather and air-quality metrics across five locations in Karachi. It is being built from the approved product and technical specifications. This repository currently contains the project foundation and configuration checks; ingestion, modeling, agents, persistence, and the dashboard are not implemented yet.

## Project scope

- Forecast AQI, temperature, precipitation amount and rain probability, relative humidity, UV Index, wind speed, and wind direction at one target exactly 24 hours after the forecast origin.
- Support Clifton Beach, Saddar, North Nazimabad, Malir/Jinnah Airport, and Kemari/Port. Provider grid or station resolution will be shown honestly.
- Attempt up to five years of hourly weather backfill. AQI and UV history will use only verified coverage.
- Use one model set per output across locations, with a deterministic supervisor coordinating four LangGraph domain agents.
- Use GitHub Actions as the automation baseline and prepare a read-only Streamlit dashboard.

See [`docs/`](docs/) for approved requirements/designs and [project progress](docs/project_management/PROJECT_PROGRESS.md) for implementation status and remaining gates.

## Development setup

Requirements: Python 3.11 and [uv](https://docs.astral.sh/uv/).

```shell
uv sync --group dev
```

To check that the local project configuration is valid:

```shell
uv run agentweather config-check
```

To inspect up to 48 hours of weather coverage for one configured location, use the `weather-preview` command. Supply timezone-aware ISO-8601 bounds (the end is exclusive):

```shell
uv run agentweather weather-preview --kind forecast --location-id saddar --start 2026-12-10T00:00:00+00:00 --end 2026-12-11T00:00:00+00:00
```

The preview prints coverage metadata only; it does not save or archive the returned data. The weather source is still subject to the terms and attribution gate below.

Configuration is read from environment variables and `config/locations.toml`. Copy `.env.example` to `.env` only when you need local secrets, then run commands with `uv run --env-file .env ...`. Never commit `.env` or place credentials in source files, logs, or issue reports.

## Quality checks

The initial GitHub Actions workflow checks formatting, lint, typing, Python syntax, and the approved local configuration. Feature-specific automated tests and dependency/security review will be added with the corresponding implementation work. No production data, model metrics, live API results, or deployment is claimed by this foundation.

## Services and credentials

Weather, air-quality, storage, registry, checkpoint, LLM, and dashboard services remain subject to the verification gates in the design documents. Keep provider tokens in local environment variables or protected repository/deployment secrets; the example environment file contains no credentials.

For local CLI use, copy `.env.example` to `.env` in the repository root and add only credentials for integrations you have configured. The CLI reads `.env` when present; process environment variables take precedence. `.env` is ignored by Git and must not be committed.

The AQI module follows the May 2026 EPA Technical Assistance Document, builds complete pollutant windows, selects daily maxima for supported 1-hour and 8-hour pollutants, applies EPA's SO2 alternate-window rule, calculates sub-indices, and can combine them into an estimate when the caller explicitly supplies a required-pollutant policy. It carries source, product, station or grid, and location provenance through windows and sub-indices; traceable combined estimates require provenance by default. Complete hourly coverage is a conservative project policy because the EPA daily AQI guidance does not specify a general minimum for incomplete hourly windows. Karachi source licensing, station mapping, and pollutant coverage remain open, so the project does not generate production AQI labels or forecasts.

## License and attribution

The Open-Meteo weather adapter is a candidate integration. Its free API is limited to non-commercial use and requires attribution under its stated terms; confirm that the intended deployment fits those terms before enabling scheduled ingestion or public data redistribution. See the [Open-Meteo terms](https://open-meteo.com/en/terms) and [pricing](https://open-meteo.com/en/pricing).

OpenAQ is a candidate pollutant source. It requires an API key and source-level license and attribution review before observations can be retained or redistributed. WAQI data is not used for the archive/public-dashboard path because its current API terms prohibit cached or archived redistribution. The license for this repository has not yet been selected.
