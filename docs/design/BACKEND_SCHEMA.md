# Backend Schema

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | BSC-001 |
| Version | 1.4 |
| Status | Approved |
| Date | 2026-12-11 |
| Prepared by | AgentWeather Engineering Team |

## Table of Contents

1. Purpose and Scope
2. Schema Conventions
3. Storage Boundaries
4. Raw Weather Records
5. Raw Air-Quality Records
6. Features and Targets
7. Forecast Ledger
8. Alerts, Reports, and Agent Logs
9. Drift Events
10. Model and Evaluation Records
11. Graph State and Checkpoints
12. Dashboard API Contracts
13. Relationships, Retention, and Versioning
14. Validation and Acceptance
15. References
16. Revision History

## 1. Purpose and Scope

This document defines the logical data contracts for source records, features, targets, forecasts, alerts, reports, agent/LLM calls, failures, drift, models, evaluation, and graph state.

Hopsworks Feature Store and Model Registry are the approved technical candidates. Their final storage-specific types and write behavior depend on SDK and plan verification. Relational tables and LangGraph checkpoints are logical contracts; the concrete durable backend remains pending. Local SQLite is for development only.

## 2. Schema Conventions

| Convention | Rule |
|---|---|
| Timestamp | Store as UTC timestamp with timezone semantics; preserve provider’s original timestamp separately |
| Nullability | Null means unavailable or inapplicable; it never means zero |
| Units | Normalize to the unit shown in the field name or unit field; preserve original unit in source records |
| IDs | Stable string IDs for locations, stations, sources, models, and executions |
| Versioning | Every persisted record includes schema version or references a versioned schema |
| Event time | Describes when the source value applies, not when the system fetched it |
| Ingestion time | Describes when AgentWeather received or persisted the value |
| Provenance | Keep source, product, station/grid identity, and upstream record references |
| AQI | Keep raw source AQI separate from the project’s U.S. EPA-method calculated estimate |
| Privacy | No personal data or credentials belong in any schema |

Logical types used below: string, integer, decimal, boolean, UTC timestamp, JSON object, and string array. A field marked optional may be null. Example values are illustrative schema examples, not observed project data.

## 3. Storage Boundaries

| Logical store | Contents | Proposed physical store |
|---|---|---|
| Feature groups | Raw weather, raw pollutant/AQI, engineered features, targets | Hopsworks Feature Store, pending quota and SDK probe |
| Model registry | Model artifacts, target, schema, parameters, metrics, promotion history | Hopsworks Model Registry, pending probe |
| Forecast Ledger and events | Forecasts, alerts, reports, agent calls, failures, drift events | Feature groups or durable relational/event store; final placement pending |
| Graph checkpoint store | Versioned LangGraph state and checkpoint references | Durable LangGraph-compatible checkpointer; provider pending |
| Dashboard read view | Public-safe latest forecasts and operational summaries | Read-only query/view over persisted records; mechanism pending |

The GitHub Actions runner filesystem is temporary. It is not the system of record for data, logs, models, or checkpoints.

## 4. Raw Weather Records

Logical group: raw weather observations or provider-model records. One row represents one location, one source, and one event timestamp. Data shall be labeled according to whether it is a provider forecast, historical forecast, or reanalysis value.

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| schema_version | integer | Yes | Raw weather schema version; example 1 |
| location_id | string | Yes | Approved location key; example north_nazimabad |
| source_id | string | Yes | Provider identifier; example open_meteo |
| source_product | string | Yes | Dataset/API/model name; examples open_meteo_forecast_best_match or open_meteo_era5_land |
| source_record_id | string | No | Provider record identifier where supplied |
| event_time_utc | UTC timestamp | Yes | Time represented by the value; example 2026-12-10T08:00:00Z |
| source_time_text | string | No | Original provider timestamp and offset |
| fetched_at_utc | UTC timestamp | Yes | Retrieval time |
| requested_latitude | decimal | Yes | Configured location latitude |
| requested_longitude | decimal | Yes | Configured location longitude |
| returned_latitude | decimal | No | Actual grid-cell latitude returned by provider |
| returned_longitude | decimal | No | Actual grid-cell longitude returned by provider |
| data_semantics | string | Yes | Enum: observation, reanalysis, historical_forecast, forecast, model_estimate |
| temperature_2m_c | decimal | No | 2 m air temperature in Celsius |
| relative_humidity_2m_pct | decimal | No | Relative humidity in percent, 0–100 |
| precipitation_mm | decimal | No | Precipitation accumulation for the provider-defined interval; non-negative |
| rain_mm | decimal | No | Rain accumulation where separately supplied |
| wind_speed_10m_ms | decimal | No | 10 m wind speed in m/s; non-negative |
| wind_direction_10m_deg | decimal | No | Meteorological from-direction in [0, 360); null for invalid or unavailable values |
| uv_index | decimal | No | UV Index if supplied for this time resolution and source |
| weather_code | integer | No | Provider code retained with provider/product interpretation |
| units_original | JSON object | Yes | Original provider units for returned fields |
| quality_status | string | Yes | Enum: valid, partial, rejected, stale; example valid |
| raw_payload_ref | string | No | Durable location/reference for raw payload if terms permit retention |
| payload_hash | string | No | Hash to support lineage when payload is stored elsewhere |
| execution_id | string | Yes | Ingestion run ID |

