# High-Level Design

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | HLD-001 |
| Version | 1.2 |
| Status | Approved |
| Date | 2026-12-11 |
| Prepared by | AgentWeather Engineering Team |

## Table of Contents

1. Purpose and Authority
2. Scope and Architecture Decisions
3. Architecture Goals and Principles
4. System Context
5. Overall Architecture
6. Component Responsibilities and Interfaces
7. Data Pipeline
8. Data and Persistence Architecture
9. Training, Registry, and Promotion
10. Forecast Serving and Agent Workflow
11. Dashboard and User Access
12. Automation and Deployment
13. Security and Privacy
14. Fault Tolerance and Recovery
15. Scalability, Monitoring, and Cost
16. Open Decisions and Risks
17. Requirement Traceability
18. HLD Acceptance Criteria
19. References
20. Revision History

## 1. Purpose and Authority

This High-Level Design describes the system context, major components, data flows, interfaces, persistence, automation, deployment, and operational behavior for AgentWeather.

Once approved, this HLD is the authoritative source for the overall architecture. The Backend Schema, UI/UX Brief, Low-Level Design, architecture diagrams, and implementation must agree with it. Changes to a material architecture decision must identify affected requirements and components and receive owner review.

The design reflects approved requirements in PRD-001 and technical requirements in TRD-001. It keeps implementation details that require live source or service probes visibly pending.

## 2. Scope and Architecture Decisions

### 2.1 Approved scope

- One city: Karachi, Pakistan.
- Five locations: Clifton Beach, Saddar, North Nazimabad, Malir/Jinnah Airport, and Kemari.
- Five-year weather backfill; AQI and UV history only to verified available depth.
- One model set per output across locations, with location identity available as a feature.
- Six brief-level metrics, represented as eight forecast values: AQI, temperature, precipitation amount, rain probability, relative humidity, UV Index, wind speed, and wind direction.
- A single U.S. EPA-method AQI estimate for Karachi, calculated and labeled with its source and averaging context.
- Four domain agents coordinated by a deterministic supervisor.
- Public GitHub repository, GitHub Actions automation, and a proposed Streamlit dashboard.
- Automatic drift-triggered candidate training within safeguards; model promotion remains quality-gated.

### 2.2 Proposed components

Open-Meteo is the primary weather source candidate, subject to its non-commercial-use and attribution terms. OpenAQ is the first pollutant-observation candidate, subject to API key, source-level license, station coverage, and redistribution checks. AQICN/WAQI may provide live context only if terms allow; it is excluded from cached/archive redistribution under current terms unless separately authorized. Open-Meteo global CAMS values remain a separate modeled source. Hopsworks is the proposed Feature Store and Model Registry. Streamlit Community Cloud is the proposed dashboard host. The optional LLM provider is abstracted and may be disabled.

The durable graph checkpointer, dashboard read path, final source set for AQI and UV, and free-tier storage fit remain open until verified. This HLD does not assume that a hosted GitHub runner provides persistence after a job ends.

## 3. Architecture Goals and Principles

1. **Traceable forecasts:** retain forecast origin, target time, location, source lineage, model version, run ID, and data freshness.
2. **No temporal leakage:** train and infer through shared transformations with explicit horizon and timestamp continuity checks.
3. **Honest source semantics:** distinguish station measurements, provider-model forecasts, reanalysis, and calculated AQI.
4. **Deterministic decisions:** threshold checks, model eligibility, drift safeguards, and graph routing use deterministic code.
5. **Resilient operation:** partial source or LLM failure must not silently publish fabricated data; preserve the last valid result with a stale marker.
6. **Public by design:** the repository and dashboard are public, while all provider credentials remain in secret stores.
7. **Scale to approved scope:** support five locations and approximately 219,000 hourly weather rows for a five-year window, plus features and operational records.
8. **Reviewable cost:** use approved free plans where feasible and surface cost or quota changes before adoption.
9. **Explicit spatial limits:** show source grid cells and station identities; do not imply neighborhood precision unsupported by data.

