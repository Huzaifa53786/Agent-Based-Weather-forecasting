# Low-Level Design

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | LLD-001 |
| Version | 2.4 |
| Status | Approved design; implementation realization recorded |
| Date | 2026-12-11 |
| Prepared by | AgentWeather Engineering Team |

## Table of Contents

1. Purpose and Scope
2. Repository and Module Structure
3. Domain Types and Interfaces
4. Configuration and Location Registry
5. Source Adapters and Ingestion
6. Validation, Normalization, and Imputation
7. Feature Engineering and Target Generation
8. AQI Calculation
9. Training, Evaluation, and Promotion
10. Inference and Forecast Ledger
11. Explainability
12. Alert Rules
13. LangGraph State, Nodes, Edges, and Checkpointing
14. LLM Contracts and Fallbacks
15. Drift Detection and Retraining
16. Dashboard Read API
17. Error Handling, Logging, and Security
18. Testing Procedure
19. Execution Pseudocode
20. Open Parameters and Implementation Gates
21. Traceability and Acceptance
22. References
23. Revision History

## 1. Purpose and Scope

This Low-Level Design translates approved PRD-001, TRD-001, HLD-001, BSC-001, and UXB-001 into module responsibilities, types, function contracts, algorithms, graph transitions, failure behavior, and validation procedures.

Approved scope is one city and five Karachi locations, one model set per eligible output across locations, five-year weather backfill, an exact 24-hour point horizon, four domain agents, deterministic supervisor, GitHub Actions, and a read-only Streamlit dashboard. AQI, UV training, remote storage, and deployment remain gated by source evidence and external approvals; implementation does not imply these gates have passed.

Hopsworks, the AQI observation source, UV history source, dashboard read path, and durable LangGraph checkpointer remain subject to the probes and approvals listed in the HLD. This design does not treat unresolved capabilities as implemented.

## 2. Repository and Module Structure

~~~text
AgentWeather/
├── .env.example
├── .streamlit/config.toml
├── config/
│   ├── alert_rules.toml
│   └── locations.toml
├── dashboard/
│   ├── app_pages/                 # eight read-only pages
│   ├── components.py
│   ├── data.py                    # cached SQLite read-only queries
│   └── streamlit_app.py
├── src/agentweather/
│   ├── aqi.py                     # EPA calculation; source approval is separate
│   ├── agents/                    # deterministic LangGraph agents and workflow
│   ├── cli.py
│   ├── config.py
│   ├── drift/monitor.py
│   ├── models/                    # training and trusted local inference
│   ├── pipeline/                  # ingestion, exact-horizon features, ledger
│   ├── sources/                   # Open-Meteo weather and OpenAQ probes
│   └── storage/sqlite.py          # local database, registry, and checkpoint store
├── tests/test_implementation.py   # synthetic/local regression coverage
└── .github/workflows/ci.yml       # checks only; no scheduled ingestion
~~~

CPython 3.11 and uv define the development environment. SQLite and model artifacts are local-development persistence; no Hopsworks connector, remote database, deployment API, or scheduled data job is present. The implementation uses the current feature schema `weather-lags-v2-circular-wind`. The approved design remains the target architecture; this tree records only the modules implemented in this local build.

## 3. Domain Types and Interfaces

Use typed, immutable domain records at package boundaries. Parse external provider dictionaries into these records before entering the pipeline.

~~~python
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Mapping, Protocol, Sequence

DataSemantics = Literal[
    "observation", "reanalysis", "historical_forecast",
    "forecast", "model_estimate"
]

@dataclass(frozen=True)
class Location:
    location_id: str
    name: str
    latitude: float
    longitude: float
    timezone: str

@dataclass(frozen=True)
class SourceQuery:
    location: Location
    start_utc: datetime
    end_utc: datetime
    variables: tuple[str, ...]

@dataclass(frozen=True)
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

class RecordStore(Protocol):
    def write_raw(self, records: Sequence[SourceValue], execution_id: str) -> int: ...
    def write_features(self, rows: Sequence["FeatureRow"], execution_id: str) -> int: ...
    def write_targets(self, rows: Sequence["TargetRow"], execution_id: str) -> int: ...
    def latest_features(self, location_ids: Sequence[str]) -> Sequence["FeatureRow"]: ...
~~~

All timestamps are timezone-aware UTC values. Use Decimal or a documented floating-point policy for source values; model matrices may use float64 after validation.

## 4. Configuration and Location Registry

Configuration is loaded once per command from process environment variables, an optional root `.env` file, and versioned non-secret project configuration. Process environment values override `.env`. `ProjectSettings.from_environment` reads optional provider credentials into fields excluded from repr output; credentials are not required by the initial configuration check. `load_location_registry` validates the city time zone, five unique location IDs, and coordinate ranges from `config/locations.toml`. Secrets are separate. Configuration parsing fails closed on invalid required values or types.

| location_id | Display name | Latitude | Longitude | Time zone |
|---|---|---:|---:|---|
| clifton_beach | Clifton Beach | 24.79 | 67.03 | Asia/Karachi |
| saddar | Saddar | 24.86 | 67.03 | Asia/Karachi |
| north_nazimabad | North Nazimabad | 24.94 | 67.05 | Asia/Karachi |
| malir_airport | Malir / Jinnah Airport | 24.90 | 67.16 | Asia/Karachi |
| kemari | Kemari / Port | 24.86 | 66.98 | Asia/Karachi |

These coordinates are from the owner-approved location list and require returned grid/station validation.

