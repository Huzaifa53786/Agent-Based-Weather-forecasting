# Technical Requirements Document

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | TRD-001 |
| Version | 1.3 |
| Status | Approved |
| Date | 2026-12-11 |
| Prepared by | AgentWeather Engineering Team |

## Table of Contents

1. Purpose and Status
2. Technical Overview
3. Technical Decisions and Verification Status
4. Source and Data Integration Requirements
5. Processing and Feature Requirements
6. Storage and Schema Requirements
7. Modeling and MLOps Requirements
8. Agent and LLM Requirements
9. Automation and CI/CD Requirements
10. Dashboard and Deployment Requirements
11. Security, Observability, and Operations
12. Performance, Reliability, and Cost
13. Dependencies and Risks
14. Technical Acceptance Criteria
15. Preliminary Traceability
16. References
17. Revision History

## 1. Purpose and Status

This document translates the approved Product Requirements Document into technical requirements for implementation and deployment. It covers the runtime, integrations, data processing, storage, ML, agents, automation, dashboard, security, and operational constraints.

Status terms in this draft:

- **Required** means mandated by the approved product requirements or project brief.
- **Recommended** means the proposed implementation choice for owner review.
- **Verified** means supported by current official documentation reviewed on 2026-12-10.
- **Unverified** means live availability, quota, behavior, rights, or compatibility still needs an implementation probe.

No implementation, deployment, or runtime test is claimed by this document.

## 2. Technical Overview

The technical system is organized as a reproducible pipeline:

1. Fetch weather, pollutant, AQI, and UV inputs from configured sources for five Karachi locations.
2. Preserve provider payloads or normalized raw records with source, timestamp, unit, station, and grid-cell lineage.
3. Validate, normalize, align, and transform records using the same code path for backfill and hourly ingestion.
4. Build features and exact 24-hour supervised targets without temporal leakage.
5. Store raw inputs, features, targets, forecasts, logs, and model metadata in durable storage.
6. Compare statistical, classical ML, and deep-learning model families with a 24-hour-naive baseline.
7. Promote only eligible models; keep model versions and rollback metadata.
8. Run one LangGraph with four domain agents and a deterministic supervisor.
9. Schedule the hourly, daily, and drift-triggered work through GitHub Actions.
10. Present real, timestamped outputs and health information in a Streamlit dashboard.

## 3. Technical Decisions and Verification Status

| Area | Decision or direction | Status |
|---|---|---|
| City and locations | Karachi: Clifton Beach, Saddar, North Nazimabad, Malir/Jinnah Airport, Kemari | Approved |
| Backfill | Five years of weather; AQI and UV through verified available history | Approved scope; field coverage unverified |
| Modeling granularity | One shared model set per output, with location ID and coordinates as features | Approved |
| AQI | One U.S. EPA-method index applied to Karachi pollutant data; label as an EPA-method estimate for Karachi | Approved convention; averaging/label availability require verification |
| Agents | Forecast, Alert, Weather Report, Drift, plus deterministic supervisor | Approved |
| Repository visibility | Public | Approved |
| Drift training | Automatically start training within sample, cooldown, and daily-run safeguards; promotion remains gated | Approved direction |
| Weather data | Open-Meteo weather forecast and historical products are primary candidates | Recommended; exact training/inference source pairing needs review |
| AQI observations | OpenAQ and AQICN/WAQI station values and pollutants are candidates | OpenAQ requires a key and source-level license checks; WAQI cached/archive redistribution is prohibited under current terms |
| Air-quality model fields | Open-Meteo global CAMS outputs may be recorded as a separate model source | Coarse and modeled; do not treat as station observations |
| Feature Store and Registry | Hopsworks free plan is the primary candidate | Current plan lists these capabilities; quotas, SDK workflow, and capacity unverified |
| Graph checkpoint storage | Durable LangGraph checkpointer required; backend remains provider-neutral pending Hopsworks compatibility review | Unverified |
| Dashboard host | Streamlit Community Cloud | Recommended; current resource limits and suitability require deployment review |
| LLM provider | Provider-abstracted optional service such as Groq; deterministic templates always available | Recommended; provider and current limits unverified |

## 4. Source and Data Integration Requirements

### 4.1 Source coverage