## 4. System Context

Residents, outdoor workers, and reviewers use the dashboard. Maintainers update the public repository and monitor scheduled runs. GitHub Actions fetches data from public providers, transforms and stores it, trains and evaluates models, and runs forecasts and agents. Persisted forecast and health records feed the dashboard.

The seven Mermaid diagrams below are supporting architecture files:

- [System context](../diagrams/system_context.mmd)
- [Overall architecture](../diagrams/system_architecture.mmd)
- [Data pipeline](../diagrams/data_pipeline.mmd)
- [Training pipeline](../diagrams/training_pipeline.mmd)
- [Forecast workflow](../diagrams/forecast_workflow.mmd)
- [Agent workflow](../diagrams/agent_workflow.mmd)
- [Deployment architecture](../diagrams/deployment.mmd)

## 5. Overall Architecture

The design separates scheduled orchestration, source adapters, transformations, durable storage, model lifecycle, agent orchestration, and presentation.

### 5.1 Logical layers

| Layer | Responsibility | Primary boundary |
|---|---|---|
| External data | Weather forecast/archive, AQI/pollutant stations, AQI reference method | Provider-specific adapters; every response retains source metadata |
| Orchestration | Hourly, daily, manual recovery, and qualified drift-triggered runs | GitHub Actions workflows and Python entry points |
| Ingestion and quality | Fetch, normalize, validate, deduplicate, align, and record source status | Normalized source-record contract |
| Features and targets | Build lags, rolling/calendar features, target labels, and quality indicators | Shared deterministic transformation package |
| Feature and model storage | Persist source data, feature groups, target records, registry models, and operational records | Hopsworks candidate; quotas and SDK behavior pending |
| Forecast and agents | Load the active model, write forecasts, evaluate hazards/drift, and generate reports | LangGraph state and Forecast Ledger |
| Presentation | Read-only public display of fresh forecasts, reports, alerts, explanations, drift, and health | Streamlit dashboard using a public-safe persisted read path |

### 5.2 End-to-end flow

1. An hourly workflow identifies the expected input interval and the five configured locations.
2. Source adapters fetch weather and eligible AQI/pollutant fields. Provider responses and status metadata are recorded separately.
3. Validation rejects malformed values and records missingness, source age, and grid/station identity.
4. Normalization converts units and timestamps, deduplicates, and aligns data without merging incompatible AQI indices.
5. The shared feature builder creates the same inference features used in training. The target builder handles backfill labels separately and enforces the exact 24-hour horizon.
6. Valid raw data, features, and targets are persisted.
7. The hourly forecast run loads the active registered model and latest valid feature row, then records a forecast for target time t+24 hours.
8. The Alert Agent applies deterministic thresholds. The Drift Agent evaluates source-feature distributions and matured forecast errors.
9. A qualified drift event may start a candidate training run. Promotion uses the same eligibility rules as daily training.
10. The dashboard reads the latest ledger and health records and displays freshness and data-quality state.

## 6. Component Responsibilities and Interfaces

| Component | Input | Output | Failure behavior |
|---|---|---|---|
| Location configuration | Approved location IDs and coordinates | Versioned location set | Reject unknown IDs or invalid coordinates |
| Weather adapter | Coordinates, time window, requested variables | Source-tagged weather records | Bounded retry; record error and missing interval |
| AQI/pollutant adapter | Station or coordinate request and secret token if required | Source-specific station/index/pollutant records | Never substitute another standard silently |
| Quality and normalization | Raw provider records | Validated normalized records and quality states | Quarantine invalid rows; preserve safe failure details |
| Feature/target builder | Normalized time series and schema version | Feature rows and target rows | Exclude discontinuous or incomplete labels |
| Feature Store client | Versioned records | Durable feature and log writes | Fail workflow visibly; do not claim success on partial write |
| Training service | Features, targets, split policy, candidate configuration | Candidate artifact and evaluation record | Keep active model if training or evaluation fails |
| Registry client | Eligible candidate and evidence | Versioned active/candidate model metadata | Do not promote on registry failure |
| Forecast runner | Latest eligible features and active model | Forecast Ledger records | Preserve prior forecast with stale status if new run fails |
| LangGraph supervisor | Run type, state version, component statuses | Deterministic routing and final status | Resume or fail with recorded checkpoint and step status |
| Domain agents | Typed state and referenced records | Forecast, alert, report, or drift event | Use deterministic fallback or mark unavailable |
| Dashboard | Public-safe ledger and operational records | Read-only pages and charts | Show stale/unavailable status; never fabricate a value |