| Key | Type | Required | Purpose |
|---|---|---:|---|
| WEATHER_PROVIDER | string | Yes | Selected weather adapter |
| AQI_PROVIDER | string | Yes | Selected station/model adapter |
| AQI_STANDARD | string | Yes | Fixed value us_epa_method |
| AQI_METHOD_VERSION | string | Yes | Fixed implementation baseline us_epa_2026; update only with versioned breakpoint/calculation review |
| FEATURE_STORE_PROJECT | string | Hosted run | Hopsworks project ID |
| WEATHER_API_TOKEN | secret string | Provider-dependent | Never log or commit |
| OPENAQ_API_KEY | secret string | If OpenAQ probe is enabled | Never log or commit |
| LLM_PROVIDER | string | No | Optional wording provider |
| LLM_API_KEY | secret string | If LLM enabled | Never log or commit |
| MAX_RETRIES | integer | Yes | Bounded API retry count |
| RETRAIN_MAX_DAILY | integer | Yes | Maximum one drift-triggered run per UTC day |
| DRIFT_COOLDOWN_HOURS | integer | Yes | Initial proposal: 24 hours |

Configuration and coordinates are versioned; runtime code shall not mutate them without a reviewed change.

## 5. Source Adapters and Ingestion

### 5.1 Adapter signatures

~~~python
class OpenMeteoWeatherAdapter:
    def fetch(self, query: SourceQuery) -> Sequence[SourceValue]: ...

class OpenAQAdapter:
    def fetch(self, query: SourceQuery) -> Sequence[SourceValue]: ...

class PakistanEpaReportAdapter:
    def fetch_report(self, report_ref: str) -> Sequence[SourceValue]: ...

def ingest_window(
    adapters: Sequence[SourceAdapter],
    locations: Sequence[Location],
    start_utc: datetime,
    end_utc: datetime,
    execution_id: str,
) -> "IngestionResult": ...
~~~

Each adapter owns URL construction, authentication, response parsing, source-specific units, error translation, and rate-limit handling. The orchestration layer does not build provider-specific payloads.

The local Open-Meteo implementation uses the forecast API for live forecast inputs, ERA5 for reanalysis weather history, and the historical forecast API for archived UV and rain-probability forecast products. Reanalysis and historical forecast products retain distinct semantics. The free API is restricted to non-commercial use and requires attribution; verify the project's intended use and current provider terms before enabling public ingestion. The adapter does not treat CAMS air-quality model estimates as station observations or as a long historical AQI archive.

OpenAQ is the first candidate for pollutant observations because its API requires a key and its catalog exposes source-level license information. The API does not itself provide the selected U.S. EPA-method AQI. Before any station data enter training or a public dashboard, verify source license/redistribution permission, attribution, station-to-area mapping, pollutant coverage, units, averaging periods, and history. The WAQI adapter is not part of the implementation path because its current API terms prohibit redistribution of cached or archived data, which conflicts with the approved history/public-dashboard scope.

The implemented `OpenAQCatalogAdapter` is a metadata-only discovery client. `agentweather aqi-source-probe --radius-m N` queries `/v3/locations` for each configured area in Pakistan, follows result pages, and looks up each unique `/v3/licenses/{id}` record. It reports candidate coordinates and provider/owner, distance, sensor parameter names/units, first/last catalog timestamps, license permissions, and attribution. It requires `OPENAQ_API_KEY`, never requests measurement endpoints, and does not persist results. `N` is an explicit search radius (1–25,000 m); it is not a station assignment threshold. Results remain candidates until the owner approves a versioned area-mapping and coverage policy and sensor-level history/missingness are checked.

`OpenAQSensorHistoryProbe` supports that next check. `agentweather aqi-sensor-history-probe` accepts repeated `--candidate AREA_ID=LOCATION_ID` arguments and a UTC hour-aligned half-open time range. For each location, it queries `/v3/locations/{id}/sensors`, selects PM2.5 sensors, and pages `/v3/sensors/{sensor_id}/hours` at up to 1,000 rows per page. It reads the hourly bucket start from `period.datetimeFrom.utc`, with a top-level `datetimeFrom.utc` fallback for response variants. It splits requests by calendar year and waits at least 1.05 seconds between request starts to stay within OpenAQ's general free-key rate limit. Transient HTTP 429 and 5xx responses are retried up to two times, honoring a numeric `Retry-After` value up to 10 seconds. Remaining per-location or per-sensor failures are recorded in the JSON `errors` array while other candidates continue; HTTP 401/403 stops further requests. The probe aggregates observed/missing hourly buckets, null-value and duplicate rows, flagged hours, longest gaps, monthly coverage, and sub-hour sample completeness. Hourly values are processed in memory only; output contains summary metrics, not values, and is not persisted by the CLI. This is an exploratory coverage report, not source approval or EPA completeness validation.

Transport errors report the endpoint path and a safe category (timeout, DNS, TLS, reset/refused, or general connection failure). They do not include request headers, credentials, or raw provider error bodies.

### 5.2 Ingestion procedure

1. Create an execution ID and expected UTC interval.
2. Request configured location/source combinations with bounded concurrency.
3. Retry transient network, 429, and 5xx errors up to MAX_RETRIES with exponential backoff and Retry-After when supplied.
4. Do not retry permanent 4xx schema/authentication errors except explicitly recoverable codes.
5. Parse responses into SourceValue records and validate timestamp order, variables, units, coordinates, and source semantics.
6. Deduplicate by source, product, location/station, variable, event time, and record kind; retain provider revision metadata.
7. Persist source records idempotently.
8. Emit source status and missing-interval records; fail if critical weather input or durable writes fail.
9. Continue independent providers when safe; mark downstream results partial if optional AQI/UV input is missing.