| Source | Intended role | Documented coverage | Technical constraints and open checks |
|---|---|---|---|
| Open-Meteo Weather Forecast API | Current provider-model weather input and optional comparison forecast | Hourly weather forecast fields and location/grid metadata | Confirm exact fields, timestamps, model selection, license, attribution, non-commercial/production terms, and rate limits |
| Open-Meteo Historical Weather API | Five-year weather backfill and target-label candidate | ERA5 hourly history from 1940; ERA5-Land from 1950; ECMWF IFS from 2017; spatial resolution varies by dataset | Use one consistent dataset during an experiment; record dataset and returned grid coordinates; reanalysis is model-derived, not a station observation |
| Open-Meteo Historical Forecast API | Optional retrospective forecast inputs for forecast-style validation | Official docs describe archived operational forecasts beginning around 2022 | Coverage varies by model; not sufficient by itself for the full five-year target; compare source semantics before use |
| Open-Meteo Air Quality API | Pollutant and AQI forecast context; optional separate modeled input | Air-quality forecast up to seven days; global CAMS atmospheric-composition forecast at about 45 km and three-hour intervals from August 2022; Europe CAMS products are Europe-only | Do not use European AQI products for Karachi; retain global CAMS values as model-derived inputs, not station measurements; no five-year hourly AQI archive is established |
| OpenAQ API | Candidate station-level pollutant observations | API catalog exposes station, sensor, and measurement resources | Requires an API key; verify Karachi station/sensor history, exact pollutants and units, station-to-area distances, source license, attribution, and redistribution permission |
| AQICN/WAQI API and Karachi map | Candidate live station-level AQI and pollutant context | Current map lists multiple Karachi monitoring stations | Token and station checks required; do not cache/archive or redistribute data under current terms without a separate agreement |
| Pakistan EPA reports | Public authoritative cross-check and context | Official site lists monthly AQI report archives | Inspect report files for Karachi coverage, pollutant data, time resolution, and calculation method; do not assume the reports are an hourly training API |

The five location coordinates must be checked against provider-returned grid cells and station metadata. A requested point may resolve several kilometres away. The system must report when multiple locations share a grid cell or lack a nearby station.

### 4.2 AQI source and calculation

1. Preserve station-reported AQI and provider metadata as source data.
2. Preserve raw pollutant concentrations individually; never substitute zero for an unavailable pollutant.
3. Calculate the project AQI only under the selected U.S. EPA method, using the applicable, versioned breakpoints and pollutant-specific averaging periods.
4. Record the pollutant driving the index, input coverage, target period, source, and calculation version.
5. Compare a source-reported index with the project index only after confirming scale and averaging equivalence.
6. Mark the forecast unavailable when valid pollutant coverage or the required averaging window is absent.
7. Display the result as an “U.S. EPA-method AQI estimate for Karachi,” with provenance and limitations.

### 4.3 API adapter behavior

Each external provider shall have a separate adapter with a common internal contract:

- Request configuration, source name, request time, and non-secret response metadata.
- Parsed values with original units and timestamps.
- Normalized values with conversion lineage.
- Provider location, grid-cell, or station identifiers.
- Status, retry count, latency, and safe failure detail.

Adapters shall validate HTTP status, response schema, required fields, types, units, timestamp ordering, and physically plausible ranges. Retries shall be bounded with backoff; malformed responses shall be logged and quarantined from model inputs. Provider tokens shall be read from secret storage and never appear in logs.

## 5. Processing and Feature Requirements

