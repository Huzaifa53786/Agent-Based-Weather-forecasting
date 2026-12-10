# AgentWeather Decision Register

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | DR-001 |
| Version | 1.2 |
| Status | Approved |
| Date | 2026-12-11 |
| Prepared by | AgentWeather Engineering Team |

## Table of Contents

1. Purpose and Scope
2. Decisions
3. References
4. Revision History

## 1. Purpose and Scope

Record selected approaches, their context, alternatives, consequences, approval basis, and affected documents. Pending service choices remain in the Assumptions Register and audit gates rather than being represented as approved decisions.

## 2. Decisions

| ID | Decision / context | Alternatives considered | Selected approach and justification | Consequences | Approval status | Affected documents |
|---|---|---|---|---|---|---|
| D-01 | City and spatial scope | One city-center point; multiple Karachi areas; multiple cities | Karachi with five separated areas: Clifton Beach, Saddar, North Nazimabad, Malir/Jinnah Airport, and Kemari/Port. This follows the owner's selected multi-location scope. | Configure stable IDs and coordinates; retain actual grid/station mapping and disclose when sources collapse areas to one resolution cell. | Owner-approved | PRD, TRD, HLD, BSC, UI/UX, LLD |
| D-02 | Backfill depth | Two to three years; up to five years; unlimited archive | Attempt up to five years of hourly weather; use only maximum verified AQI and UV history. Report actual achieved coverage. | Backfill is bounded by provider history, source semantics, and quality; no promised completeness. | Owner-approved | PRD, TRD, HLD, BSC, LLD |
| D-03 | Model granularity | Separate models per location; shared model across locations; one multi-output model | One model set per output across all five locations, with location ID and coordinates where validated. | Long-format data adds rows rather than multiplying model sets; target-specific pipelines remain. | Owner-approved | PRD, TRD, HLD, BSC, LLD |
| D-04 | LangGraph topology | Four nodes only; add an LLM supervisor; add deterministic orchestration node | Four domain agents (Forecast, Alert, Weather Report, Drift) plus a deterministic supervisor node in one graph. The supervisor is not a fifth domain agent and makes no LLM decisions. | Five graph control/domain nodes; fixed hourly and daily routes; shared state and checkpointing required. | Owner-approved | PRD, TRD, HLD, BSC, UI/UX, LLD, agent diagrams |
| D-05 | Canonical horizon | 24-hour hourly trajectory; point forecast at +24h | One 24-hour-ahead point forecast per output; an hourly trajectory is outside the canonical scope. | UI and target schemas show origin and one target timestamp; no trajectory claim. | Approved in PRD | PRD, TRD, HLD, BSC, UI/UX, LLD |
| D-06 | AQI method | Provider AQI only; mix provider indices; calculate one declared standard | Track the current U.S. EPA AQI method and breakpoint version for project estimates in Karachi, preserving raw provider AQI and pollutants separately; label it as an estimate, not Pakistan's official regulatory AQI. The implementation reference is EPA's May 2026 Technical Assistance Document (EPA-403/B-26-003), with required inputs and windows verified before labels are enabled. | Complete hourly windows are the current conservative project policy; the May 2026 daily AQI document sets averaging periods but no general incomplete-hour minimum. Daily AQI and real-time NowCast remain distinct methods. | Approved in PRD; version basis recorded during implementation | PRD, TRD, HLD, BSC, UI/UX, LLD |
| D-07 | Drift-triggered retraining autonomy | Notify only; owner-triggered training; automatic training with safeguards | Qualified drift may start candidate training automatically after minimum samples, threshold, cooldown, active-run check, and daily cap; model promotion remains a separate quality gate. | No automatic promotion on drift alone; initial thresholds require chronological calibration. | Approved in PRD | PRD, TRD, HLD, BSC, LLD |
| D-08 | Repository and dashboard visibility | Private repository; public repository and dashboard | Public repository visibility is selected; credentials remain in secret stores and the dashboard uses a public-safe read path. | Least-privilege workflows and public-safe data contracts are required. | Approved in PRD | PRD, TRD, HLD, BSC, UI/UX, LLD |
| D-09 | Feature-count planning | Freeze all proposed features now; choose after EDA | Treat roughly 90 columns per location-time row as an estimate; finalize and version the exact feature manifest after EDA and before training. | The reference count breakdown does not add to 90; pruning and an explicit count are required. | Estimate approved; final manifest pending | TRD, HLD, BSC, LLD |
| D-10 | Automation baseline | External scheduler only; GitHub Actions baseline | GitHub Actions is the required baseline for hourly, daily, and safeguarded drift-triggered jobs. | Schedules must be offset, idempotent, recoverable, and observable; any replacement requires an approved architecture change. | Approved by project specification | PRD, TRD, HLD, BSC, LLD |
| D-11 | Initial language/tooling foundation | Python/uv recommendation; alternative dependency managers | Use Python 3.11 as the initial development and CI interpreter, uv for dependency resolution with a committed lockfile, and NumPy/pandas as initial tabular dependencies. | Python remains specified as 3.11+; CI must confirm all checks on 3.11 before treating the baseline as verified. Model, graph, and service packages are added in their implementation phases. | Selected under approved TRD recommendation; CI pending | TRD, LLD, pyproject.toml, uv.lock, CI workflow |

## 3. References

1. [Approved PRD](../requirements/PRD.md).
2. [Technical Requirements](../requirements/TRD.md).
3. [High-Level Design](../design/HLD.md).
4. [Backend Schema](../design/BACKEND_SCHEMA.md).
5. [UI/UX Brief](../design/UI_UX_BRIEF.md).
6. [Low-Level Design](../design/LLD.md).

## 4. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 1.0 | 2026-12-10 | AgentWeather Engineering Team | Initial Phase 5 decision register compiled from owner-approved scope and documents; review pending. |
| 1.1 | 2026-12-10 | AgentWeather Engineering Team | Pin D-06's current implementation reference to the EPA 2024 method update while retaining the pollutant/window verification gate. |
| 1.2 | 2026-12-11 | AgentWeather Engineering Team | Update D-06 to EPA's May 2026 guidance and clarify the project's complete-hour coverage policy. |
