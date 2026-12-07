from pathlib import Path
import tomllib

import joblib
import numpy as np
import pandas as pd
import tensorflow as tf
from sklearn.preprocessing import StandardScaler

# Reuse the exact leakage-safe window builder and feature order used by RF.
from train_random_forest import FEATURE_COLUMNS, make_windows


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "project.toml"
DATA_PATH = ROOT / "data" / "processed" / "karachi_hourly_features.csv"
METRICS_PATH = ROOT / "reports" / "lstm_validation_daily.csv"
MODEL_PATH = ROOT / "artifacts" / "weather_lstm.keras"
SCALER_PATH = ROOT / "artifacts" / "weather_lstm_scalers.joblib"


def wind_degrees(sin_values, cos_values):
    return (np.degrees(np.arctan2(sin_values, cos_values)) + 360) % 360


def add_regression_metric(rows, model_name, horizon, target, actual, predicted, circular=False):
    valid = np.isfinite(actual) & np.isfinite(predicted)
    actual = actual[valid]
    predicted = predicted[valid]

    mae = np.nan
    rmse = np.nan
    if len(actual):
        if circular:
            errors = (predicted - actual + 180) % 360 - 180
        else:
            errors = predicted - actual
        mae = float(np.mean(np.abs(errors)))
        rmse = float(np.sqrt(np.mean(errors**2)))

    rows.append(
        {
            "split": "validation",
            "model": model_name,
            "horizon_hours": horizon,
            "target": target,
            "n": len(actual),
            "mae": mae,
            "rmse": rmse,
            "brier_score": np.nan,
        }
    )


def add_brier_metric(rows, model_name, horizon, actual, probability):
    valid = np.isfinite(actual) & np.isfinite(probability)
    actual = actual[valid]
    probability = probability[valid]

    brier = float(np.mean((probability - actual) ** 2)) if len(actual) else np.nan
    rows.append(
        {
            "split": "validation",
            "model": model_name,
            "horizon_hours": horizon,
            "target": "rain_event_probability",
            "n": len(actual),
            "mae": np.nan,
            "rmse": np.nan,
            "brier_score": brier,
        }
    )