| ID | Technical requirement | Priority / status |
|---|---|---|
| TRD-001 | Use Python as the application and ML language. Pin the exact supported interpreter and dependencies after checking compatibility; Python 3.11 or later is the current project baseline proposal. | Required language; version proposed |
| TRD-002 | Use a locked, reproducible dependency workflow. The current recommendation is uv with a committed lockfile; Poetry is an acceptable alternative if selected before repository setup. | Recommended |
| TRD-003 | Use pandas and NumPy for canonical tabular processing. Evaluate Polars only if measured backfill runtime or memory needs justify the added dependency. | Recommended |
| TRD-004 | Implement provider adapters for weather and air-quality sources behind source-specific interfaces; never merge source-reported AQI into the EPA-method target without validated equivalence. | Required |
| TRD-005 | Normalize timestamps to UTC at ingestion and retain the provider timezone, UTC offset, and original timestamp. Convert to Asia/Karachi only for display or documented local-day calculations. | Required |
| TRD-006 | Build a shared validation and transformation path for historical backfill and hourly inference. Every transformation shall be versioned or traceable to a code version. | Required |
| TRD-007 | Create labels only at exactly 24 hourly intervals after origin. Reject rows with missing timestamps across the horizon and exclude unavailable targets. | Required |
| TRD-008 | Prevent leakage in lag, rolling, interpolation, imputation, split, and source-join operations. Fit learned transformations on training data only. | Required |
| TRD-009 | Preserve missingness indicators where appropriate. Imputation shall be variable-specific and documented; source downtime shall not silently produce synthetic observations. | Required |
| TRD-010 | Encode hour, day, season, location, and suitable cyclical terms. Wind direction shall use circular representation; calm-wind direction may be undefined. | Required |
| TRD-011 | Treat precipitation amount and occurrence probability as separate targets. Define measurable-rain threshold from source resolution and domain checks before training acceptance. | Required; threshold pending |
| TRD-012 | Verify historical UV coverage and alignment. Current documentation establishes UV Index in forecast products and daily UV variables in some historical forecast products, but does not establish five years of hourly UV labels for all five locations. | Required probe; coverage unverified |
| TRD-013 | Record a row-level quality state and missingness reason for each target and source field. | Required |

## 6. Storage and Schema Requirements

### 6.1 Proposed Hopsworks use

The current Hopsworks pricing page lists one free project and Feature Store plus Model Registry. The exact quota and compatibility with the full workload remain unverified. If selected, the initial feature groups should be separated by responsibility:

- Raw weather provider records.
- Raw AQI and pollutant records by source/station.
- Engineered weather and air-quality features.
- Supervised targets and target-quality status.
- Forecast Ledger.
- Agent, LLM, failure, and drift event records.

Each time-series record should include a stable key, location ID, event time in UTC, source, schema version, and ingestion/run ID. Feature groups shall define primary keys, event-time fields, schema evolution, retention, and duplicate-write behavior.

### 6.2 Model and graph persistence

The Model Registry shall store model version, target, location strategy, training window, feature schema version, code revision, parameters, evaluation metrics, eligibility decision, artifact reference, and promotion/rollback metadata.

LangGraph requires a persistent checkpointer for graph state across runs. The Hopsworks Feature Store is not assumed to implement LangGraph’s checkpointer interface. Select and verify a durable checkpointer backend before implementation. SQLite may be used for local development only; it shall not be treated as cross-run persistence on ephemeral GitHub-hosted runners.

### 6.3 Capacity and fallback

Estimate storage and write volume using the five-location, five-year dataset and forecast/log retention requirements. The fallback must survive the end of a hosted runner job. Local Parquet/SQLite files are suitable for local development and export, but are not a production persistence plan by themselves. If Hopsworks or a durable fallback cannot satisfy the requirements, document evidence, options, cost, and impacts and obtain architecture approval before changing the baseline.

## 7. Modeling and MLOps Requirements

| ID | Technical requirement | Priority / status |
|---|---|---|
| TRD-014 | Compare statistical models such as SARIMAX, classical ML models such as Ridge or HistGradientBoosting, and a CPU-capable sequence model such as a small LSTM where applicable. Do not force an unsuitable family onto a target. | Required families; exact algorithms recommended |
| TRD-015 | Use a separate target pipeline or justified multi-output pipeline. The approved initial approach is one model set per output across locations, using location ID and coordinates as features where validated. | Required scope |
| TRD-016 | Implement a 24-hours-ago value baseline when valid, and document its fallback for missing source history. | Required |
| TRD-017 | Use chronological train/validation/test partitions. Keep the final test partition out of feature and hyperparameter selection. Report sample counts and temporal coverage. | Required |
| TRD-018 | Report MAE and RMSE for regression, R² when informative, calibrated-probability metrics for rain, category accuracy/confusion for AQI and UV where categories apply, and circular angular error for wind direction. | Required |
| TRD-019 | Define promotion criteria before candidate evaluation. A candidate must meet target-specific eligibility checks and beat both the active model and the 24-hour-naive baseline on predeclared validation criteria; retain the active artifact for rollback. Protected test results shall not influence selection or promotion. | Required |
| TRD-020 | Provide explainability using SHAP, permutation importance, LIME, or another compatible method. Document explainer limitations by model family and target. | Required; tool choice recommended |
| TRD-021 | Record dataset version, feature schema, source coverage, random seeds, code revision, model parameters, fit time, and evaluation results for each training run. | Required |
| TRD-022 | A drift-triggered training run shall not promote a model automatically unless the same promotion criteria as daily training pass. | Required |

