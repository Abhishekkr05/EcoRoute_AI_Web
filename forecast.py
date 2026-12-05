"""Reproducible hourly simulation and recursive particulate forecasts."""
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBRegressor

ARTIFACTS = Path(__file__).parent / "artifacts"
TARGETS = ("pm25", "pm10")
LAGS = (1, 2, 3, 6, 12, 24)
WINDOWS = (3, 6, 12, 24)

def simulate(periods=17520):
    rng = np.random.default_rng(42)
    index = pd.date_range("2023-01-01", periods=periods, freq="h", tz="Asia/Kolkata")
    hour = index.hour.to_numpy()
    season = np.cos(2 * np.pi * (index.dayofyear.to_numpy() - 20) / 365.25)
    rush = np.exp(-((hour - 9) / 2) ** 2) + np.exp(-((hour - 19) / 2.5) ** 2)
    rush *= np.where(index.dayofweek < 5, 1, .72)
    temperature = 25 - 12 * season + 4 * np.cos(2 * np.pi * (hour - 15) / 24) + rng.normal(0, 2, periods)
    humidity = np.clip(68 - .9 * (temperature - 22) + rng.normal(0, 9, periods), 10, 100)
    wind = rng.gamma(3, 3, periods) + 1
    direction = rng.uniform(0, 360, periods)
    monsoon = np.isin(index.month, [7, 8, 9])
    rain = rng.gamma(1.6, 2, periods) * (rng.random(periods) < np.where(monsoon, .32, .04))
    boundary = np.maximum(150, 650 - 390 * season + 180 * np.cos(2 * np.pi * (hour - 14) / 24))
    background = (205 + 95 * season + 95 * rush) / (wind / 4 + 1) ** .65
    background *= np.maximum(.35, np.exp(-rain / 4))
    pm25 = np.empty(periods)
    previous = 110
    for i, level in enumerate(background):
        previous = max(3, .35 * previous + .65 * level + rng.normal(0, 8))
        pm25[i] = previous
    pm10 = np.maximum(pm25, 1.55 * pm25 + 21 + rng.normal(0, 13, periods))
    return pd.DataFrame(dict(pm25=pm25, pm10=pm10, temperature=temperature, humidity=humidity,
                             wind=wind, direction=direction, rain=rain, boundary=boundary), index=index)

def features(frame):
    index = frame.index
    columns = {}
    for name, values, period in (("hour", index.hour, 24), ("weekday", index.dayofweek, 7),
                                 ("year", index.dayofyear, 365.25)):
        angle = 2 * np.pi * values / period
        columns[f"{name}_sin"], columns[f"{name}_cos"] = np.sin(angle), np.cos(angle)
    for name in (*TARGETS, "temperature", "humidity", "wind"):
        for lag in LAGS:
            columns[f"{name}_lag{lag}"] = frame[name].shift(lag)
    for name in (*TARGETS, "temperature"):
        for window in WINDOWS:
            rolling = frame[name].shift(1).rolling(window)
            columns[f"{name}_mean{window}"] = rolling.mean()
            columns[f"{name}_std{window}"] = rolling.std()
    for name in ("temperature", "humidity", "wind", "direction", "rain", "boundary"):
        columns[name] = frame[name]
    columns["stagnation"] = (35 - frame.temperature).clip(lower=0) / (frame.wind + 1)
    columns["ventilation"] = frame.wind / 3.6 * frame.boundary
    columns["rain3"] = frame.rain.rolling(3).sum()
    columns["rain6"] = frame.rain.rolling(6).sum()
    angle = np.deg2rad(frame.direction)
    columns["wind_u"] = -frame.wind * np.sin(angle)
    columns["wind_v"] = -frame.wind * np.cos(angle)
    return pd.DataFrame(columns, index=index)

def metrics(actual, prediction):
    return dict(mae=mean_absolute_error(actual, prediction),
                rmse=root_mean_squared_error(actual, prediction),
                r2=r2_score(actual, prediction),
                mape_pct=float(np.mean(np.abs((actual - prediction) / actual)) * 100))

def estimator(**settings):
    return XGBRegressor(n_estimators=180, max_depth=5, learning_rate=.08,
                        tree_method="hist", n_jobs=2, random_state=42, **settings)

def train():
    ARTIFACTS.mkdir(exist_ok=True)
    frame = simulate()
    frame.index.name = "timestamp"
    frame.to_csv(ARTIFACTS / "synthetic_hourly.csv.gz", compression="gzip")
    matrix = features(frame).dropna()
    split = int(len(matrix) * .8)
    development, test = matrix.iloc[:split], matrix.iloc[split:]
    result = {"data": "synthetic", "scope": "one hour ahead with target-hour weather supplied",
              "features": len(matrix.columns), "training_hours": len(development),
              "test_hours": len(test), "targets": {}}
    for name in TARGETS:
        y = frame.loc[matrix.index, name]
        y_dev, y_test = y.iloc[:split], y.iloc[split:]
        cv = []
        for left, right in TimeSeriesSplit(n_splits=5).split(development):
            model = estimator()
            model.fit(development.iloc[left], y_dev.iloc[left])
            cv.append(mean_absolute_error(y_dev.iloc[right], model.predict(development.iloc[right])))
        holdout = int(split * .9)
        model = estimator(early_stopping_rounds=15)
        model.fit(development.iloc[:holdout], y_dev.iloc[:holdout],
                  eval_set=[(development.iloc[holdout:], y_dev.iloc[holdout:])], verbose=False)
        model.save_model(ARTIFACTS / f"xgboost_{name}.json")
        ridge = make_pipeline(StandardScaler(), Ridge(alpha=10)).fit(development, y_dev)
        predictions = {"persistence": test[f"{name}_lag1"], "moving_average_24h": test[f"{name}_mean24"],
                       "ridge": ridge.predict(test), "xgboost": model.predict(test)}
        result["targets"][name] = {key: metrics(y_test, pred) for key, pred in predictions.items()}
        result["targets"][name]["cv_mae"] = cv
    (ARTIFACTS / "evaluation_metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result

@lru_cache(maxsize=1)
def demo_history():
    return simulate()

@lru_cache(maxsize=2)
def load_model(target):
    model = XGBRegressor(n_jobs=2)
    model.load_model(ARTIFACTS / f"xgboost_{target}.json")
    return model

def particle_band(pm25):
    # Illustrative concentration bands for the synthetic demo, not a regulatory AQI.
    return next((label for limit, label in [(9, "Good"), (35.4, "Moderate"),
                 (55.4, "Unhealthy for sensitive groups"), (125.4, "Unhealthy"),
                 (225.4, "Very unhealthy")] if pm25 <= limit), "Hazardous")

@lru_cache(maxsize=24)
def forecast(hours):
    history = demo_history()
    weather = history.iloc[-24:].drop(columns=list(TARGETS)).copy()
    origin = history.index[-25]
    window = history.loc[:origin].tail(24).copy()
    results = []
    for timestamp, values in weather.iloc[:hours].iterrows():
        window.loc[timestamp] = values.reindex(window.columns)
        inputs = features(window).tail(1)
        for target in TARGETS:
            window.loc[timestamp, target] = max(0., float(load_model(target).predict(inputs)[0]))
        window.loc[timestamp, "pm10"] = max(window.loc[timestamp, "pm25"], window.loc[timestamp, "pm10"])
        row = window.loc[timestamp].to_dict()
        results.append(dict(hour=len(results) + 1, timestamp=timestamp.isoformat(),
                            particle_band=particle_band(row["pm25"]), **row))
        window = window.tail(24)
    return results