Detailed field names, types, constraints, and API payloads belong in the Backend Schema. Class and function signatures belong in the Low-Level Design.

## 7. Data Pipeline

### 7.1 Live ingestion

Each run has a unique execution ID and a target interval. It fetches weather records for all approved locations and AQI/pollutant records only for sources that pass the coverage probe. Multi-location responses are split into normalized location records while preserving provider-returned coordinates and source IDs.

Raw provider records are stored before transformation where the selected service and license permit. The pipeline records the requested point and actual grid cell or station. Data from different sources remain separate until field-level alignment rules are defined. A provider-reported AQI is retained as reported data; the project EPA-method AQI is a distinct derived value.

### 7.2 Backfill

Backfill invokes the same adapters, normalization rules, and feature code as hourly operation. It runs in bounded date windows, is restartable and idempotent, and records window status and row counts. Weather aims for the approved five-year period. AQI and UV use the maximum verified history and may have shorter coverage.

The latest 24 hours are feature-only until target values mature. A history report identifies missing intervals, source version, model resolution, unit transformations, and the fraction of usable target rows.

### 7.3 Time and target handling

All event times use UTC in storage. The UI converts to Asia/Karachi. A forecast origin at t targets the value exactly 24 hourly intervals later. Shifts, rolling windows, and joins must not bridge missing timestamps. Precipitation amount is the accumulation over the hour ending at target time; rain probability is a separate calibrated output. Wind direction is circular and follows the declared meteorological from-direction convention.

The AQI target applies the approved U.S. EPA method and applicable pollutant averaging periods. If the required data or valid period is missing, the target is unavailable. It is never filled by copying a European AQI or a differently averaged source value.

## 8. Data and Persistence Architecture

### 8.1 Feature and operational records

Hopsworks is the primary Feature Store and Model Registry candidate. Proposed feature groups separate raw weather, raw source-specific pollutant/AQI values, engineered features, targets, Forecast Ledger, agent/LLM/failure events, and drift events. Every time-series group has a stable key, UTC event-time, source identity, location ID where applicable, and schema version.

The current Hopsworks free plan lists one project with Feature Store and Model Registry. Exact storage, compute, retention, and client integration limits remain unverified. Capacity and Python SDK probes are a prerequisite to implementation.

### 8.2 Graph state and durable writes

LangGraph uses a persistent checkpointer for graph state across executions. Hopsworks is not assumed to implement the LangGraph checkpointer contract. Select a supported durable checkpointer before implementation. Local SQLite is suitable only for local development; hosted GitHub runners are ephemeral.

The Forecast Ledger is the user-facing source for forecasts and forecast lineage. Agent state references ledger and event IDs rather than duplicating source histories. Writes use idempotency keys derived from location, target time, model version, and execution ID.

### 8.3 Dashboard read path

The dashboard is read-only. Its data-access interface returns the newest valid forecast and corresponding report, alerts, model version, and health status. It must not need broad write permissions to the Feature Store. If the selected service requires elevated credentials for reads, introduce a separately reviewed read-only view or export path before deployment.

## 9. Training, Registry, and Promotion

Daily training and eligible drift-triggered training share one training entry point and transformation code.