Scikit-learn is recommended for classical models and preprocessing. Statsmodels is recommended for statistical baselines and SARIMAX. PyTorch is the proposed deep-learning framework. Exact package versions shall be selected and locked at implementation after compatibility review; no model performance is claimed in this TRD.

## 8. Agent and LLM Requirements

### 8.1 LangGraph workflow

Use one LangGraph StateGraph with a typed, versioned shared state and deterministic supervisor node. Domain nodes:

1. **Forecast Agent:** loads the active model and latest features; writes each forecast and provenance to the Forecast Ledger.
2. **Alert Agent:** applies deterministic threshold rules to forecast records and emits structured alerts.
3. **Weather Report Agent:** creates a daily report and a report after a newly raised alert.
4. **Drift Agent:** evaluates feature drift and labeled forecast error, records findings, and conditionally signals candidate training.
5. **Supervisor node:** routes nodes, handles conditional paths, retries, idempotency, checkpoints, and partial failures. It does not make numeric or public-health decisions.

Hourly path: ingest and validate, feature build, Forecast Agent, Alert Agent, Drift Agent, then Weather Report Agent when a new alert exists. Daily path: training and model evaluation, eligible promotion, and Weather Report Agent. The supervisor and schedule entry points shall be deterministic and logged.

LangGraph provides checkpointers for graph state and stores for application data. The selected checkpointer backend and hosted-service compatibility remain open until a persistent store is verified. Graph state shall reference durable forecast/log records rather than duplicate large raw datasets.

### 8.2 LLM integration

LLM use is optional and limited to natural-language phrasing or contextualization of verified structured facts. Use a provider interface, bounded timeouts/retries, rate-limit handling, output schema validation, prompt versioning, and deterministic fallback templates. Store provider/model identifier, prompt version, input/output references, status, latency, and failure reason; avoid storing secrets or unnecessary personal data. Current provider availability, terms, and rate limits must be checked before selection.

## 9. Automation and CI/CD Requirements

GitHub Actions is the required automation baseline. Store workflow definitions under .github/workflows and use:

- **Hourly:** ingestion, validation, feature generation, forecast, alerts, drift checks, and conditional report.
- **Daily:** candidate training/evaluation, gated model promotion, and daily report.
- **Drift-triggered:** conditional candidate-training job when drift rules and safeguards pass.
- **Pull request:** lint, type checks, and automated tests after implementation.
- **Manual recovery:** workflow dispatch for authorized backfill/recovery and controlled retraining.

Use UTC schedules offset from the start of the hour to reduce known queue delays. Scheduled workflows run from the default branch; public-repository schedules can be disabled after 60 days without repository activity. Runs shall be idempotent, recover missing hours, avoid concurrent writes for the same interval, expose job status, and handle a delayed run without corrupting chronology.

Use the minimum GITHUB_TOKEN permissions per job. API tokens belong in repository or deployment secret stores. Do not commit credentials. Standard GitHub-hosted runner usage is currently documented as free for public repositories; artifact/cache storage, service quotas, and workflow queue behavior still require monitoring.

## 10. Dashboard and Deployment Requirements

| Layer | Proposed technology | Technical requirements |
|---|---|---|
| UI | Streamlit | Read-only presentation of source-backed records; loading, empty, stale, unavailable, and error states |
| Charts | Plotly | Correct units, target times, time-zone conversion, explicit forecast/observation distinction, accessible labels |
| Hosting | Streamlit Community Cloud | Verify app resources, secrets configuration, public-repository linkage, hibernation, and current deployment limits |
| Data access | Durable project data store or generated public-safe data view | Dashboard shall not require broad write credentials; never expose provider tokens |

The app shall display location, update time, target time, source, active model version, and status. AQI cards must identify the U.S. EPA-method estimate and its pollutant/averaging context. The app shall clearly identify shared grid cells or station distance/absence. No chart may imply site-level precision unsupported by the source resolution.

## 11. Security, Observability, and Operations