def main():
    with CONFIG_PATH.open("rb") as file:
        config = tomllib.load(file)

    modeling = config["modeling"]
    horizon = int(config["forecast"]["horizon_hours"])
    input_hours = int(modeling["input_window_hours"])
    train_stride = int(modeling["training_stride_hours"])
    evaluation_stride = int(modeling["evaluation_origin_stride_hours"])
    seed = int(modeling["random_seed"])
    rain_threshold = float(
        config["forecast"]["rain_probability_event_threshold_mm"]
    )

    np.random.seed(seed)
    tf.random.set_seed(seed)

    data = pd.read_csv(DATA_PATH)
    data["_timestamp"] = pd.to_datetime(
        data["timestamp_utc"], utc=True, errors="coerce"
    )
    data = (
        data.dropna(subset=["_timestamp"])
        .sort_values("_timestamp")
        .drop_duplicates("_timestamp")
        .reset_index(drop=True)
    )

    feature_values = data[FEATURE_COLUMNS].apply(
        pd.to_numeric, errors="coerce"
    ).to_numpy(dtype=np.float32)

    precipitation = pd.to_numeric(
        data["PRECTOTCORR"], errors="coerce"
    ).to_numpy(dtype=np.float32)
    event_values = np.where(
        np.isfinite(precipitation),
        (precipitation > rain_threshold).astype(np.float32),
        np.nan,
    )

    timestamps_ns = data["_timestamp"].astype("int64").to_numpy()
    train_end_ns = pd.Timestamp(modeling["train_end_utc"]).value

    train = make_windows(
        feature_values,
        event_values,
        timestamps_ns,
        input_hours,
        horizon,
        train_stride,
        end_ns=train_end_ns,
    )
    validation = make_windows(
        feature_values,
        event_values,
        timestamps_ns,
        input_hours,
        horizon,
        evaluation_stride,
        start_ns=pd.Timestamp(modeling["validation_start_utc"]).value,
        end_ns=pd.Timestamp(modeling["validation_end_utc"]).value,
    )

    if train is None or validation is None:
        raise ValueError("No complete training or validation windows were found.")

    print(f"Training windows: {len(train['X'])}")
    print(f"Validation windows: {len(validation['X'])}")
    print(
        f"Training origins every {train_stride}h; "
        f"validation origins every {evaluation_stride}h."
    )

    feature_count = len(FEATURE_COLUMNS)

    x_train = train["X"].reshape(-1, feature_count)
    x_validation = validation["X"].reshape(-1, feature_count)

    input_scaler = StandardScaler()
    input_scaler.fit(x_train)
    x_train = input_scaler.transform(x_train).reshape(
        -1, input_hours, feature_count
    ).astype(np.float32)
    x_validation = input_scaler.transform(x_validation).reshape(
        -1, input_hours, feature_count
    ).astype(np.float32)

    y_train = train["Y"].reshape(-1, feature_count)
    y_validation = validation["Y"].reshape(-1, feature_count)

    target_scaler = StandardScaler()
    target_scaler.fit(y_train)
    y_train = target_scaler.transform(y_train).reshape(
        -1, horizon, feature_count
    ).astype(np.float32)
    y_validation = target_scaler.transform(y_validation).reshape(
        -1, horizon, feature_count
    ).astype(np.float32)

    inputs = tf.keras.Input(
        shape=(input_hours, feature_count),
        name="weather_history",
    )
    shared = tf.keras.layers.LSTM(48, dropout=0.1)(inputs)
    shared = tf.keras.layers.Dense(64, activation="relu")(shared)

    weather_flat = tf.keras.layers.Dense(
        horizon * feature_count,
        name="weather_flat",
    )(shared)
    weather_output = tf.keras.layers.Reshape(
        (horizon, feature_count),
        name="weather",
    )(weather_flat)

    rain_output = tf.keras.layers.Dense(
        horizon,
        activation="sigmoid",
        name="rain_probability",
    )(shared)

    model = tf.keras.Model(
        inputs=inputs,
        outputs=[weather_output, rain_output],
    )
    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=0.001),
        loss=["mse", "binary_crossentropy"],
        loss_weights=[1.0, 0.2],
    )

    early_stopping = tf.keras.callbacks.EarlyStopping(
        monitor="val_loss",
        patience=5,
        restore_best_weights=True,
    )

    history = model.fit(
        x_train,
        [
            y_train,
            train["events"].astype(np.float32),
        ],
        validation_data=(
            x_validation,
            [
                y_validation,
                validation["events"].astype(np.float32),
            ],
        ),
        epochs=30,
        batch_size=64,
        shuffle=False,
        callbacks=[early_stopping],
        verbose=1,
    )

    predicted_weather_scaled, predicted_rain = model.predict(
        x_validation,
        verbose=0,
    )
    predicted_weather = target_scaler.inverse_transform(
        predicted_weather_scaled.reshape(-1, feature_count)
    ).reshape(-1, horizon, feature_count)

    # Apply basic physical limits before scoring.
    predicted_weather[:, :, FEATURE_COLUMNS.index("RH2M")] = np.clip(
        predicted_weather[:, :, FEATURE_COLUMNS.index("RH2M")], 0, 100
    )
    for name in ("WS10M", "PRECTOTCORR"):
        idx = FEATURE_COLUMNS.index(name)
        predicted_weather[:, :, idx] = np.maximum(
            predicted_weather[:, :, idx], 0
        )
    predicted_rain = np.clip(predicted_rain, 0, 1)

    actual = validation["Y"]
    persistence = np.repeat(
        validation["last_features"][:, None, :],
        horizon,
        axis=1,
    )
    persistence_rain = np.repeat(
        validation["last_events"][:, None],
        horizon,
        axis=1,
    )

    rows = []
    weather_targets = modeling["weather_targets"]

    for horizon_index in range(horizon):
        forecast_hour = horizon_index + 1

        for target in weather_targets:
            if target == "WD10M":
                actual_direction = wind_degrees(
                    actual[:, horizon_index, FEATURE_COLUMNS.index("WD10M_sin")],
                    actual[:, horizon_index, FEATURE_COLUMNS.index("WD10M_cos")],
                )
                lstm_direction = wind_degrees(
                    predicted_weather[
                        :, horizon_index, FEATURE_COLUMNS.index("WD10M_sin")
                    ],
                    predicted_weather[
                        :, horizon_index, FEATURE_COLUMNS.index("WD10M_cos")
                    ],
                )
                persistence_direction = wind_degrees(
                    persistence[
                        :, horizon_index, FEATURE_COLUMNS.index("WD10M_sin")
                    ],
                    persistence[
                        :, horizon_index, FEATURE_COLUMNS.index("WD10M_cos")
                    ],
                )

                add_regression_metric(
                    rows, "lstm", forecast_hour, target,
                    actual_direction, lstm_direction, circular=True
                )
                add_regression_metric(
                    rows, "persistence", forecast_hour, target,
                    actual_direction, persistence_direction, circular=True
                )
            else:
                idx = FEATURE_COLUMNS.index(target)
                actual_values = actual[:, horizon_index, idx]

                add_regression_metric(
                    rows, "lstm", forecast_hour, target,
                    actual_values, predicted_weather[:, horizon_index, idx]
                )
                add_regression_metric(
                    rows, "persistence", forecast_hour, target,
                    actual_values, persistence[:, horizon_index, idx]
                )

        add_brier_metric(
            rows,
            "lstm",
            forecast_hour,
            validation["events"][:, horizon_index],
            predicted_rain[:, horizon_index],
        )
        add_brier_metric(
            rows,
            "persistence",
            forecast_hour,
            validation["events"][:, horizon_index],
            persistence_rain[:, horizon_index],
        )

    metrics = pd.DataFrame(rows)
    METRICS_PATH.parent.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(METRICS_PATH, index=False)

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    model.save(MODEL_PATH)
    joblib.dump(
        {
            "input_scaler": input_scaler,
            "target_scaler": target_scaler,
            "feature_columns": FEATURE_COLUMNS,
            "input_window_hours": input_hours,
            "horizon_hours": horizon,
            "rain_threshold_mm": rain_threshold,
        },
        SCALER_PATH,
    )

    print(f"Stopped after {len(history.history['loss'])} epochs.")
    print(f"Saved model to: {MODEL_PATH}")
    print(f"Saved scalers to: {SCALER_PATH}")
    print(f"Saved validation metrics to: {METRICS_PATH}")
    print("Showing matched persistence and LSTM scores at horizons 1 and 24.")

    shown = metrics[metrics["horizon_hours"].isin([1, horizon])]
    print(shown.to_string(index=False, float_format=lambda value: f"{value:.3f}"))


if __name__ == "__main__":
    main()