1. Load validated time-series features and targets by source and location.
2. Create chronological train, validation, and protected test partitions.
3. Fit the 24-hour-naive baseline.
4. Compare statistical, classical ML, and deep-learning families where appropriate for each target.
5. Evaluate regression, probability, category, and circular outputs with their specified metrics.
6. Record data coverage, split dates, model configuration, code and feature versions, fit duration, scores, and artifacts.
7. Apply target-specific, predeclared eligibility criteria against the naive baseline and active model.
8. Promote only an eligible candidate. Retain the prior model artifact and metadata for rollback.

One shared model set per output uses location identity and coordinates where EDA supports them. The final model family and feature set are empirical decisions; no model is assumed to win. Model evaluation must identify whether labels originate from measured stations, provider model output, or reanalysis.

## 10. Forecast Serving and Agent Workflow

### 10.1 Forecasting

The hourly forecast entry point reads the latest complete feature row for each location, loads the approved active model for each output, validates model and feature schema compatibility, and writes forecast records with origin, target time, value, unit, model version, source references, and execution ID.

Rain probability is constrained and calibrated separately from amount. Wind direction is scored using circular error. AQI stores standard and averaging metadata. A model mismatch or stale feature row blocks the new forecast and leaves the last successful result visibly stale.

### 10.2 LangGraph and supervisor

The supervisor is an orchestration node, not a fifth domain agent. It applies a versioned state schema and deterministic transitions:

- Hourly: Forecast Agent, Alert Agent, Drift Agent, then Weather Report Agent when a new alert exists.
- Daily: Weather Report Agent after daily training and current forecast status.
- Drift-triggered: start candidate training only after minimum samples, threshold, cooldown, and maximum-run-per-day checks pass.

The Forecast Agent reads features and active models and writes the Forecast Ledger. The Alert Agent applies deterministic rules. The Weather Report Agent uses verified structured inputs and an LLM only for wording. The Drift Agent compares live feature distributions with training references and mature forecast errors with validation performance. Delayed labels are respected; immature forecasts do not count as observed errors.

The supervisor records each node’s start/end time, status, input/output references, retry count, and error. Partial failures do not change unrelated completed ledger entries. LLM failure falls back to templates. Candidate training or promotion failure leaves the active model unchanged.

## 11. Dashboard and User Access

The Streamlit dashboard reads persisted public-safe records and has these logical pages:

1. Overview and system health.
2. Forecasts for each of the five locations.
3. Reports and alerts.
4. Agent activity and recent failures.
5. EDA and model explanation.
6. Drift events and retraining history.
7. Model and source lineage.

Forecast cards show target time, units, source context, model version, and last successful update. AQI is visibly labeled as a U.S. EPA-method estimate for Karachi, with the pollutant driver and applicable averaging context when available. The UI distinguishes missing, stale, unsupported, and zero values. It uses text and icons as well as color to communicate severity.

## 12. Automation and Deployment

### 12.1 GitHub Actions

Workflow YAML lives under .github/workflows on the default branch.

| Entry point | Work |
|---|---|
| Staggered hourly schedule | Ingest, validate, transform, forecast, alert, drift, and conditional report |
| Daily schedule | Train and evaluate candidates, gated promotion, and daily report |
| Drift condition | Run candidate training only after safeguards pass |
| Pull request | Lint, type checks, automated tests, and workflow validation |
| Manual dispatch | Authorized recovery, bounded backfill, and controlled maintenance |

GitHub schedules are UTC by default and can be delayed at busy times. Public-repository schedules can be disabled after 60 days without repository activity. Schedule away from minute zero, record the interval being processed, prevent overlapping writes, and support recovery of missing hours.

### 12.2 Deployment topology

GitHub-hosted runners execute short-lived jobs. Durable records, model artifacts, and checkpoints are written to selected external services; the runner filesystem is temporary. Streamlit Community Cloud hosts the public read-only dashboard, subject to its current resource and sleep behavior. Secrets remain in GitHub or Streamlit secret stores and are never committed.