Live ingestion and bounded backfill call the same adapter and normalization functions. Backfill is chunked by UTC window, restartable, and reconciled against expected intervals.

The `weather-preview` CLI command is a local source-inspection path, capped at 48 hours. It reports requested and returned grid coordinates, time bounds, record counts, and missing-value counts without persisting data. It is not the backfill runner or a production ingestion schedule.

The `aqi-source-probe` CLI command is a metadata-only directory search for nearby OpenAQ locations and catalog license terms. It is not an observation fetch, source approval, or station assignment workflow.

## 6. Validation, Normalization, and Imputation

### 6.1 Validation

- Temperature must be finite and within broad configured sanity bounds. Values outside -10 to 55 C for Karachi are flagged for source review.
- Relative humidity must be 0–100%.
- Precipitation and wind speed must be non-negative.
- Wind direction must be finite and normalized to [0, 360); calm or missing direction is undefined.
- UV Index and pollutant concentrations must be finite and non-negative.
- Pollutant concentration requires a known unit. Provider AQI retains its own scale and averaging metadata.
- Parse errors, missing values, NaN, and infinity are never coerced to zero.

Invalid rows receive rejected status and a safe reason code; they remain in quality counts but do not enter training.

### 6.2 Normalization

- Convert timestamps to UTC; retain original timestamp and offset.
- Normalize temperature to C, wind speed to m/s, precipitation to mm, and pollutant values to documented canonical units.
- Confirm provider precipitation interval semantics; target amount is the hour ending at target time.
- Align sources by exact hourly event time; never join to the nearest hour silently.
- Keep source fields separate when definitions or averaging periods differ.
- For station data, use a versioned station/location map and retain station coordinates and distance.
- For gridded data, retain requested and returned cell coordinates; multiple requested areas may resolve to one cell.

### 6.3 Imputation

Raw records are never overwritten. Imputation occurs only in model input transformation and always adds a missingness flag.

| Field family | Predictor policy | Target policy |
|---|---|---|
| Temperature, humidity, pressure, wind speed | Forward-fill at most one consecutive hourly gap using past data only; then train-fitted location/season median with missing flag | Never impute |
| Precipitation/rain | Preserve confirmed zero; missing stays missing; remaining feature imputation uses train-fitted seasonal median with flag | Never impute; zero only if source confirms no precipitation |
| AQI/pollutants | Preserve source-specific fields; train-fitted location/season median may be used for predictors with a missing flag | Never impute labels or pollutants |
| Wind direction | Convert to sine/cosine; undefined/calm values remain missing; fit component imputation on training only | Direction target unavailable when undefined |
| UV Index | No proxy or silent substitution; model feature may be omitted with explicit flag when source unavailable | Never impute |

Imputer parameters are serialized with the model and reused at inference. Future values are never used to fill past features.

## 7. Feature Engineering and Target Generation

### 7.1 Feature builder

~~~python
def build_feature_row(
    location_id: str,
    origin_time_utc: datetime,
    normalized_history: Sequence[SourceValue],
    schema_id: str,
) -> "FeatureRow": ...
~~~

The versioned FeatureManifest records feature name, source fields, unit, transform, lookback, and null policy. Initial candidates:

- Cyclical hour, weekday, and day-of-year encodings.
- Lags at 1, 2, 3, 6, 12, 24, 48, 72, and 168 hours for supported fields.
- Rolling mean and standard deviation over 3, 6, 12, 24, 72, and 168 hours.
- Precipitation sums over 6/24 hours, pressure change over 24 hours, temperature rate of change, wind u/v components, location ID and coordinates.

Rolling windows are right-closed at origin t and never read t+1. Require at least 80% of expected timestamps in a rolling window; otherwise emit null plus a missingness flag. This is a proposed default to review during EDA.

The planning target of roughly 90 engineered columns per location-time row is an estimate, not a frozen schema. The feature inventory in the supplied reference chat does not arithmetically support that count: the listed raw fields total about 23, eight drivers across nine lag windows produce 72 lag columns, and six variables across six windows with mean and standard deviation produce at least 72 rolling columns before any extrema. EDA must select and prune candidates, then publish the exact versioned manifest and count before training.

### 7.2 Target builder

~~~python
def build_targets(
    normalized_history: Sequence[SourceValue],
    horizon_hours: int = 24,
    rules: "TargetRules | None" = None,
) -> Sequence["TargetRow"]: ...
~~~

1. Sort each location/source series by event_time_utc.
2. Require a complete hourly sequence from origin t through target T=t+24h and any metric-specific averaging interval.
3. Match target values by timestamp. Do not use row offsets without continuity validation.
4. Exclude unavailable labels with a quality reason.
5. Label precipitation amount as the accumulation over the hour ending at T.
6. Label rain occurrence separately using a measurable-rain threshold; initial proposal is 0.1 mm/hour, pending source-resolution validation.
7. For wind direction, label only valid non-calm directions and score circularly.
8. Derive AQI labels only from pollutant data and valid EPA averaging periods; persist method version, period, driver pollutant, and provenance.
9. The latest 24-hour tail is feature-only until labels mature.

### 7.3 Wind direction

Convert degrees theta to radians; encode sine and cosine components. Reconstruct with atan2, convert to degrees, normalize to [0,360), and score angular error as min(abs(a-b), 360-abs(a-b)). Use wind speed to identify calm conditions where direction is not meaningful.

## 8. AQI Calculation

Use one project index: the U.S. EPA AQI method applied to Karachi pollutant data, labeled as a U.S. EPA-method estimate for Karachi.

