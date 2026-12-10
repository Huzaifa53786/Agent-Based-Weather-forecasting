# UI/UX Brief

## AgentWeather: Multi-Metric Weather and Air Quality Forecasting

| Field | Value |
|---|---|
| Document ID | UXB-001 |
| Version | 1.0 |
| Status | Approved |
| Date | 2026-12-10 |
| Prepared by | AgentWeather Engineering Team |

## Table of Contents

1. Purpose and Design Goals
2. Audience and Personas
3. Experience Principles
4. Information Architecture
5. Global Layout and Visual System
6. Page and Component Specifications
7. Metric Visualization Rules
8. Interaction and Navigation
9. Responsive Behavior
10. Accessibility
11. UI States and Error Handling
12. Wireframe Descriptions
13. Data and API Mapping
14. Acceptance Criteria
15. References
16. Revision History

## 1. Purpose and Design Goals

This brief defines the dashboard’s audience, navigation, page layouts, visual treatment, accessibility, responsive behavior, data states, and acceptance criteria. It is based on the approved PRD, TRD, and HLD.

The dashboard is a read-only public interface for genuine, timestamped AgentWeather records. Users must understand which location a value describes, when the forecast applies, which data source/model produced it, whether it is stale, and what the value means.

## 2. Audience and Personas

| Persona | Primary task | Information need |
|---|---|---|
| Karachi resident | Check conditions for a selected area | Simple 24-hour forecast, local time, active hazards, freshness |
| Sensitive-group member or caregiver | Assess air-quality and weather risk | AQI method, category, source, pollutant driver, clear alert guidance |
| Outdoor worker or planner | Decide whether outdoor work needs attention | Heat, rain amount/probability, UV, wind, and audience-specific alert |
| Project reviewer | Review system quality and evidence | Model version, evaluation, EDA, data lineage, drift, failures, limitations |
| Maintainer | Check operational health | Last ingestion, training, forecast, agent status, source errors, retrain events |

## 3. Experience Principles

1. Put the selected location, forecast target time, and last update above the fold.
2. Present each value with its unit and a plain-language interpretation.
3. Keep observations, model forecasts, source quality, and system status visually distinct.
4. Use explicit labels for unavailable, stale, partial, modeled, and station-based data.
5. Treat AQI as the U.S. EPA-method estimate for Karachi and show its averaging context.
6. Never display an absent value as zero or hide a missing source.
7. Use color as a secondary cue; every status also has a label or icon.
8. Show a single 24-hour-ahead point forecast per output. Do not imply an hourly forecast trajectory.
9. Let the reviewer reach provenance and model details without overwhelming the public summary.

## 4. Information Architecture

Primary navigation:

1. **Overview**
2. **Forecasts**
3. **Weather Report**
4. **Alerts**
5. **Agent Activity**
6. **EDA and Explanations**
7. **Drift and Models**
8. **System Health**

The selected location control is global and offers Clifton Beach, Saddar, North Nazimabad, Malir/Jinnah Airport, and Kemari. A global status header shows data freshness and the most recent successful update. The selected location persists during navigation in the current browser session.

## 5. Global Layout and Visual System

### 5.1 Layout

- Desktop: centered content area with a 12-column grid; overview uses a wide forecast summary and a narrower status/alerts column.
- Tablet: two-column cards with chart controls grouped above content.
- Mobile: one-column cards, location selector at the top, charts with horizontal scrolling only when required, and alerts placed before detailed charts.
- Keep navigation labels visible on desktop and use a clearly labeled menu on narrow screens.

### 5.2 Typography and color

- Use a clean sans-serif stack with system fonts as fallbacks.
- Use dark slate text on a light neutral surface for primary reading.
- Use blue for weather information and teal for air-quality/source information.
- Use a consistent alert progression: green, yellow, orange, red, purple, and dark maroon for increasing severity, with text labels and icons.
- Ensure text and controls meet WCAG 2.1 AA contrast targets; do not encode category meaning through color alone.
- Use consistent card spacing, restrained borders, and clear heading hierarchy. Avoid decorative gradients behind data.

## 6. Page and Component Specifications

### 6.1 Overview

**Purpose:** Give an immediate, trustworthy summary for the selected location.

**Components:**

- Location selector and location name.
- Freshness banner with last successful run in Karachi local time and a UTC timestamp available in details.
- System health chip: healthy, degraded, or unavailable.
- Primary 24-hour forecast summary with target time.
- Metric cards for AQI, temperature, precipitation amount, rain probability, humidity, UV Index, wind speed, and wind direction.
- Active hazard banner with severity, audience, affected metric, and threshold/source reference.
- Latest grounded weather report.
- Compact agent status strip for Forecast, Alert, Weather Report, Drift, and Supervisor.
- Source-resolution note if multiple locations share a grid cell or if AQI station coverage is missing.

**Behavior:** Clicking a metric card opens Forecasts at that metric. Clicking an active alert opens the relevant alert detail. Stale values remain visible only with a persistent stale label.