## 5. Raw Air-Quality Records

Logical group: source-specific station or model records in long format. One row represents either a pollutant concentration or a provider-reported AQI value. Do not combine both record kinds into one value without the record_kind discriminator.

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| schema_version | integer | Yes | Schema version; example 1 |
| location_id | string | Yes | Approved area associated with the request |
| source_id | string | Yes | Provider identifier; example openaq |
| source_product | string | Yes | API or model product |
| record_kind | string | Yes | Enum: pollutant_concentration, source_aqi |
| station_id | string | No | Provider station ID; required for station measurements |
| station_name | string | No | Provider station label; example Maqsood Memon Clifton |
| station_latitude | decimal | No | Station coordinate if supplied |
| station_longitude | decimal | No | Station coordinate if supplied |
| requested_latitude | decimal | No | Requested location coordinate for gridded/model data |
| requested_longitude | decimal | No | Requested location coordinate for gridded/model data |
| returned_latitude | decimal | No | Returned model grid center if applicable |
| returned_longitude | decimal | No | Returned model grid center if applicable |
| event_time_utc | UTC timestamp | Yes | Time the pollutant/index applies to |
| fetched_at_utc | UTC timestamp | Yes | Retrieval time |
| pollutant_code | string | No | Enum: pm2_5, pm10, o3, no2, so2, co, other; required for pollutant records |
| value | decimal | Yes | Pollutant concentration or provider AQI value according to record_kind |
| unit | string | Yes | Unit for value; e.g. ug_m3 or index |
| averaging_period | string | No | Provider-declared period; preserve exact text/code if available |
| provider_aqi_scale | string | No | Source-declared AQI scale; never inferred silently |
| provider_category | string | No | Provider category label |
| data_semantics | string | Yes | Enum: station_measurement, station_estimate, model_forecast, reanalysis |
| quality_status | string | Yes | Enum: valid, partial, unvalidated, rejected, stale |
| source_metadata | JSON object | No | Safe provider metadata; retain license ID/name, attribution, terms URL, and any source-specific redistribution limits when provided |
| execution_id | string | Yes | Ingestion run ID |

## 6. Features and Targets

### 6.1 Feature rows

Logical group: one wide feature row per location and forecast origin. Feature columns are versioned as a set; the Low-Level Design must publish the complete column manifest before model training.

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| schema_version | integer | Yes | Feature schema version; example 1 |
| feature_schema_id | string | Yes | Immutable feature-set identifier; example weather_features_v1 |
| location_id | string | Yes | Approved location key |
| origin_time_utc | UTC timestamp | Yes | Forecast origin represented by the row |
| feature_generated_at_utc | UTC timestamp | Yes | When transformation completed |
| source_record_refs | JSON object | Yes | Source IDs/event times or durable references for lineage |
| quality_status | string | Yes | Enum: valid, partial, rejected |
| missingness_summary | JSON object | Yes | Per-source/field missingness flags and reasons |
| hour_sin, hour_cos | decimal | Yes | Cyclical hour encodings, bounded [-1, 1] |
| day_of_week_sin, day_of_week_cos | decimal | Yes | Cyclical weekday encodings, bounded [-1, 1] |
| day_of_year_sin, day_of_year_cos | decimal | Yes | Cyclical annual encodings, bounded [-1, 1] |
| location_latitude, location_longitude | decimal | Yes | Configured coordinates; returned grid coordinates are separate lineage |
| lag_feature_* | decimal | No | Versioned lag value with source variable and lag in the name; null if unavailable |
| rolling_feature_* | decimal | No | Versioned rolling statistic and window in the name; window may not cross gaps |
| derived_feature_* | decimal | No | Versioned deterministic feature; unit and formula in the feature manifest |
| feature_code_version | string | Yes | Code revision or transformation release ID |
| execution_id | string | Yes | Feature build run ID |