Each hourly concentration may carry an `AqiSourceProvenance` with a project location ID, source and product IDs, data semantics, and station ID and/or source coordinates. A pollutant averaging window rejects mixed provenance and carries that identity through its sub-index. The SO2 1-hour and 24-hour alternatives must come from the same provenance. Overall estimates require provenance by default and reject windows with different location IDs; separate pollutant stations may contribute within the same location ID, with each sub-index retaining its own source identity. Provenance is traceability metadata, not evidence that the source license, station-to-area mapping, or historical coverage has been approved.

~~~python
def calculate_us_epa_subindex(
    window: "PollutantWindow",
    *,
    allow_ozone_1h: bool = False,
) -> "AqiSubIndex": ...

def build_daily_maximum_window(
    pollutant: "Pollutant",
    averaging_period: "AveragingPeriod",
    hourly_values: Sequence["HourlyConcentration"],
    *,
    reporting_date: date,
    timezone_name: str,
) -> "PollutantWindow": ...

def calculate_us_epa_so2_daily_subindex(
    daily_max_1h: "PollutantWindow | None",
    daily_average_24h: "PollutantWindow | None",
) -> "AqiSubIndex": ...

def calculate_us_epa_overall_aqi(
    windows: Sequence["PollutantWindow"],
    *,
    required_pollutants: Sequence["Pollutant"],
    require_source_provenance: bool = True,
) -> "AqiEstimate": ...
~~~

| Pollutant | Period | Required basis | Canonical unit |
|---|---|---|---|
| PM2.5, PM10 | 24h | `24h_block_average` | `ug_m3` |
| O3 | 8h | `daily_max_8h_running_average` | `ppm` |
| O3 | 1h | `daily_max_1h`; opt-in only | `ppm` |
| CO | 8h | `daily_max_8h_running_average` | `ppm` |
| SO2 | 1h | `daily_max_1h`, below 305 ppb | `ppb` |
| SO2 | 24h | `24h_block_average`, at or above 305 ppb | `ppb` |
| NO2 | 1h | `daily_max_1h` | `ppb` |

1. Accept only a previously validated pollutant window in the method's canonical unit, EPA averaging period, and required basis.
2. Truncate concentration to the pollutant-specific precision in the May 2026 EPA Technical Assistance Document (EPA-403/B-26-003).
3. Apply the versioned `us_epa_2026` pollutant breakpoint table and linear interpolation formula; round the sub-index to the nearest integer.
4. Extend values above AQI 500 with the same slope as the 301–500 hazardous segment.
5. Reject O3 8-hour values above 0.200 ppm and O3 1-hour values unless the explicit method option is enabled. Route SO2 through `calculate_us_epa_so2_daily_subindex`: use the 24-hour average at or above 305 ppb; use the 1-hour maximum below 305 ppb; return AQI 200 when the 1-hour maximum is at or above 305 ppb and the 24-hour average remains below 305 ppb.
6. Return pollutant, averaging period, original and truncated concentration, unit, category, method version, window bounds, and source provenance with each sub-index.
7. Combine supplied sub-indices by taking the highest index and recording the pollutant driver(s). Require an explicit, non-empty `required_pollutants` list and fail if any required pollutant has no valid window. This list is project coverage policy, not an EPA requirement that every area measure every pollutant. Missing inputs are not zero.

AQI averaging windows and the required-pollutant policy must be fixed in configuration before training. EPA daily AQI uses a 24-hour particulate-matter average and the daily maximum 1-hour or 8-hour value for other pollutants. `build_pollutant_window` accepts only complete, contiguous hourly means with end-of-interval timestamps and canonical units. `build_daily_maximum_window` selects the max for the reporting day: 17 ozone 8-hour periods starting from 07:00 through 23:00 local time, 24 CO 8-hour start hours, or 24 1-hour start hours. These builders require full hourly coverage, consistent source provenance, and do not fill gaps. The May 2026 daily AQI Technical Assistance Document specifies the averaging periods but does not set a general minimum number or share of hourly values for incomplete daily windows; requiring complete coverage is therefore a conservative project policy, not an EPA completeness rule. The builders support 24-hour local days, which matches Karachi. The SO2 selector applies EPA's daily 1-hour/24-hour breakpoint rule, including the fixed AQI 200 edge case, and requires both alternative windows to share provenance. EPA reporting uses the highest pollutant index among pollutants measured for an area; pollutant coverage varies by area, and EPA's daily AirData report excludes SO2 because it can be highly localized. The project aggregator follows the maximum-index rule while requiring callers to declare which pollutants must be present for a particular estimate. The method version pins EPA's May 2026 Technical Assistance Document (EPA-403/B-26-003) and current EPA breakpoint basis, including the revised PM2.5 breakpoints. An instant provider field or European AQI is never relabeled as a U.S. EPA target. Daily AQI and the EPA real-time NowCast are distinct products; calculate a NowCast only when its hourly-input completeness and method rules are implemented and disclosed. The Karachi pollutant coverage policy, source licensing, and station mapping remain open, so no production AQI labels or forecasts are claimed.

## 9. Training, Evaluation, and Promotion

### 9.1 Model interfaces

~~~python
class ForecastModel(Protocol):
    def fit(self, x_train: "FeatureMatrix", y_train: "TargetVector") -> None: ...
    def predict(self, x: "FeatureMatrix") -> "PredictionVector": ...
    def explain(self, x: "FeatureMatrix") -> "Explanation | None": ...

def train_candidate(
    target_name: str,
    feature_view: "FeatureView",
    split: "TimeSplit",
    config: "TrainingConfig",
) -> "TrainingResult": ...

def evaluate_candidate(
    candidate: ForecastModel,
    naive_baseline: ForecastModel,
    active_model: ForecastModel | None,
    validation: "Dataset",
    target_name: str,
) -> "EvaluationReport": ...

