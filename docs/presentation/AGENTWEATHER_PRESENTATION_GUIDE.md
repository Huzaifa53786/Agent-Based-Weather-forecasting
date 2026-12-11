# AgentWeather Presentation Guide

## Project in one sentence

AgentWeather is a local-first system that fetches weather and modeled air-quality forecasts for five Karachi areas, creates a 24-hour point forecast, evaluates configured notices, and presents the results with source and freshness context.

## High-level design

~~~mermaid
flowchart TB
    User[User or operator]
    Dashboard[Streamlit dashboard]
    CLI[AgentWeather CLI]
    Supervisor[LangGraph supervisor]
    Forecast[Forecast agent]
    Alert[Alert agent]
    Drift[Drift agent]
    Report[Weather Report agent]
    Training[Training workflow node]
    WeatherAdapter[Open-Meteo weather adapter]
    AirAdapter[Open-Meteo air-quality adapter]
    WeatherAPI[Open-Meteo weather API]
    CAMS[CAMS Global via Open-Meteo]
    OpenAQ[OpenAQ catalog and coverage probe]
    Rules[alert_rules.toml]
    DriftCheck[PSI drift check and retraining gate]
    SQLite[(Local SQLite database)]
    Artifacts[Local model artifacts]

    User --> Dashboard
    User --> CLI
    Dashboard -->|Select area or refresh| Forecast
    CLI --> Supervisor
    Supervisor -->|Hourly or recovery| Forecast
    Supervisor -->|Daily training| Training

    Forecast --> WeatherAdapter
    Forecast --> AirAdapter
    WeatherAdapter <--> WeatherAPI
    AirAdapter <--> CAMS
    Forecast -->|Source rows and +24-hour ledger| SQLite
    Forecast --> Alert

    Alert --> Rules
    Alert -->|Threshold evaluations and notices| SQLite
    Alert -->|Batch workflow| Drift
    Alert -->|Dashboard refresh| Report
    Drift --> DriftCheck
    DriftCheck --> SQLite
    Drift -->|Hourly workflow continues| Report
    Drift -.->|Only if safeguards allow| Training
    Training -->|Model records and checkpoints| SQLite
    Training --> Artifacts
    Training -->|Daily path only| Report
    Report -->|Readable area summary| SQLite
    SQLite -->|Read-only page data| Dashboard

    CLI -.->|Metadata and coverage only| OpenAQ
~~~

### Runtime paths

- **Dashboard refresh:** selecting an area or pressing refresh fetches that area's provider data, writes its forecast, evaluates alerts, and generates its report. It does not run the drift check on each page refresh.
- **Hourly CLI workflow:** the supervisor routes through Forecast → Alert → Drift → Report.
- **Daily CLI workflow:** the supervisor routes through model training → report.
- **Drift-training workflow:** the Drift agent checks the safeguards first; candidate training only runs if the configured gate allows it. Automatic drift retraining is disabled by default.

## Components

| Layer | Component | Purpose |
|---|---|---|
| User interface | Streamlit dashboard | Area selection, refresh, forecast cards, alerts, report, EDA, model/drift, activity, and health pages |
| Entry points | Dashboard callbacks and AgentWeather CLI | Run a single-area refresh or a multi-area workflow, training command, and status/diagnostic commands |
| Orchestration | LangGraph supervisor | Routes workflow type and records progress; it is deterministic control flow, not an LLM |
| Forecasting | Forecast pipeline and active-model predictor | Fetches inputs and creates one forecast point at origin +24 hours |
| Weather data | Open-Meteo weather adapter | Gets current forecast inputs and supports historical weather/reanalysis ingestion |
| Air-quality data | Open-Meteo air-quality adapter | Gets CAMS Global U.S. AQI pollutant sub-indices and UV forecast data |
| Alerting | Rule configuration and deterministic evaluator | Checks forecast values against documented thresholds and stores each evaluation |
| Monitoring | PSI drift monitor and retraining gate | Measures input distribution shift and applies safeguards before candidate training |
| Reporting | Deterministic report generator | Produces a natural-language paragraph from persisted forecasts and active notices |
| Persistence | SQLite database and LangGraph SQLite checkpointer | Stores source values, forecast ledger, events, model registry, and workflow checkpoints |
| Model files | Local Joblib artifacts | Stores eligible trained candidates beside the local database |
| Configuration | locations.toml, alert_rules.toml, .env | Defines target areas, rule thresholds, and local runtime settings |