Feature names shall encode the source variable, transformation, and window where needed, such as temperature_2m_lag_24h_c or wind_direction_sin. No learned imputation parameter may be fit using validation/test or future data.

### 6.2 Target rows

Logical group: long-format labels; one row per location, target name, and target timestamp.

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| schema_version | integer | Yes | Target schema version |
| location_id | string | Yes | Approved location key |
| origin_time_utc | UTC timestamp | Yes | Forecast origin |
| target_time_utc | UTC timestamp | Yes | Exactly 24 hourly intervals after origin |
| target_name | string | Yes | Enum: aqi_us_epa, temperature_c, precipitation_mm, rain_probability, relative_humidity_pct, uv_index, wind_speed_ms, wind_direction_deg |
| target_value | decimal | No | Numeric label; null only when unavailable |
| target_unit | string | Yes | Unit or index label consistent with target_name |
| label_source_id | string | Yes | Source used to create label; derived multi-source AQI labels use label_source_refs for each input |
| label_source_kind | string | Yes | Enum: station_measurement, reanalysis, model_estimate |
| label_source_refs | JSON object | No | For derived AQI labels, per-pollutant source record references; include source/product, station or grid coordinates, event-time bounds, and retained license/attribution metadata references |
| target_period_start_utc | UTC timestamp | No | Start of aggregation window, especially for AQI or precipitation |
| target_period_end_utc | UTC timestamp | No | End of aggregation window |
| aqi_standard | string | No | For AQI only; fixed to us_epa_method for project labels |
| aqi_method_version | string | No | Versioned EPA breakpoint/calculation basis; implementation baseline us_epa_2026 |
| aqi_driver_pollutant | string | No | Pollutant producing the maximum sub-index, if computable |
| label_quality_status | string | Yes | Enum: valid, partial, unavailable, rejected |
| exclusion_reason | string | No | Required when no usable label is created |
| execution_id | string | Yes | Backfill/label run ID |

## 7. Forecast Ledger

One row represents one forecast output for one location, target time, and model version.

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| schema_version | integer | Yes | Ledger schema version |
| forecast_id | string | Yes | Stable unique forecast record ID |
| location_id | string | Yes | Approved location key |
| target_name | string | Yes | Same enum as target rows |
| forecast_origin_utc | UTC timestamp | Yes | Origin time |
| target_time_utc | UTC timestamp | Yes | Exactly origin plus 24 hourly intervals |
| value | decimal | Yes | Forecast value in declared unit |
| unit | string | Yes | Unit/index convention |
| model_name | string | Yes | Registered model name |
| model_version | string | Yes | Immutable model version |
| feature_schema_id | string | Yes | Feature schema used for inference |
| source_refs | JSON object | Yes | Input source and feature references |
| aqi_standard | string | No | us_epa_method for AQI forecasts |
| aqi_method_version | string | No | EPA method/breakpoint version used to form the forecast target |
| aqi_period_start_utc | UTC timestamp | No | AQI averaging window start when applicable |
| aqi_period_end_utc | UTC timestamp | No | AQI averaging window end when applicable |
| aqi_driver_pollutant | string | No | AQI sub-index driver when available |
| forecast_status | string | Yes | Enum: valid, partial, stale, failed, expired |
| generated_at_utc | UTC timestamp | Yes | Write time |
| expires_at_utc | UTC timestamp | Yes | Target-time expiry |
| execution_id | string | Yes | Forecast run ID |

## 8. Alerts, Reports, and Agent Logs

### 8.1 Alert record

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| alert_id | string | Yes | Unique alert ID |
| location_id | string | Yes | Affected location |
| target_name | string | Yes | Metric that triggered the rule |
| severity | string | Yes | Configured enum; threshold source is mandatory |
| audience | string array | Yes | general_public, sensitive_groups, outdoor_workers |
| forecast_id | string | Yes | Ledger record used by deterministic rule |
| rule_id | string | Yes | Versioned deterministic rule |
| threshold_value | decimal | Yes | Applied rule threshold |
| threshold_unit | string | Yes | Matching metric unit |
| threshold_source_ref | string | Yes | Authoritative URL or source identifier |
| aqi_standard | string | No | Required for AQI alert |
| message | string | Yes | Validated wording; must not alter forecast facts |
| created_at_utc | UTC timestamp | Yes | Alert creation time |
| status | string | Yes | Enum: active, expired, superseded |
| execution_id | string | Yes | Workflow run ID |