def evaluate_frozen_model_on_test(
    frozen_model: ForecastModel,
    protected_test: "Dataset",
    target_name: str,
) -> "EvaluationReport": ...

def decide_promotion(
    candidate: "EvaluationReport",
    active: "EvaluationReport | None",
    policy: "PromotionPolicy",
) -> "PromotionDecision": ...
~~~

### 9.2 Training procedure

1. Load versioned features and targets; verify quality, source semantics, and target availability.
2. Split chronologically: initial proposal 70% train, next 15% validation, final 15% protected test. Record exact timestamps; tune only on train/validation.
3. Fit imputers, scalers, encoders, and selection using train rows only.
4. Fit a 24-hour-naive baseline, a statistical model such as SARIMAX, a classical model such as Ridge or HistGradientBoosting, and a small CPU-capable LSTM where appropriate.
5. Use one model set per output across locations. Keep target-specific preprocessing.
6. Evaluate regression, probability, category, and circular outputs on validation data with their appropriate metrics; use these results for candidate selection and promotion only.
7. Record sample counts, missingness, dates, source semantics, split boundaries, code and feature versions, parameters, runtime, metrics, and artifact checksum.
8. Apply predeclared promotion criteria on validation data. Candidate must improve on the active model and naive baseline by the configured minimum improvement and pass secondary metric non-regression limits.
9. Freeze the chosen model, preprocessing, and promotion policy before a single final evaluation on the protected test partition. Test metrics are reported for final generalization assessment and never influence candidate selection, hyperparameter tuning, or promotion.
10. Register eligible candidates and update the active pointer atomically. Preserve the prior artifact and pointer for rollback.

The 70/15/15 split and metric thresholds are proposed defaults. Confirm sample counts and criteria before first training. Compute final test metrics only after model and policy freeze.

The local implementation freezes available columns from training rows, compares Ridge, HistGradientBoosting, and MLP candidates with a persistence baseline, and reports the protected test only after validation selection. It permits local candidate promotion only when validation MAE beats the baseline and readable incumbent. Eligible labels currently come from Open-Meteo ERA5 reanalysis; therefore an internally active artifact is still an experimental local forecast, not an independently validated neighborhood forecast. AQI, UV, and rain-probability target training is blocked. The latter two are available from archived forecast products, which cannot serve as independent observed labels.

## 10. Inference and Forecast Ledger

~~~python
def generate_forecasts(
    origin_time_utc: datetime,
    feature_rows: Sequence["FeatureRow"],
    registry: "ModelRegistry",
    ledger: "ForecastLedger",
) -> Sequence["ForecastRecord"]: ...
~~~

1. Require a fresh, complete feature row for each location.
2. Load active model and verify checksum and feature-schema compatibility.
3. Require finite, unit-compatible outputs within target constraints.
4. Bound rain probability to [0,1], precipitation and wind speed to non-negative, humidity to [0,100], UV to non-negative, and direction to [0,360). AQI requires standard and averaging metadata.
5. Write idempotently using location, target name, target time, model version, and origin.
6. Write ledger before downstream agents. Mark partial outputs explicitly; never fabricate a value.
7. Expire display validity at target time. The next hourly run produces a new origin/target record.

## 11. Explainability

- Use SHAP for compatible tree/linear candidates where practical.
- Use permutation importance on validation data as a model-agnostic fallback.
- For deep sequence models, use a validated compatible explanation method; otherwise return explanation unavailable with a reason.
- Do not describe explanations as causal.
- Store method, model version, feature schema, reference sample, run ID, and time.
- Compute global summaries during daily training; bound per-forecast local explanation work.

## 12. Alert Rules

Rules live in versioned configuration and contain rule ID, target, comparator, threshold, unit, averaging condition, severity, audience, authoritative source, effective time, and test cases. No public-health or weather threshold is invented here; populate and approve values before enabling public alerts.

~~~python
def evaluate_alerts(
    forecast: "ForecastRecord",
    rules: Sequence["AlertRule"],
    evaluated_at_utc: datetime,
) -> Sequence["AlertRecord"]: ...
~~~

The engine ignores expired/invalid forecasts, matches target/unit/period, evaluates deterministic comparisons, writes alert records with threshold citations, deduplicates on location/target/time/rule/audience, and supersedes prior alerts when updated forecasts no longer trigger the rule. The report agent receives structured alerts; an LLM cannot create or remove them.

## 13. LangGraph State, Nodes, Edges, and Checkpointing

### 13.1 Shared state

~~~python
from typing import Literal, TypedDict

class AgentWeatherState(TypedDict):
    state_schema_version: int
    thread_id: str
    execution_id: str
    run_type: Literal["hourly", "daily", "manual_recovery", "drift_training"]
    city_id: str
    run_started_at_utc: str
    location_ids: list[str]
    forecast_origin_utc: str | None
    target_time_utc: str | None
    input_refs: dict[str, str]
    model_versions: dict[str, str]
    output_units: dict[str, str]
    forecast_refs: list[str]
    alert_refs: list[str]
    drift_refs: list[str]
    report_ref: str | None
    agent_status: dict[str, str]
    training_request: dict[str, object] | None
    failure_refs: list[str]
~~~

State stores IDs and bounded metadata, not source histories, API tokens, or model binaries. `input_refs` points to the latest feature/source rows; `forecast_refs` point to Forecast Ledger entries containing values, units, target times, and provenance. `model_versions` and `output_units` summarize the active artifacts and output contract for the run.

### 13.2 Node contracts