The deployed app and its data read path shall be verified before the project is described as deployed. Until then, the architecture is proposed and the dashboard is not claimed to be live.

## 13. Security and Privacy

- The source repository and dashboard are public.
- API tokens and LLM credentials are stored only in secret stores and are restricted to jobs that need them.
- GitHub workflow permissions use the minimum required scope.
- Raw provider responses are validated and sanitized before display or logging.
- Logs contain IDs, timings, states, source references, and safe error detail; never secrets.
- No personal data is required by the product.
- Public data attribution, license, retention, and acceptable-use terms are recorded per provider.
- The dashboard uses read-only access to public-safe data.

## 14. Fault Tolerance and Recovery

| Failure | Required system response |
|---|---|
| Provider timeout or rate limit | Bounded retries, preserve last valid data, record source failure and age, show stale status |
| Malformed or incomplete payload | Quarantine affected rows, record validation failure, continue independent providers where safe |
| Missing interval | Recover the missing time window idempotently; never shift labels across the gap |
| Feature Store write failure | Mark run failed or partial, prevent downstream use of unwritten records, preserve run status |
| Model registry unavailable | Continue with verified active artifact only if local artifact checksum/version matches; do not promote |
| Training or evaluation failure | Keep active model and record candidate failure |
| LangGraph checkpoint failure | Stop or safely resume from last durable state; do not claim full workflow success |
| LLM timeout, rate limit, or invalid output | Use deterministic report/alert wording fallback; preserve numeric content |
| Dashboard data service unavailable | Show last successful update and stale/unavailable state |
| GitHub schedule delayed or disabled | Recover missing intervals on next run and surface workflow health |

## 15. Scalability, Monitoring, and Cost

The initial workload is five locations, about 219,000 weather rows across a five-year hourly backfill, and one shared model set per output. This is the planning envelope, not a measured storage estimate. Capacity estimates must include engineered columns, raw source records, artifacts, checkpoints, logs, and retention.

Operational monitoring tracks data age, row counts, missingness, source latency/errors, feature-store writes, forecast completion, active model version, training/promotion outcome, matured forecast error, drift status, agent failures, LLM fallback rate, and dashboard freshness.

The cost goal is zero recurring service spend using public/free plans where feasible. The design must verify current plan limits and avoid automatically enabling a paid tier. If a required service cannot meet scope within the approved cost goal, present options and impacts before changing architecture.

## 16. Open Decisions and Risks

| ID | Open decision or risk | Resolution gate |
|---|---|---|
| HLD-OD-001 | AQI averaging period and historical label availability at the five sites | Confirm provider fields, station method, and timestamp coverage before final backend schema |
| HLD-OD-002 | UV history is not established at hourly resolution for five years | Probe API fields and archive; select a valid source or document reduced depth |
| HLD-OD-003 | Hopsworks quotas and SDK write/registry workflow | Verify in a disposable project before implementation |
| HLD-OD-004 | Durable LangGraph checkpointer and dashboard read path | Select a supported persistent service without assuming runner-local storage |
| HLD-OD-005 | Training label and live feature source consistency | Compare products and define evaluation protocol before model selection |
| HLD-OD-006 | Five named points may resolve to shared grids or have no nearby station | Record returned cells/stations and disclose unsupported spatial differences |
| HLD-OD-007 | Provider tokens, licenses, attribution, and request limits | Review current terms before live ingestion or public deployment |
| HLD-OD-008 | Drift threshold and model-promotion metrics | Define using validation data and owner review before automatic retraining is enabled |

## 17. Requirement Traceability