### 8.2 Report record

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| report_id | string | Yes | Unique report ID |
| generated_at_utc | UTC timestamp | Yes | Report creation time |
| report_type | string | Yes | Enum: daily, alert_follow_up |
| location_ids | string array | Yes | Locations covered |
| forecast_refs | string array | Yes | Forecast IDs included |
| alert_refs | string array | Yes | Alert IDs included; may be empty |
| structured_facts | JSON object | Yes | Validated values used to write report |
| provider_id | string | No | LLM provider if used |
| prompt_version | string | No | Prompt template version if used |
| generation_mode | string | Yes | Enum: llm_validated, deterministic_template |
| report_text | string | Yes | Final validated text |
| status | string | Yes | Enum: valid, fallback, failed |

### 8.3 Agent, LLM, and failure execution records

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| execution_id | string | Yes | Workflow execution ID |
| event_id | string | Yes | Unique event record ID |
| agent_name | string | No | forecast, alert, weather_report, drift, supervisor |
| event_type | string | Yes | agent_run, llm_call, failure, retry, recovery |
| started_at_utc | UTC timestamp | Yes | Event start time |
| completed_at_utc | UTC timestamp | No | Event completion time |
| status | string | Yes | Enum: started, succeeded, partial, failed, fallback |
| input_refs | JSON object | Yes | Record IDs and schema versions; exclude secrets |
| output_refs | JSON object | No | Forecast, alert, report, or drift event IDs |
| provider_id | string | No | LLM/source provider where relevant |
| model_id | string | No | LLM or forecast model identifier where relevant |
| prompt_version | string | No | Prompt identifier for LLM events |
| latency_ms | integer | No | Non-negative duration |
| retry_count | integer | Yes | Non-negative count |
| error_code | string | No | Safe, bounded error category |
| error_detail | string | No | Sanitized diagnostic; secrets removed |

## 9. Drift Events

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| drift_event_id | string | Yes | Unique drift event |
| detected_at_utc | UTC timestamp | Yes | Detection time |
| location_id | string | No | Location if drift is location-specific |
| target_name | string | No | Target for model drift |
| drift_type | string | Yes | Enum: data, model |
| feature_name | string | No | Feature for data drift |
| score_name | string | Yes | PSI, KS, rolling_error, or versioned alternative |
| score_value | decimal | Yes | Computed score |
| threshold_value | decimal | Yes | Configured threshold |
| reference_window | string | Yes | Versioned training/validation reference |
| live_window_start_utc | UTC timestamp | No | Start of evaluated live window |
| live_window_end_utc | UTC timestamp | No | End of evaluated live window |
| sample_count | integer | Yes | Number of valid examples used |
| matured_label_count | integer | No | Number of forecasts with observed targets |
| action | string | Yes | Enum: record_only, notify, retrain_requested, retrain_started, no_action |
| safeguard_result | JSON object | Yes | Minimum sample, cooldown, daily cap outcomes |
| training_execution_id | string | No | Candidate training run if triggered |
| execution_id | string | Yes | Drift workflow run ID |

## 10. Model and Evaluation Records

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| model_name | string | Yes | Stable registry name |
| model_version | string | Yes | Immutable version identifier |
| target_name | string | Yes | Target enum |
| model_family | string | Yes | statistical, classical_ml, deep_learning, naive_baseline |
| location_strategy | string | Yes | shared_across_locations for approved design |
| feature_schema_id | string | Yes | Feature contract used |
| training_start_utc | UTC timestamp | Yes | Earliest training label time |
| training_end_utc | UTC timestamp | Yes | Latest training label time |
| data_lineage_refs | JSON object | Yes | Source, target, and dataset version references |
| code_revision | string | Yes | Repository commit or release ID |
| parameters | JSON object | Yes | Safe model configuration |
| metrics | JSON object | Yes | Metric names, values, units, sample counts, split |
| promotion_status | string | Yes | candidate, eligible, active, rejected, archived |
| promotion_reason | string | No | Comparison against baseline and active model |
| artifact_ref | string | Yes | Durable artifact location or registry URI |
| previous_active_version | string | No | Rollback target |
| created_at_utc | UTC timestamp | Yes | Registry creation time |
| execution_id | string | Yes | Training run ID |

