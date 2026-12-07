from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RF_PATH = ROOT / "reports" / "random_forest_final_metrics.csv"
SARIMAX_PATH = ROOT / "reports" / "sarimax_selected_test.csv"
OUTPUT_PATH = ROOT / "reports" / "final_selected_test_metrics.csv"

WEATHER_TARGETS = [
    "T2M",
    "RH2M",
    "WS10M",
    "WD10M",
    "PRECTOTCORR",
    "PS",
]


def selected_model(target, horizon):
    # Frozen from validation results in reports/model_selection.md.
    if target == "T2M":
        return "sarimax" if horizon < 24 else "persistence"
    if target == "RH2M":
        return "sarimax" if 1 < horizon < 24 else "persistence"
    if target == "PS":
        return "persistence"
    if horizon == 1:
        return "persistence"
    return "random_forest"


def main():
    rf = pd.read_csv(RF_PATH)
    rf = rf[rf["split"] == "test"].copy()

    sarimax = pd.read_csv(SARIMAX_PATH)
    sarimax = sarimax[sarimax["split"] == "test"].copy()

    selected_rows = []
    all_targets = WEATHER_TARGETS + ["rain_event_probability"]

    for target in all_targets:
        for horizon in range(1, 25):
            model_name = selected_model(target, horizon)
            source = sarimax if model_name == "sarimax" else rf

            match = source[
                (source["target"] == target)
                & (source["horizon_hours"] == horizon)
                & (source["model"] == model_name)
            ]

            if len(match) != 1:
                raise ValueError(
                    f"Expected one test row for {target}, hour {horizon}, "
                    f"model {model_name}; found {len(match)}."
                )

            row = match.iloc[0]
            selected_rows.append(
                {
                    "split": "test",
                    "selected_model": model_name,
                    "target": target,
                    "horizon_hours": horizon,
                    "n": int(row["n"]),
                    "mae": row["mae"],
                    "rmse": row["rmse"],
                    "brier_score": row.get("brier_score", float("nan")),
                }
            )

    selected = pd.DataFrame(selected_rows)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    selected.to_csv(OUTPUT_PATH, index=False)

    print(f"Saved selected-model test metrics to: {OUTPUT_PATH}")
    print("Selected models at required horizons 1 and 24:")
    required = selected[selected["horizon_hours"].isin([1, 24])]
    print(required.to_string(index=False, float_format=lambda value: f"{value:.3f}"))

    summary_rows = []
    for target in all_targets:
        subset = selected[selected["target"] == target]
        if target == "rain_event_probability":
            score = (subset["brier_score"] * subset["n"]).sum() / subset["n"].sum()
            summary_rows.append(
                {"target": target, "pooled_test_score": score, "metric": "Brier"}
            )
        else:
            score = (subset["mae"] * subset["n"]).sum() / subset["n"].sum()
            summary_rows.append(
                {"target": target, "pooled_test_score": score, "metric": "MAE"}
            )

    print("Pooled selected-model test scores across horizons:")
    print(
        pd.DataFrame(summary_rows).to_string(
            index=False,
            float_format=lambda value: f"{value:.3f}",
        )
    )


if __name__ == "__main__":
    main()