- Store OpenAQ, LLM, and other API tokens in GitHub or Streamlit secret stores. WAQI tokens are not part of the archive implementation path.
- Use least-privilege workflow permissions and separate read/write jobs where practical.
- Validate and bound all external response fields; avoid unsafe deserialization and shell interpolation.
- Exclude secrets and personal data from structured logs.
- Use structured JSON or schema-versioned event records with execution IDs and UTC timestamps.
- Track ingestion age, source failures, forecast completion, active model, last training, LLM failures, drift status, and report generation.
- Define retention for raw data, forecasts, agent logs, prompt metadata, drift events, artifacts, and workflow artifacts.
- Add provider attribution and license terms in the dashboard and README as required by each source.
- Provide a safe stale-data state rather than silently presenting old forecasts as current.

## 12. Performance, Reliability, and Cost

The PRD contains draft targets: hourly pipeline 95th percentile below 10 minutes; warm dashboard response below 5 seconds; at least 95% successful scheduled runs per rolling week; three bounded retries; and a stale banner after two missed hourly cycles. Treat them as proposed service objectives until implementation measurements and owner review confirm them.

Cost target is zero recurring service cost using approved free plans. Validate current data-source limits, Hopsworks project/storage/compute quotas, artifact retention, LLM limits, and dashboard resources. Do not silently switch to paid tiers. If any mandatory capability cannot be provided within the zero-cost target, document the evidence and present alternatives before changing architecture.

### Cross-cutting technical requirement IDs

| ID | Technical requirement | Priority / status |
|---|---|---|
| TRD-023 | Define Hopsworks feature groups with stable primary keys, UTC event-time fields, source/location lineage, schema versioning, duplicate-write behavior, and retention. Separate raw weather, source-specific pollutants/AQI, features, targets, forecasts, and operational logs by responsibility. | Recommended; verify current plan and SDK |
| TRD-024 | Record model version, target, location strategy, training window, feature schema, code revision, parameters, artifacts, evaluation scores, promotion decision, and rollback reference in the Model Registry. | Required; Hopsworks registry capability to verify |
| TRD-025 | Persist LangGraph checkpoints across workflow runs using a supported durable checkpointer. SQLite is local-development-only and shall not be treated as hosted-runner persistence. | Required; backend unverified |
| TRD-026 | Ensure all data, model artifacts, logs, and checkpoints required across scheduled runs survive hosted-runner termination. Any fallback store must be durable and selected through an approved architecture decision. | Required |
| TRD-027 | Implement one typed, versioned LangGraph state shared by the four domain agents and supervisor. State shall reference durable records rather than duplicate full raw histories. | Required |
| TRD-028 | Implement deterministic routing, retries, idempotency, checkpointing, and partial-failure handling in the supervisor. The hourly order is Forecast, Alert, Drift, and conditional Weather Report; the daily path includes training and report generation. | Required |
| TRD-029 | Keep LLM use optional and limited to phrasing/context for validated facts. Apply timeouts, bounded retries, rate-limit handling, structured-output validation, prompt versioning, safe logs, and template fallback. | Required behavior; provider recommended and unverified |
| TRD-030 | Define UTC schedules for hourly ingestion/forecast/alerts/drift, daily training/report, and safeguarded drift-triggered training. Record run IDs and source interval to support recovery. | Required |
| TRD-031 | Offset scheduled jobs from the start of the hour, use the default branch, prevent overlapping writes, recover missed intervals, and make every ingestion/backfill job idempotent. | Required |
| TRD-032 | Apply least-privilege GITHUB_TOKEN permissions and place provider tokens only in secret stores. Do not commit or log secrets. | Required |
| TRD-033 | Serve a read-only public dashboard with explicit source, location, forecast target, model version, freshness, AQI method, and system status. Dashboard access shall not require broad write credentials. | Required |
| TRD-034 | Emit structured, schema-versioned operational records for ingestion, forecast, training, agent/LLM calls, failures, drift, promotion, and recovery. Include UTC timestamps and execution IDs. | Required |
| TRD-035 | Set and document retention for raw records, forecasts, features, model artifacts, checkpoints, agent/LLM logs, drift events, and workflow artifacts. Include source attribution and license metadata. | Required |
| TRD-036 | Verify free-plan quotas, usage terms, source attribution, API token requirements, and storage/compute limits before adopting each service. Do not activate a paid plan or incur unapproved recurring cost. | Required |
| TRD-037 | Measure and report performance, reliability, accessibility, and stale-data behavior against the approved PRD-NFR-001 to PRD-NFR-010 acceptance measures. Any exception requires an approved PRD change. | Required; acceptance evidence |
| TRD-038 | Add CI checks for formatting/lint, type checking, automated tests, dependency/security review, and workflow validation. Tests shall cover the requirements in the PRD and this TRD. | Required before implementation acceptance |
| TRD-039 | Verify Streamlit Community Cloud deployment, secrets, sleep/resource behavior, dependency installation, and current limits before treating the dashboard as production-ready. | Required probe; host recommended |