~~~python
def forecast_node(state: AgentWeatherState) -> dict[str, object]: ...
def alert_node(state: AgentWeatherState) -> dict[str, object]: ...
def drift_node(state: AgentWeatherState) -> dict[str, object]: ...
def report_node(state: AgentWeatherState) -> dict[str, object]: ...
def supervisor_route(state: AgentWeatherState) -> str: ...
def build_graph(checkpointer: "Checkpointer") -> "CompiledGraph": ...
~~~

Hourly route: Forecast -> Alert -> Drift -> Report only if a new alert exists. Daily route: training result and current forecast status -> Report. Drift route: safeguards -> record a retraining request or suppression decision -> log result. The current graph does not launch training from that request; automatic drift retraining remains disabled until independently matured labels and policy thresholds are approved. Critical failure routes to a final status node; successful unrelated writes remain immutable.

Use a durable LangGraph checkpointer with a stable thread ID per run family/location batch. Persist checkpoint after each completed node. The concrete backend must be selected and verified before implementation; SQLite is local-only.

## 14. LLM Contracts and Fallbacks

System prompt requirements:

~~~text
Write concise public weather wording from supplied validated facts.
Use only supplied facts and source references.
Do not calculate, alter, round, or invent numbers or thresholds.
Do not create or remove alerts.
Do not give diagnosis or individualized medical advice.
If a fact is missing, preserve its unavailable status.
Return only the requested JSON object.
~~~

The design defines an optional LLM contract, but the local implementation does not call an LLM provider. Reports use validated deterministic templates. Do not send tokens or full raw provider payloads if an approved LLM integration is added later.

Expected JSON fields: headline, summary, sections [{title, body, source_refs}], included_forecast_ids, and included_alert_ids. Validate structure, text length, source IDs, and exact numeric consistency against input. Unknown IDs, changed values, unsupported advice, malformed output, timeout, or provider failure invokes fallback.

Fallback templates use verified location, values, alerts, target time, and source/method labels. They omit missing values and set generation mode to deterministic_template.

## 15. Drift Detection and Retraining

### 15.1 Data drift

Compare eligible live features with registered training references. Use PSI with fixed training quantile bins for continuous features and population-frequency distance for categorical features. Record feature, score, threshold, windows, sample count, and missingness.

Initial defaults for owner review:

- Minimum reference sample: 500 values per monitored feature.
- Minimum live sample: 100 values.
- Data-drift flag: PSI >= 0.20 for two consecutive checks on a monitored core feature.
- KS may be recorded as a diagnostic; it does not independently trigger retraining until false-positive behavior is calibrated.

These are engineering heuristics, not health thresholds. Calibrate on historical backtests before enabling automatic drift retraining.

### 15.2 Model drift

Join forecasts to valid labels only after target time and required AQI averaging windows mature. Keep rolling primary error by target and compare with frozen validation performance.

Initial proposal: flag when rolling error exceeds 1.25 times validation error in two consecutive evaluations, with a metric-specific absolute floor when validation error is near zero. Use at least 100 matured examples per target where coverage permits. Keep multiplier, sample minimum, and floors in versioned configuration and calibrate before production.

### 15.3 Retraining safeguards

Request candidate training only if a configured signal is confirmed, minimum samples are met, 24-hour cooldown has elapsed, daily cap of one is available, no run is active, and active model plus validation reference are readable. Log every safeguard outcome, including suppressed requests.

~~~python
def should_retrain(
    drift_events: Sequence["DriftEvent"],
    matured_counts: Mapping[str, int],
    last_triggered_at_utc: datetime | None,
    runs_today: int,
    training_active: bool,
    policy: "RetrainPolicy",
) -> "RetrainDecision": ...
~~~

In the local implementation the drift agent evaluates these safeguards and records the decision; it does not start candidate training. Automatic drift retraining remains off by default. Independent matured labels and calibrated thresholds are required before adding an automated training action.

## 16. Dashboard Read API

~~~python
def get_location_overview(
    location_id: str,
    as_of_utc: datetime | None = None,
) -> "OverviewResponse": ...

def list_alerts(
    location_id: str | None,
    status: str,
    limit: int,
) -> Sequence["AlertResponse"]: ...

def get_system_health(as_of_utc: datetime | None = None) -> "HealthResponse": ...
~~~

Validate IDs, enum filters, and bounded page size. Return stale/unavailable states explicitly. Never return credentials, write controls, or unsanitized raw payloads.

## 17. Error Handling, Logging, and Security

Error classes: SourceTransientError, SourcePermanentError, SchemaValidationError, DataQualityError, PersistenceError, ModelCompatibilityError, ModelEvaluationError, AgentExecutionError, and LLMContractError.

Every event includes UTC time, execution ID, component, status, latency, retry count, source/model/schema IDs, and safe error code. Logs are structured and versioned. Never log tokens, authorization headers, secret environment, or unnecessary raw payloads.

Use deterministic idempotency keys for source rows, features, targets, forecasts, alerts, and drift events. A partial run records completed and failed components without overwriting successful unrelated outputs.

## 18. Testing Procedure

The current local suite uses synthetic records and local temporary SQLite databases. It covers EPA 2026 breakpoint truncation, ozone policy, the SO2 rule, complete hourly windows and provenance, provider unit normalization and optional-UV failure fallback, replay-safe writes, exact timestamp joins, circular wind features, drift safeguards, model training, forecast-ledger writes, and a no-network daily graph run. Ruff, formatting, mypy, Python compilation, configuration validation, and the regression suite form local CI. These checks do not establish live provider availability, independent forecast skill, or hosted behavior.