Evaluation records are stored separately or as a normalized child record so each metric/split comparison is queryable:

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| evaluation_id | string | Yes | Unique evaluation record; example eval-20261210-rainprob-01 |
| model_name | string | Yes | Candidate or active model name |
| model_version | string | Yes | Evaluated model version |
| target_name | string | Yes | Target enum |
| split_name | string | Yes | Enum: train, validation, test; model selection uses validation only |
| split_start_utc | UTC timestamp | Yes | First target timestamp in split |
| split_end_utc | UTC timestamp | Yes | Last target timestamp in split |
| metric_name | string | Yes | MAE, RMSE, R2, Brier score, category accuracy, circular error, or versioned metric |
| metric_value | decimal | Yes | Finite score |
| metric_unit | string | Yes | Metric unit; example percentage_points |
| sample_count | integer | Yes | Positive number of scored rows |
| baseline_model_version | string | No | Naive-baseline version or identifier |
| baseline_metric_value | decimal | No | Comparable score for the same target, split, and metric |
| active_model_version | string | No | Champion version used for promotion comparison |
| eligibility_result | string | Yes | Enum: eligible, rejected, insufficient_data |
| evaluation_data_ref | string | Yes | Durable reference to exact labels/features/split definition |
| created_at_utc | UTC timestamp | Yes | Evaluation completion time |
| execution_id | string | Yes | Training/evaluation run ID |

## 11. Graph State and Checkpoints

### 11.1 Logical shared state

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| state_schema_version | integer | Yes | Shared-state schema version |
| thread_id | string | Yes | Stable logical workflow thread, such as hourly/location-batch ID |
| execution_id | string | Yes | Current workflow execution |
| run_type | string | Yes | hourly, daily, manual_recovery, drift_training |
| city_id | string | Yes | Approved city key; karachi for this project |
| run_started_at_utc | UTC timestamp | Yes | Start time of the current execution |
| location_ids | string array | Yes | Locations in the run |
| forecast_origin_utc | UTC timestamp | No | Forecast origin for forecast-bearing runs |
| target_time_utc | UTC timestamp | No | Target time, exactly origin plus 24 hourly intervals |
| input_refs | JSON object | Yes | Latest feature and source record IDs and versions; payloads remain in durable stores |
| model_versions | JSON object | No | Target-to-model-version map used in the run |
| output_units | JSON object | No | Target-to-unit map matching Forecast Ledger records |
| forecast_refs | string array | No | Ledger IDs already written |
| alert_refs | string array | No | Alert IDs already written |
| drift_refs | string array | No | Drift event IDs |
| agent_status | JSON object | Yes | Per-node status, timestamps, and safe errors |
| failure_refs | string array | No | Durable failure-event IDs for this execution |
| report_ref | string | No | Report ID |
| training_request | JSON object | No | Safeguard result and requested run ID |
| checkpoint_created_at_utc | UTC timestamp | Yes | Checkpoint time |

### 11.2 Checkpoint record

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| checkpoint_id | string | Yes | Unique checkpoint key |
| thread_id | string | Yes | Stable logical graph thread |
| parent_checkpoint_id | string | No | Prior checkpoint for recovery |
| state_schema_version | integer | Yes | Version of serialized state |
| state_payload | JSON object | Yes | Bounded graph state; source histories remain external |
| created_at_utc | UTC timestamp | Yes | Checkpoint write time |
| backend_id | string | Yes | Selected durable backend identifier |

The concrete checkpoint provider, transaction behavior, encryption, and retention remain pending verification.

## 12. Dashboard API Contracts

The UI reads normalized responses; the exact transport can be a direct query or a thin read-only API.

### 12.1 Forecast request

| Field | Type | Required | Meaning, constraints, and example |
|---|---|---:|---|
| location_id | string | Yes | One approved location ID; example clifton_beach |
| as_of_utc | UTC timestamp | No | Return the latest forecast at or before this time; defaults to latest available |
| target_name | string array | No | Filter to supported output names; omitted means all outputs |
| include_context | boolean | No | Include source/model provenance; defaults true |

Requests are read-only. Invalid location IDs or unsupported target names return a validation error with no data mutation.