| PRD/TRD requirements | HLD components or sections | Downstream artifact |
|---|---|---|
| PRD-FR-001 to 008; TRD-004 to 013 | Sections 6 to 8: adapters, time, data pipeline, and persistence | Backend Schema; LLD |
| PRD-FR-009 to 013; TRD-014 to 026 | Section 9: training, evaluation, registry, and promotion | Backend Schema; LLD |
| PRD-FR-014 to 018; TRD-027 to 029 | Section 10: graph, supervisor, agents, checkpointing | Backend Schema; LLD |
| PRD-FR-019, 023; TRD-030 to 032, 038 | Section 12: automation, schedules, security | LLD; workflow design |
| PRD-FR-020, 021; TRD-033, 037, 039 | Section 11: dashboard and user access | UI/UX Brief |
| PRD-FR-022; TRD-034 to 036 | Sections 13 to 15: logs, security, monitoring, and cost | Backend Schema; LLD; final report |

## 18. HLD Acceptance Criteria

1. Every major component has an owner, input, output, and failure behavior.
2. Data, training, forecast, agent, and deployment paths agree across the HLD and seven referenced diagrams.
3. The architecture preserves source lineage and prevents incompatible AQI values from being combined.
4. All scheduled-run persistence survives runner termination; ephemeral local files are not treated as production storage.
5. The four agents and deterministic supervisor have consistent ordering and typed shared-state responsibilities.
6. Drift-triggered training obeys minimum sample, cooldown, daily cap, and the same promotion gate as daily training.
7. Public deployment protects provider tokens and displays provenance, freshness, and stale/error states.
8. Every unresolved service or source capability appears in the open-decision list with a validation gate.
9. Backend Schema and UI/UX Brief can be prepared from this design without changing the approved system boundary.

## 19. References

All web references accessed 2026-12-11.

1. AgentWeather Project Brief, supplied by the project owner.
2. AgentWeather Master Project Prompt, supplied by the project owner.
3. Approved AgentWeather Product Requirements Document, PRD-001.
4. Approved AgentWeather Technical Requirements Document, TRD-001.
5. Open-Meteo, Historical Weather API: https://open-meteo.com/en/docs/historical-weather-api
6. Open-Meteo, Historical Forecast API: https://open-meteo.com/en/docs/historical-forecast-api
7. Open-Meteo, Air Quality API: https://open-meteo.com/en/docs/air-quality-api
8. World Air Quality Index, API: https://aqicn.org/api/
9. World Air Quality Index, Karachi map: https://aqicn.org/map/karachi/
10. U.S. EPA, AQI Breakpoints: https://aqs.epa.gov/aqsweb/documents/codetables/aqi_breakpoints.html
11. Hopsworks, Pricing: https://www.hopsworks.ai/pricing
12. Hopsworks, Feature Group guides: https://docs.hopsworks.ai/latest/user_guides/fs/feature_group/
13. LangChain, LangGraph persistence: https://docs.langchain.com/oss/python/langgraph/persistence
14. GitHub Docs, Workflow syntax: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax
15. GitHub Docs, Actions billing and usage: https://docs.github.com/en/actions/concepts/billing-and-usage
16. Streamlit Docs, Community Cloud: https://docs.streamlit.io/deploy/streamlit-community-cloud
17. Open-Meteo Terms: https://open-meteo.com/en/terms
18. OpenAQ API keys and terms: https://docs.openaq.org/using-the-api/api-key and https://docs.openaq.org/about/terms
19. U.S. EPA, Technical Assistance Document for the Reporting of Daily Air Quality, EPA-403/B-26-003 (May 2026): https://document.airnow.gov/technical-assistance-document-for-the-reporting-of-daily-air-quailty.pdf

## 20. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | AgentWeather Engineering Team | Initial HLD draft following TRD approval. |
| 1.0 | 2026-12-10 | AgentWeather Engineering Team | Approved by the project owner; baseline for Backend Schema and UI/UX Brief. |
| 1.1 | 2026-12-10 | AgentWeather Engineering Team | Refine weather and pollutant-source candidates to reflect verified provider terms and retention gates. |
| 1.2 | 2026-12-11 | AgentWeather Engineering Team | Update the AQI method reference to EPA's May 2026 guidance. |