## 13. Dependencies and Risks

| ID | Dependency or risk | Mitigation / validation |
|---|---|---|
| TRD-R-001 | OpenAQ requires an API key and source-level terms checks; WAQI terms prohibit cached/archive redistribution without a separate agreement. | Keep an OpenAQ key secret; inspect each selected sensor's license, station coverage, measurements, and historical depth before storage or public display. |
| TRD-R-002 | Global CAMS is spatially coarse and three-hourly; station-level city differences are not represented. | Treat as a separate modeled input and retain its resolution; use station readings for observations when verified. |
| TRD-R-003 | AQI pollutant coverage and averaging periods may not support the selected EPA-method target. | Probe source fields and implement validity rules before training. |
| TRD-R-004 | Five-year hourly UV history is not established. | Probe archived sources; preserve UV as unavailable until a suitable source is approved. |
| TRD-R-005 | Hopsworks free-plan limits or Python SDK behavior may not fit writes, registry, or run persistence. | Verify capacity and integration in a disposable project before implementation. |
| TRD-R-006 | LangGraph checkpointer is not assumed to map directly to Hopsworks. | Select a durable compatible checkpointer; SQLite remains local-only. |
| TRD-R-007 | GitHub scheduled events may be delayed, dropped, or disabled after inactivity. | Stagger UTC schedule, maintain repository activity, recover missing hours, and show freshness. |
| TRD-R-008 | Public repository makes source and workflow configuration visible. | Keep all credentials outside Git and avoid sensitive data in logs/artifacts. |
| TRD-R-009 | Training labels may come from model-derived reanalysis while live inputs come from another product. | Record product lineage, evaluate source mismatch, and choose an explicit validation design before model selection. |

## 14. Technical Acceptance Criteria

1. Every provider adapter has a documented request/response contract, source attribution, units, timezone rules, error behavior, and credential handling.
2. A location probe records requested coordinates and returned weather grid or AQI station identity for all five sites.
3. The weather backfill can reproduce the live normalization and feature path and reports exact coverage and gaps.
4. AQI training labels identify standard, averaging period, pollutant inputs, source, and calculation version; invalid or incomplete labels are excluded.
5. UV, AQI, and weather coverage limitations are visible in the data-quality report before model training.
6. Target generation is exactly 24 hourly intervals; no feature or transformation uses future values.
7. Storage writes are idempotent, schema-versioned, and durable across hosted-runner termination.
8. Candidate model records include code, data, feature, split, parameter, and metric provenance.
9. The four domain agents and deterministic supervisor have explicit typed inputs/outputs, persistence, retry, and partial-failure behavior.
10. Automatic drift training respects cooldown, minimum sample, daily-run, and promotion constraints.
11. GitHub workflows use least-privilege permissions, stagger schedules, and recover missing intervals safely.
12. Dashboard access does not expose source tokens and always reports source, target time, model version, freshness, and error state.
13. Current service terms and resource limits are recorded before deployment; paid plans are not activated without owner review.
14. Automated tests are planned for adapter contracts, timestamp continuity, leakage, metric transformations, model promotion, graph transitions, drift safeguards, fallbacks, security, and dashboard states. Results will only be claimed after execution.

## 15. Preliminary Traceability