### 12.2 Forecast response

| Field | Type | Required | Meaning and constraint |
|---|---|---:|---|
| location_id | string | Yes | Approved location ID |
| location_name | string | Yes | Human-readable area name |
| forecasts | JSON object array | Yes | One entry per output; each contains target_name, value, unit, target_time_utc, status, model_version, source_refs |
| aqi_context | JSON object | No | Standard, averaging period, driver pollutant, station/model provenance |
| last_successful_run_utc | UTC timestamp | Yes | Last complete or partial run time |
| data_freshness | string | Yes | fresh, stale, unavailable |
| system_health | string | Yes | healthy, degraded, unavailable |

### 12.3 Alert and report responses

Alert responses use the Alert record contract in Section 8. Report responses use the Report record contract in Section 8. Missing content is represented by an explicit empty state and reason. The response shall not expose credentials, private execution environment data, or unsafe raw provider payloads.

## 13. Relationships, Retention, and Versioning

Logical relationships:

- A raw record belongs to one source and one location or station.
- A feature row references one location, one forecast origin, and multiple source records.
- A target row is keyed by location, origin, target timestamp, and target name.
- A forecast references one feature row, one registered model version, and one target definition.
- Alerts reference forecast IDs and versioned rule IDs.
- Reports reference forecast and alert IDs.
- Agent, LLM, failure, and drift events reference execution IDs and relevant output IDs.
- Training records reference feature/target windows and candidate model versions.
- Graph checkpoints reference thread and execution IDs.

All stores shall define query/access paths for location and event time, target time, execution ID, model version, and source/station ID where applicable. Exact indexes and Feature Store keys are finalized with the physical backend.

Retention durations are pending provider terms and cost review. Apply a versioned retention policy to raw payloads, normalized records, forecasts, logs, models, checkpoints, and artifacts. Preserve lineage and model-evaluation evidence for every active or previously promoted model.

Schema changes require a version increment and a compatibility note. Readers shall reject unsupported schema versions with a visible error rather than silently interpreting fields.

## 14. Validation and Acceptance

1. Every persisted group has a declared key, event-time, schema version, producer, consumer, and retention rule.
2. Unit and timestamp fields are explicit; provider source semantics are preserved.
3. AQI records distinguish raw provider values from the U.S. EPA-method project value.
4. Missing values, zeroes, invalid values, and rejected records remain distinguishable.
5. Forecasts join to the correct location, target time, model version, and feature schema.
6. Alerts and reports link to the forecasts and threshold sources that support them.
7. Graph state contains references rather than duplicated history and is recoverable from a durable backend.
8. No schema stores API secrets, tokens, or personal data.
9. Dashboard contracts provide explicit stale, unavailable, and partial status.
10. Concrete schema implementation matches this logical contract; any differences are recorded for review.

## 15. References

1. Approved AgentWeather PRD-001.
2. Approved AgentWeather TRD-001.
3. Approved AgentWeather HLD-001.
4. Hopsworks Feature Group guides: https://docs.hopsworks.ai/latest/user_guides/fs/feature_group/
5. LangGraph persistence: https://docs.langchain.com/oss/python/langgraph/persistence
6. U.S. EPA AQI breakpoints: https://aqs.epa.gov/aqsweb/documents/codetables/aqi_breakpoints.html
7. World Air Quality Index API: https://aqicn.org/api/
8. OpenAQ API key and terms: https://docs.openaq.org/using-the-api/api-key and https://docs.openaq.org/about/terms
9. Open-Meteo Terms: https://open-meteo.com/en/terms

## 16. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | AgentWeather Engineering Team | Initial logical schema draft for owner review. |
| 1.0 | 2026-12-10 | AgentWeather Engineering Team | Approved by the project owner; baseline for LLD and consistency audit. |
| 1.1 | 2026-12-10 | AgentWeather Engineering Team | Phase 5 consistency correction: make city, run time, forecast context, model versions, and units explicit in shared state; approved in the audit. |
| 1.2 | 2026-12-10 | AgentWeather Engineering Team | Add source license/attribution retention guidance, OpenAQ source example, and explicit AQI method version lineage. |
| 1.3 | 2026-12-11 | AgentWeather Engineering Team | Update the AQI method version and remove a duplicate schema field row. |
| 1.4 | 2026-12-11 | AgentWeather Engineering Team | Add per-pollutant source references for traceable target labels. |