| Test level | Current evidence | Remaining validation |
|---|---|
| Unit | EPA breakpoints/truncation, ozone policy, SO2 rule, complete windows/provenance, adapter parsing, replay-safe persistence, exact +24h joins, circular wind, drift safeguards, blocked-target gates, and model provenance | Broader EPA boundary-table coverage, source-specific missingness, malformed and retry responses |
| Storage integration | Forecast ledger, model registry/artifact, and local LangGraph checkpoint exercised | Restart/recovery, artifact checksum, failed writes, remote-store semantics |
| Model validation | Chronological split, persistence comparison, protected test, target gates, and artifact inference | Independent observation backtest, calibration, seasonal/site holdout, rollback procedure |
| Graph integration | Daily no-network report path | Provider-backed hourly partial failures, checkpoint recovery, alert-rule coverage |
| LLM | Not enabled in this local build; reports use deterministic templates | Contract tests only if an approved LLM provider is added |
| Dashboard | Pages, empty states, and read-only query path implemented | Browser/accessibility review on populated data and mobile; deployed read path |
| End-to-end | Synthetic forecast-ledger test and daily graph workflow | Owner-approved source run, persistent service, scheduled workflow, recovery, live evidence |

Test fixtures must be synthetic and separate from production data. Screenshots are labeled as local test evidence unless taken from a genuine deployment.

## 19. Execution Pseudocode

### 19.1 Hourly pipeline

~~~text
execution = create_execution(run_type="hourly", expected_interval=utc_hour)
records = ingest_window(adapters, locations, interval, execution.id)
validated = validate_and_normalize(records)
persist_raw(validated)
features = build_latest_features(validated, manifest)
persist_features_idempotently(features)
state = initialize_state(features, execution)
result = graph.invoke(state, durable_checkpointer)
write_final_run_status(execution, result)
~~~

### 19.2 Backfill

~~~text
for location in approved_locations:
    raw = fetch_in_chunks(location, start, end)
    normalized = normalize_and_validate(raw)
    persist_raw(normalized)
    features = build_as_of_features(normalized, manifest)
    targets = create_targets_by_timestamp(normalized, horizon_hours=24)
    exclude_gaps_and_invalid_labels(targets)
    persist_features_and_targets_idempotently(features, targets)
    reconcile_expected_and_written_intervals(location)
~~~

### 19.3 Candidate promotion

~~~text
candidate = train_applicable_families(training_partition)
report = evaluate_candidate(candidate, naive_baseline, active_model, validation, target_name)
if not report.has_minimum_samples:
    reject(candidate, reason="insufficient_data")
elif not promotion_policy.passes(report):
    reject(candidate, reason="promotion_criteria_failed")
else:
    freeze_model_preprocessing_and_promotion_policy(candidate, report)
    final_test_report = evaluate_frozen_model_on_test(candidate, protected_test)
    record_final_test_report_without_changing_promotion_decision(final_test_report)
    register_candidate(candidate, report)
    atomically_promote(candidate)
    preserve_previous_active_for_rollback()
~~~

Supporting Mermaid diagrams:

- [LLD class diagram](../diagrams/lld_class_diagram.mmd)
- [Hourly forecast sequence](../diagrams/lld_forecast_sequence.mmd)
- [Drift retraining workflow](../diagrams/lld_retraining_workflow.mmd)

## 20. Open Parameters and Implementation Gates

| ID | Dependency or parameter | Gate |
|---|---|---|
| LLD-OD-001 | AQI observation labels | EPA 2026 calculator and provenance checks exist; source license, approved station map, complete pollutant windows, and production labels remain open |
| LLD-OD-002 | OpenAQ API key, station mapping, pollutant coverage, source licenses, and archive | Metadata/history probes exist; approve each source and map, and establish usable multi-pollutant coverage before AQI output |
| LLD-OD-003 | UV source and hourly labels | UV model training is blocked because historical forecast archive values are not independent observations |
| LLD-OD-004 | Hopsworks quotas and SDK behavior | No Hopsworks client is implemented; credentials alone do not enable remote storage |
| LLD-OD-005 | Durable graph checkpointer and dashboard read path | Local SQLite checkpoint/read path is implemented; select and test persistent remote services before deployment |
| LLD-OD-006 | Window completeness, imputation, and measurable-rain threshold | Exact hourly join is implemented; rain-probability training stays blocked pending observed labels and a validated event threshold |
| LLD-OD-007 | Drift thresholds, sample minimums, promotion deltas | Safeguarded local checks exist; calibrate with independent chronological backtests before automatic retraining |
| LLD-OD-008 | Alert thresholds and authoritative citations | Rules are configuration-driven; populate and approve before public alerts are activated |
| LLD-OD-009 | Open-Meteo intended use | Confirm current non-commercial terms and attribution for the actual intended project before live ingestion/public distribution |
| LLD-OD-010 | Hosting and schedule | CI checks only; deployment, durable state, secrets, schedule, and recovery remain unconfigured |

The local forecast ledger marks model-derived rows `experimental_model_forecast` and stores the feature schema plus ERA5 training-label provenance. Provider forecast rows remain separate and include source product, grid coordinates, fetch time, and metadata. AQI rows are explicitly unavailable until the source and area-map gates pass. The Streamlit theme uses the requested maroon/tan/cream/blue palette, while the dashboard opens safely on an empty local database.

## 21. Traceability and Acceptance

