"""Regenerate data and models, then export a reproducible route demonstration."""
import json

from forecast import ARTIFACTS, forecast, train
from routing import corridors, optimize
from recommendations import constrained, recommend

def main():
    results = train()
    for particle, metrics in results["targets"].items():
        print(f"{particle}: XGBoost MAE {metrics['xgboost']['mae']:.2f} ug/m3")
    routes = {strategy: optimize("North Hub", "South Hub", 1, "petrol", strategy)
              for strategy in ("fastest", "cleanest", "constrained", "balanced", "low_emission")}
    trip = ("North Hub", "South Hub", 1, "petrol", 40, 15)
    weights = dict(minutes=34, pm25_exposure=33, co2_kg=33)
    payload = {"constrained_trip": constrained(*trip), "recommendations": recommend(*trip, weights),
               "mode": "synthetic_demo", "forecast": forecast(24),
               "corridors": corridors(1, "petrol"), "optimization": routes}
    (ARTIFACTS / "demo_results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    for strategy, result in routes.items():
        route = result["route"]
        print(f"{strategy:13s} {route['minutes']:.2f} min | {route['pm25_exposure']:.2f} ug min/m3")

if __name__ == "__main__":
    main()