### 6.2 Forecasts

**Purpose:** Inspect all forecast outputs and source context for one location.

**Components:**

- Global location selector.
- Target timestamp and forecast origin timestamp.
- Eight output cards with value, unit, model version, status, and source summary.
- Historical observation charts for context, clearly separated from the 24-hour forecast point.
- Data lineage panel with source/product, station or grid-cell coordinate, model version, and last update.
- Data-quality callout when a metric has partial history or missing source values.

The page shall not draw a connected line through future hourly points because the product scope is a single point forecast at t+24h. Historical charts may show measured or model-derived historical records only when their semantics are labeled.

### 6.3 Weather Report

**Purpose:** Present a readable daily summary grounded in forecast and alert records.

**Components:**

- Report date/time and locations covered.
- Short headline and summary.
- Sections for air quality, weather conditions, active alerts, and practical recommendations.
- Source forecast and alert references.
- Generation mode label: LLM-validated wording or deterministic template.
- Fallback label when the LLM was unavailable.

The report must not invent values, thresholds, source facts, or medical advice.

### 6.4 Alerts

**Purpose:** Make hazards and their basis clear.

**Components:**

- Active alert list with location, severity, metric, target time, and audience.
- Alert detail with numeric forecast, threshold, unit, rule ID, source citation, and explanation.
- Filters for location, severity, audience, and active/expired status.
- Explicit no-alert state when no rule is triggered.

### 6.5 Agent Activity

**Purpose:** Show what the system ran and whether it completed.

**Components:**

- Workflow timeline with run type and execution ID.
- Supervisor and four domain-agent status cards.
- Start/end times, duration, retry count, and result status.
- Recent safe error detail and fallback actions.
- Links to resulting forecast, alert, report, or drift event records.

### 6.6 EDA and Explanations

**Purpose:** Let reviewers inspect the data and model evidence.

**Components:**

- Metric and location selectors.
- Historical trend and distribution views.
- Missingness and data-quality summary.
- Model-family comparison against the naive baseline.
- Metric-specific evaluation scores with sample size and date range.
- Feature importance or compatible explanation view with method label and limitations.

The page shall distinguish exploratory findings from live forecasts and shall not imply that feature importance is causal.

### 6.7 Drift and Models

**Purpose:** Show data drift, forecast error, and training/promotion decisions.

**Components:**

- Data drift events with feature, score, threshold, window, sample count, and action.
- Model drift events with target, matured sample count, rolling error, validation comparison, and label delay.
- Retraining timeline with trigger, safeguard results, candidate metrics, promotion or rejection, and model version.
- Current active model and rollback version.
- Empty state when no drift or retraining event exists.

### 6.8 System Health

**Purpose:** Make operational reliability visible.

**Components:**

- Latest successful ingestion, forecast, training, and report times.
- Source-by-source availability and last fetch.
- Agent and workflow failures.
- Active model version and feature-schema version.
- LLM status and fallback rate.
- Storage/checkpoint status where available.
- Stale-data and degraded-service explanations.

## 7. Metric Visualization Rules

| Output | Primary display | Secondary context and constraints |
|---|---|---|
| U.S. EPA-method AQI estimate | Large index value and text category | State method, averaging period, driver pollutant, station/model source, and uncertainty/coverage status |
| Temperature | Celsius value with simple thermometer or compact scale | Label as air temperature; historical trend is separate from future point |
| Precipitation amount | Millimeter value for the one-hour interval ending at target | Keep amount separate from probability; zero and unavailable use different states |
| Rain probability | Percentage probability with labeled probability scale | Show calibration/status context where available; do not use as precipitation amount |
| Relative humidity | Percent value with compact bar | Enforce 0–100 display range; use percentage points in model metrics |
| UV Index | Index value with text exposure category if approved | Nighttime zero is valid; unavailable history/source is labeled |
| Wind speed | m/s value with compact magnitude scale | Non-negative; calm wind called out |
| Wind direction | Compass arrow and degree label | Use meteorological from-direction; calm/undefined direction has an explicit state |

For charts, axes show units and time zone. Hover details include exact timestamp and source semantics. Category colors are paired with words and icons.

## 8. Interaction and Navigation

- Location selection changes all location-scoped data and page headings.
- Date/time values display in Asia/Karachi; details may reveal UTC.
- Forecasts default to the newest valid target for the selected location.
- Filters preserve a visible count and provide a clear reset control.
- Charts provide keyboard-accessible summaries and text descriptions.
- Alert/source references open in a new tab with a descriptive label.
- Model comparison filters cannot silently remove the naive baseline.
- No action in the public dashboard triggers training, changes thresholds, or writes data.

## 9. Responsive Behavior

- At narrow widths, prioritize location, freshness, alerts, then metric values.
- Cards stack in a logical reading order; keep labels and units adjacent to values.
- Keep touch targets large enough for mobile use and controls spaced to avoid accidental selection.
- Tables may become stacked records with field labels on mobile.
- Charts may scroll horizontally but must retain a text/table alternative.
- Avoid layouts that require hover to reveal important context.