| TRD IDs | PRD IDs | Proposed design area | Evidence |
|---|---|---|---|
| TRD-001 to 003 | PRD-FR-002, 003, 022; PRD-NFR-006, 007 | Runtime, dependencies, tabular processing | Lockfile, reproducible setup, type/lint output |
| TRD-004 to 013 | PRD-FR-001 to 009, 021 | Source adapters, validation, targets, features | Provider probes, lineage, missingness and leakage checks |
| TRD-023 to 026 | PRD-FR-002, 003, 012, 018, 019 | Feature groups, ledger, registry, checkpoints | Durable read/write and restart evidence; schema records |
| TRD-014 to 022 | PRD-FR-009 to 013, 017 | Modeling, evaluation, registry, explanations | Chronological scores, promotion and rollback records |
| TRD-027 to 029 | PRD-FR-014 to 018 | LangGraph state, deterministic agents, LLM fallback | Graph transition and failure-path evidence |
| TRD-030 to 032, TRD-038 | PRD-FR-019, 023; PRD-NFR-001 to 003 | GitHub Actions workflows and CI | Schedule, permissions, idempotency, recovery, and CI evidence |
| TRD-033, TRD-037, TRD-039 | PRD-FR-020, 021; PRD-NFR-003, 004, 008 | Streamlit application and hosting | State, freshness, accessibility, performance, and resource review |
| TRD-032, TRD-034 to 036 | PRD-FR-018, 023; PRD-NFR-005, 010 | Secrets, logs, retention, attribution, monitoring, cost | Configuration review, safe-log evidence, and service-limit records |

The detailed field-by-field data contract and graph state schema belong in the Backend Schema document. Module signatures and algorithms belong in the Low-Level Design. They are not duplicated here.

## 16. References

All web references accessed 2026-12-11.

1. AgentWeather Project Brief, supplied by the project owner.
2. AgentWeather Master Project Prompt, supplied by the project owner.
3. Approved AgentWeather Product Requirements Document, PRD-001.
4. Open-Meteo, Historical Weather API: https://open-meteo.com/en/docs/historical-weather-api
5. Open-Meteo, Historical Forecast API: https://open-meteo.com/en/docs/historical-forecast-api
6. Open-Meteo, Air Quality API: https://open-meteo.com/en/docs/air-quality-api
7. Open-Meteo, Pricing and usage: https://open-meteo.com/en/pricing
8. World Air Quality Index, API: https://aqicn.org/api/
9. World Air Quality Index, Karachi map: https://aqicn.org/map/karachi/
10. U.S. EPA, AQI Breakpoints: https://aqs.epa.gov/aqsweb/documents/codetables/aqi_breakpoints.html
11. U.S. EPA, AQI calculation requirements: https://www.epa.gov/system/files/documents/2024-04/2024-pm-naaqs-fr-published.pdf
12. Hopsworks, Pricing: https://www.hopsworks.ai/pricing
13. Hopsworks, Feature Group guides: https://docs.hopsworks.ai/latest/user_guides/fs/feature_group/
14. LangChain, LangGraph persistence: https://docs.langchain.com/oss/python/langgraph/persistence
15. GitHub Docs, Workflow syntax: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax
16. GitHub Docs, Actions billing and usage: https://docs.github.com/en/actions/concepts/billing-and-usage
17. Streamlit Docs, Community Cloud: https://docs.streamlit.io/deploy/streamlit-community-cloud
18. scikit-learn, User Guide: https://scikit-learn.org/stable/user_guide.html
19. statsmodels, Documentation: https://www.statsmodels.org/stable/index.html
20. PyTorch, Documentation: https://docs.pytorch.org/docs/stable/
21. OpenAQ API keys and terms: https://docs.openaq.org/using-the-api/api-key and https://docs.openaq.org/about/terms
22. Open-Meteo Terms: https://open-meteo.com/en/terms
23. U.S. EPA, Technical Assistance Document for the Reporting of Daily Air Quality, EPA-403/B-26-003 (May 2026): https://document.airnow.gov/technical-assistance-document-for-the-reporting-of-daily-air-quailty.pdf

## 17. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | AgentWeather Engineering Team | Initial TRD draft following PRD approval. |
| 1.0 | 2026-12-10 | AgentWeather Engineering Team | Approved by the project owner; baseline for the HLD. |
| 1.1 | 2026-12-10 | AgentWeather Engineering Team | Phase 5 consistency corrections: align promotion baseline and NFR status with approved PRD; approved in the audit. |
| 1.2 | 2026-12-10 | AgentWeather Engineering Team | Add OpenAQ as a pollutant-observation candidate and record provider-specific archive and redistribution gates. |
| 1.3 | 2026-12-11 | AgentWeather Engineering Team | Update the AQI method reference to EPA's May 2026 guidance. |