The five configured locations are Clifton Beach, Saddar, North Nazimabad, Malir / Jinnah Airport, and Kemari / Port. Provider grid outputs are area estimates; they should not be described as neighborhood station measurements.

### Technology stack

| Technology | Use |
|---|---|
| Python 3.11+ | Application, provider adapters, forecasting, agents, and CLI |
| Streamlit | Local interactive dashboard |
| LangGraph | Deterministic workflow graph and routing |
| SQLite | Local forecast/source/event/model registry and workflow checkpoint storage |
| pandas and NumPy | Time series data preparation, feature generation, and calculations |
| scikit-learn | Candidate regressors, preprocessing, metrics, and permutation importance |
| Joblib | Local model artifact serialization |
| TOML and environment variables | Area/rule configuration and local settings |

## Agents and the tools they use

These agents are Python functions coordinated by LangGraph. They do not use LLM tool calling in the current implementation.

| Agent or workflow node | What it does | Tools, inputs, and outputs |
|---|---|---|
| **Supervisor** | Routes hourly, daily, recovery, and drift-training runs | LangGraph StateGraph, bounded shared state, SQLite checkpoint saver, structured workflow events |
| **Forecast agent** | Fetches inputs and writes the +24-hour forecast point for each requested area | Open-Meteo weather adapter, CAMS air-quality adapter, active-model predictor, SQLite source-value and forecast-ledger functions |
| **Alert agent** | Evaluates every configured rule against the latest forecast records | config/alert_rules.toml, forecast-ledger reader, threshold comparator, SQLite alert-evaluation and alert events |
| **Drift agent** | Checks data drift and determines whether a candidate retraining run is eligible | PSI drift monitor, reference/live rows, retraining safeguards, training workflow node when permitted |
| **Weather Report agent** | Writes a sentence-style summary and references active notices | Latest forecast ledger, active alert events, deterministic summary template, SQLite report event |
| **Training workflow node** | Trains and compares eligible forecast targets | Feature builder, scikit-learn candidates, time-based validation, persistence baseline, SQLite model registry, local Joblib artifact |

### Data-source distinction

- **Weather:** Open-Meteo forecast and historical weather products.
- **AQI and UV:** Open-Meteo air-quality endpoint using CAMS Global forecasts. AQI is a provider-calculated U.S. AQI model-grid estimate with pollutant sub-indices and driver metadata; it is not a station measurement.
- **OpenAQ:** read-only station catalog and coverage probes used for discovery. The current dashboard forecast pipeline does not use OpenAQ measurements as AQI labels.
- **Groq and Hopsworks:** environment settings are reserved; the current implementation does not call those services.

## Which models are available for training?

For each eligible target, the trainer compares three candidate model families. It selects a candidate using chronological validation data and compares it to a simple persistence baseline.

| Candidate | Family | Implementation |
|---|---|---|
| Ridge Regression | Regularized linear regression | scikit-learn Ridge; median imputation, missing-value indicators, and standard scaling |
| Histogram Gradient Boosting | Tree-based gradient boosting | scikit-learn HistGradientBoostingRegressor; median imputation with missing-value indicators |
| MLP Regressor | Feed-forward neural network | scikit-learn MLPRegressor with hidden layers of 32 and 16 units; median imputation, missing-value indicators, and standard scaling |
| 24-hour persistence | Baseline, not a trained model | Predicts the target using the value at the forecast origin, 24 hours before the target time |

The current design trains a **shared model per target across all five configured locations**, with location identity and weather history as features. Candidate features include lagged values at 1, 3, 6, and 24 hours, rolling summaries over 3, 6, and 24 hours, cyclical time features, and location indicators.

### Training targets and current gates