## 10. Accessibility

- Use semantic page headings and labeled controls.
- Support keyboard-only navigation and visible focus indicators.
- Provide screen-reader labels for charts, status icons, arrows, and alert severity.
- Meet WCAG 2.1 AA color contrast for text and controls.
- Pair color with text, icon, or pattern for alert and AQI categories.
- Do not use animation as the only signal; respect reduced-motion preferences.
- Ensure chart data can be read in a table or accessible summary.
- Use plain language and define AQI, model drift, and technical terms in context.

## 11. UI States and Error Handling

| State | Presentation |
|---|---|
| Loading | Skeleton cards or concise loading label; preserve location context |
| Empty | Explain that no record exists for this location/time and show last successful update |
| No alert | Positive neutral message: no configured threshold crossed for the selected forecast |
| Stale | Persistent banner with age of data and last successful target |
| Partial | Show valid metrics and label missing metrics individually |
| Source unavailable | Name the affected source and show whether another verified source supplied the value |
| Forecast failed | Show the last valid forecast only with stale/expired status; never replace it with zero |
| AQI unavailable | Explain missing pollutant/station or averaging coverage; retain source and method details |
| LLM fallback | Show the deterministic report/alert wording and indicate fallback mode |
| Drift history empty | State that no drift event has been recorded in the selected period |
| Model explanation unavailable | Give the reason and provide model metrics without fabricating feature importance |
| Deployment unavailable | Present a clear service-unavailable page without implying current data |

## 12. Wireframe Descriptions

### Overview desktop

Top row: brand/title, global location selector, freshness timestamp, and health indicator. Main area: wide forecast summary with target time and eight metric cards in a two-row grid. Side column: active alerts and latest report. Lower section: agent status strip and source-resolution note.

### Forecast detail

Header: location, origin, target time, model version. Main area: AQI and weather output cards with units and status. Lower area: labeled historical context charts, then expandable provenance and data-quality panel. No continuous future trajectory.

### Alert detail

Header: severity icon and text, location, metric, and target time. Main content: forecast value, threshold and unit, affected audience, plain-language explanation, source link, and originating model/rule identifiers.

### Reviewer workspace

Navigation exposes EDA, explanations, drift, agent activity, and system health. Each page begins with selected location/metric and data window; charts are paired with counts, status labels, and model/source metadata.

## 13. Data and API Mapping

| UI component | Backend contract |
|---|---|
| Location selector | Location configuration and allowed location IDs |
| Forecast cards | Forecast Ledger records and forecast response contract |
| AQI detail | Ledger AQI fields plus raw pollutant/station references |
| Alerts | Alert records and threshold source references |
| Weather report | Report record and referenced forecasts/alerts |
| Agent Activity | Agent/LLM/failure execution events and graph state summaries |
| EDA and model comparisons | Feature/target quality summaries and evaluation records |
| Drift and Models | Drift events, model metadata, registry promotion records |
| System Health | Workflow execution and source status records |

Every visible value must have a producer and source contract. If a required record is absent, render the corresponding explicit empty or unavailable state.

## 14. Acceptance Criteria

1. Users can select all five approved locations and see the selected location on every page.
2. Every forecast value includes unit, target time, freshness, model version, and source/status context.
3. The eight output values are visually distinct, including precipitation amount versus rain probability and wind speed versus direction.
4. AQI is labeled as a U.S. EPA-method estimate for Karachi and shows method/averaging context when available.
5. The dashboard presents one 24-hour-ahead point per output and does not imply an hourly forecast trajectory.
6. Alerts show severity, audience, metric, numeric basis, threshold source, and time.
7. Reports reference the data and alerts they summarize and indicate template fallback when used.
8. Agent, drift, training, and system health views display real persisted event data with empty/error states.
9. Stale, partial, unavailable, and zero values are distinguishable.
10. Charts have units, time zones, accessible summaries, and text alternatives.
11. Keyboard navigation, visible focus, contrast, labels, and mobile layouts meet the stated accessibility requirements.
12. Dashboard records are read-only and provider secrets are never exposed in the client.

## 15. References

1. Approved AgentWeather PRD-001.
2. Approved AgentWeather TRD-001.
3. Approved AgentWeather HLD-001.
4. Streamlit Community Cloud documentation: https://docs.streamlit.io/deploy/streamlit-community-cloud
5. World Air Quality Index Karachi map: https://aqicn.org/map/karachi/
6. U.S. EPA AQI breakpoints: https://aqs.epa.gov/aqsweb/documents/codetables/aqi_breakpoints.html
7. WCAG 2.1: https://www.w3.org/TR/WCAG21/

## 16. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | AgentWeather Engineering Team | Initial UI/UX brief draft for owner review. |
| 1.0 | 2026-12-10 | AgentWeather Engineering Team | Approved by the project owner; baseline for LLD and consistency audit. |
