# Validation model selection — Karachi

## Evaluation setup

- City and location: Karachi, Pakistan.
- Weather history: NASA POWER hourly data.
- Air-quality scope: OpenAQ Urban Unit Karachi station; PM2.5 results are station-level.
- Input window: 48 hours.
- Forecast horizon: 24 hours.
- Validation period: 2026-01-01 through 2026-06-30 UTC.
- Forecast origins: one per day; 181 validation windows.
- Primary weather metric: pooled MAE across the 24 horizons.
- Rain-event metric: pooled Brier score; lower is better.
- PM2.5 gaps are preserved and are not interpolated.

## Pooled validation results

| Target | Persistence MAE | Random Forest MAE | SARIMAX MAE | LSTM MAE | Selected for hours 2–23 |
|---|---:|---:|---:|---:|---|
| T2M | 3.335 | 1.199 | 0.749 | 0.944 | SARIMAX |
| RH2M | 18.158 | 7.184 | 6.668 | 7.118 | SARIMAX |
| WS10M | 1.166 | 0.864 | 1.011 | 0.899 | Random Forest |
| WD10M | 29.224 | 20.219 | 23.765 | 20.657 | Random Forest |
| PRECTOTCORR | 0.121 | 0.061 | 0.098 | 0.062 | Random Forest |
| PS | 0.134 | 0.134 | Not selected; fit did not converge | 0.148 | Persistence |

Pooled rain-event Brier scores:

| Model | Brier score |
|---|---:|
| Persistence | 0.02924 |
| Random Forest | 0.01812 |
| SARIMAX | 0.02025 |
| LSTM | 0.02233 |

## Forecast routing

- At hour 1: SARIMAX for T2M; persistence for RH2M, WS10M, WD10M, PRECTOTCORR, PS, and rain-event probability.
- At hours 2–23: use the selected model in the pooled validation table above.
- At hour 24: persistence for T2M, RH2M, and PS; Random Forest for WS10M, WD10M, PRECTOTCORR, and rain-event probability.

## Limits

- The SARIMAX PS fit did not converge; its PS scores are excluded from model selection.
- NASA POWER data has an availability delay; live forecasts must display the timestamp of the newest weather input.
- OpenAQ coverage is sparse and station-specific; do not present it as citywide air quality.
- An early Random Forest run printed test scores before the daily evaluation schedule was established. The final test scores are descriptive and should not be used to tune this routing.