| PRD/TRD requirements | LLD modules | Validation |
|---|---|---|
| PRD-FR-001 to 008; TRD-004 to 013 | Sources, ingestion, features, targets | Adapter, quality, exact horizon, and leakage checks; AQI source gate remains open |
| PRD-FR-009 to 013; TRD-014 to 026 | Models, evaluation, registry, explanations | Temporal scores, promotion, rollback, explainer checks |
| PRD-FR-014 to 018; TRD-027 to 029 | State, graph, deterministic agents | Local daily path and checkpoint tests; remote recovery and optional LLM remain open |
| PRD-FR-019; TRD-030 to 032 | CLI and GitHub workflow | CLI and CI checks implemented; scheduling, durable idempotency, and recovery remain open |
| PRD-FR-020 to 023; TRD-033 to 039 | Dashboard, local read API, logs, security | Read-only pages and empty states implemented; populated-browser and deployed service checks remain open |

LLD acceptance requires module contracts, algorithms, model policy, alert-rule structure, graph topology, recovery procedures, logging/security behavior, test plan, and explicit implementation gates. Unresolved services remain in the cross-document consistency audit.

## 22. References

All web references accessed 2026-12-11.

1. Approved AgentWeather PRD-001, TRD-001, HLD-001, BSC-001, and UXB-001.
2. Open-Meteo Historical Weather API: https://open-meteo.com/en/docs/historical-weather-api
3. Open-Meteo Historical Forecast API: https://open-meteo.com/en/docs/historical-forecast-api
4. Open-Meteo Air Quality API: https://open-meteo.com/en/docs/air-quality-api
5. Open-Meteo Terms: https://open-meteo.com/en/terms
6. OpenAQ API keys and terms: https://docs.openaq.org/using-the-api/api-key and https://docs.openaq.org/about/terms
7. WAQI API terms: https://aqicn.org/api/
8. U.S. EPA AQI breakpoints: https://aqs.epa.gov/aqsweb/documents/codetables/aqi_breakpoints.html
9. U.S. EPA, Technical Assistance Document for the Reporting of Daily Air Quality, EPA-403/B-26-003 (May 2026): https://document.airnow.gov/technical-assistance-document-for-the-reporting-of-daily-air-quailty.pdf
10. Hopsworks Feature Group guides: https://docs.hopsworks.ai/latest/user_guides/fs/feature_group/
11. LangGraph persistence: https://docs.langchain.com/oss/python/langgraph/persistence
12. GitHub Actions workflow syntax: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax
13. Streamlit Community Cloud: https://docs.streamlit.io/deploy/streamlit-community-cloud
14. scikit-learn model evaluation: https://scikit-learn.org/stable/modules/model_evaluation.html
15. SHAP documentation: https://shap.readthedocs.io/en/latest/
16. U.S. EPA, About AirData Reports: https://www.epa.gov/outdoor-air-quality-data/about-airdata-reports
17. OpenAQ API v3 reference: https://docs.openaq.org/api
18. OpenAQ license resource: https://docs.openaq.org/resources/licenses
19. OpenAQ Explorer, WWF-Pakistan Karachi Office: https://explore.openaq.org/locations/6135302
20. OpenAQ Explorer, Karachi AirNow location: https://explore.openaq.org/locations/8156

## 23. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | AgentWeather Engineering Team | Initial LLD draft following approval of design inputs. |
| 1.0 | 2026-12-10 | AgentWeather Engineering Team | Owner approved the LLD draft to advance to the cross-document consistency audit. |
| 1.1 | 2026-12-10 | AgentWeather Engineering Team | Phase 5 consistency correction to shared state; approved with the consistency audit as the implementation baseline. |
| 1.2 | 2026-12-10 | AgentWeather Engineering Team | Record the repository, interpreter, package manager, configuration, and CI foundation. |
| 1.3 | 2026-12-10 | AgentWeather Engineering Team | Add weather-source implementation details, current provider-use gates, OpenAQ as a pollutant-source candidate, and the EPA 2024 AQI method basis. |
| 1.4 | 2026-12-10 | AgentWeather Engineering Team | Specify the implemented EPA sub-index calculator and preserve gates for full AQI aggregation and alternate O3/SO2 windows. |
| 1.5 | 2026-12-10 | AgentWeather Engineering Team | Add an explicit-policy overall AQI aggregator and document the remaining pollutant-coverage and source-window gates. |
| 1.6 | 2026-12-10 | AgentWeather Engineering Team | Add strict complete-hour window construction; daily maximum selection and EPA missing-data rules remain future work. |
| 1.7 | 2026-12-10 | AgentWeather Engineering Team | Add local reporting-day maximum selection for supported 1-hour and 8-hour pollutant windows. |
| 1.8 | 2026-12-11 | AgentWeather Engineering Team | Implement EPA SO2 1-hour/24-hour selection and the fixed AQI 200 edge case. |
| 1.9 | 2026-12-11 | AgentWeather Engineering Team | Pin the current May 2026 EPA AQI guidance and clarify complete-hour windows as a conservative project policy. |
| 2.0 | 2026-12-11 | AgentWeather Engineering Team | Preserve source/station provenance through pollutant windows and require it for combined AQI estimates by default. |
| 2.1 | 2026-12-11 | AgentWeather Engineering Team | Load ignored local .env values for CLI configuration, with process environment values taking precedence. |
| 2.2 | 2026-12-11 | AgentWeather Engineering Team | Retry transient OpenAQ HTTP failures and preserve partial sensor-history results when candidate endpoints fail. |
| 2.3 | 2026-12-11 | AgentWeather Engineering Team | Record the local implementation modules, verification coverage, ERA5 label semantics, blocked UV/rain-probability/AQI training, experimental forecast status, requested Streamlit palette, and remaining production gates. |
| 2.4 | 2026-12-11 | AgentWeather Engineering Team | Qualify the dashboard’s location-filtered forecast query and preserve core forecast metrics when the provider rejects the optional UV unit. |