| Target | Training status in code | Reason or label source |
|---|---|---|
| Air temperature | Eligible when data criteria pass | Open-Meteo ERA5 reanalysis labels |
| Precipitation amount | Eligible when data criteria pass | Open-Meteo ERA5 reanalysis labels |
| Relative humidity | Eligible when data criteria pass | Open-Meteo ERA5 reanalysis labels |
| Wind speed | Eligible when data criteria pass | Open-Meteo ERA5 reanalysis labels |
| Wind direction | Eligible when data criteria pass | Open-Meteo ERA5 reanalysis labels; evaluated with circular angular error |
| Rain probability | Blocked | Historical forecast probabilities are not observed rain-event labels; an approved observation source and event threshold are needed |
| UV Index | Blocked | Historical forecast values are not independent UV observations |
| AQI | Blocked | No approved complete pollutant station source and station-to-area map for supervised labels |

### How training selects a model

1. Build exact origin-to-target pairs at a 24-hour horizon; gaps are not bridged.
2. Require at least 300 valid rows and at least 24 distinct target hours in each time partition.
3. Split by chronological target time into 70% training, 15% validation, and 15% protected test.
4. Compare each candidate's validation MAE with the 24-hour persistence baseline and, when available, the active model.
5. Promote only when validation MAE beats both required comparison points. Otherwise, record the candidate as rejected.
6. Report the protected-test score after selection. The final fit uses training plus validation data.

The trainer records MAE and RMSE, and R² where meaningful. Wind direction uses shortest-angle error because directions wrap around at 360°. Validation MAE is the promotion comparison metric.

Training labels currently come from ERA5 reanalysis. Therefore, a promoted model is experimental and has not thereby been validated against independent station observations. The repository contains the candidate algorithms and training pipeline; this does not mean a model is currently trained or active. Check the runtime model registry with the command uv run agentweather status before presenting an active-model claim.

## Alert rules shown to users

| Metric | Current configured rule | Dashboard meaning |
|---|---|---|
| U.S. AQI | AQI > 100 | Creates an informational air-quality notice for sensitive groups |
| UV Index | UV Index ≥ 6 | Creates an informational high-UV notice |

The Alerts page also displays checked values and the rule outcome when no notice is triggered. These notices are model-based project alerts, not official public warnings or a safety clearance.

## User journey

1. The user opens the dashboard and selects one of the five Karachi areas.
2. The selection change fetches the selected area's weather and air-quality inputs and creates its forecast for 24 hours after the run origin.
3. The app displays available values with target time, source, status, and AQI/UV categories. Missing values remain explicitly unavailable.
4. The Alert agent evaluates configured thresholds. The user can see both the checked metrics and any active notices on the Alerts page.
5. The Weather Report agent produces a readable paragraph describing the forecast and any active notices.
6. The user navigates to Forecasts for source lineage, EDA for historical context, Drift & Models for model/drift state, Agent Activity for run outcomes, or System Health for storage and external gates.
7. An operator can run the hourly CLI workflow to process all configured locations or the daily workflow to attempt eligible model training and generate a report.

## Presentation notes and limits

- Say **“four deterministic domain agents coordinated by a supervisor”**; do not describe the supervisor as a fifth domain agent.
- Say **“three candidate model families are compared for eligible targets”**; do not claim all eight forecast outputs have active trained models.
- Say **“CAMS-grid U.S. AQI forecast estimate”**; do not say “AQI station reading.”
- This build uses local SQLite and local model artifacts. Hopsworks is not the active feature store, and the dashboard is not deployed as a durable public service.
- Open-Meteo attribution and use terms must be followed for the intended project use.

## Useful source files

- Workflow routing: src/agentweather/agents/workflow.py
- Agent behavior: src/agentweather/agents/domain_agents.py
- Training candidates and promotion gate: src/agentweather/models/training.py
- Feature and target construction: src/agentweather/pipeline/features.py
- Forecast generation: src/agentweather/pipeline/forecasting.py
- Alert rules: config/alert_rules.toml
- Area configuration: config/locations.toml
- Dashboard entry point: dashboard/streamlit_app.py
