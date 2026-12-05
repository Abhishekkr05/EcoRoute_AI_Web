"""EcoRoute demo API. Open /docs for the interactive controls."""
import json
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

import live_routing
import recommendations

import routing
from forecast import ARTIFACTS, TARGETS, forecast

api = FastAPI(title="EcoRoute AI", description="Delhi NCR live road routing and capstone demonstrations.")
P = "/api/v1"
Hour = Annotated[int, Query(ge=1, le=24)]
Vehicle = Literal["petrol", "diesel", "hybrid", "motorcycle", "ev"]
Strategy = Literal["fastest", "cleanest", "constrained", "balanced", "low_emission"]

class Horizon(BaseModel):
    hours: int = Field(24, ge=1, le=24)

class RouteRequest(BaseModel):
    origin: str = "North Hub"
    destination: str = "South Hub"
    hour: int = Field(1, ge=1, le=24)
    vehicle: Vehicle = "petrol"
    strategy: Strategy = "constrained"
    alpha: float = Field(.5, ge=0, le=1)
    beta: float = Field(.4, ge=0, le=3)

class Point(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)

    def coordinate(self):
        return self.latitude, self.longitude

class CustomRoute(BaseModel):
    waypoints: list[Point] = Field(min_length=2, max_length=100)
    road: Literal["highway", "greenway", "arterial", "residential"] = "residential"
    hour: int = Field(1, ge=1, le=24)
    vehicle: Vehicle = "petrol"
    segment_distances_km: list[Annotated[float, Field(gt=0, allow_inf_nan=False)]] | None = None

def check_nodes(origin, destination):
    if origin not in routing.NODES or destination not in routing.NODES:
        raise HTTPException(404, "Unknown route node. See /api/v1/optimize/nodes.")
    if origin == destination:
        raise HTTPException(422, "Origin and destination must differ.")

def check_models():
    if any(not (ARTIFACTS / f"xgboost_{name}.json").exists() for name in TARGETS):
        raise HTTPException(503, "Model files are missing. Run python run_pipeline.py first.")

@api.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/site/")

@api.get("/health", tags=["System"])
def health():
    check_models()
    return {"status": "ok", "mode": "synthetic_demo"}

@api.post(P + "/forecast/air-quality", tags=["01 Forecasting"])
def air_quality(request: Horizon, station: str | None = None):
    check_models()
    predictions = forecast(request.hours)
    if station:
        if station not in routing.STATION_FACTORS:
            raise HTTPException(404, "Unknown monitoring station.")
        predictions = [{**row, **routing.local_reading(row, station)} for row in predictions]
    return {"mode": "synthetic_demo", "station": station, "forecast": predictions}

@api.get(P + "/forecast/monitoring-stations", tags=["01 Forecasting"])
def monitoring_stations(hour: Hour = 1):
    check_models()
    return {"mode": "synthetic_demo", "stations": routing.stations(hour)}

@api.get(P + "/model/metrics", tags=["01 Forecasting"])
def model_metrics():
    path = ARTIFACTS / "evaluation_metrics.json"
    if not path.exists():
        raise HTTPException(503, "Run python run_pipeline.py to generate metrics.")
    return json.loads(path.read_text(encoding="utf-8"))

@api.get(P + "/routes/compare-corridors", tags=["02 Data integration"])
def compare_corridors(hour: Hour = 1, vehicle: Vehicle = "petrol"):
    check_models()
    routes = routing.corridors(hour, vehicle)
    return {"mode": "synthetic_demo", "corridors": routes, "recommendations": {
        "fastest": min(routes, key=lambda name: routes[name]["minutes"]),
        "cleanest": min(routes, key=lambda name: routes[name]["pm25_exposure"]),
        "low_emission": min(routes, key=lambda name: (routes[name]["co2_kg"], routes[name]["minutes"])),
        "balanced": routing.optimize("North Hub", "South Hub", hour, vehicle, "balanced")["route"]["path"],
    }}

@api.post(P + "/routes/evaluate-custom", tags=["02 Data integration"])
def evaluate_custom(request: CustomRoute):
    check_models()
    points = [p.coordinate() for p in request.waypoints]
    pairs = list(zip(points, points[1:]))
    distances = request.segment_distances_km
    if distances is not None and len(distances) != len(pairs):
        raise HTTPException(422, "Provide one distance per waypoint pair.")
    if any(routing.haversine(a, b) < 1e-8 for a, b in pairs):
        raise HTTPException(422, "Consecutive waypoints must differ.")
    if any(min(routing.haversine(p, station) for station in routing.NODES.values()) > 12
           for p in points):
        raise HTTPException(422, "Waypoints must be near the synthetic road network (within 12 km).")
    readings = routing.stations(request.hour)
    segments = [routing.segment(a, b, request.road, request.hour, request.vehicle,
                                readings, None if distances is None else distances[i])
                for i, (a, b) in enumerate(pairs)]
    return {"mode": "synthetic_demo", "route": routing.summarize(points, segments)}

@api.get(P + "/optimize/nodes", tags=["03 Route optimization"])
def nodes():
    return routing.NODES

@api.get(P + "/optimize/network-graph", tags=["03 Route optimization"])
def network_graph(hour: Hour = 1, vehicle: Vehicle = "petrol"):
    check_models()
    return {"mode": "synthetic_demo", "nodes": routing.NODES,
            "edges": [dict(origin=a, destination=b, **edge)
                      for (a, b), edge in routing.graph(hour, vehicle).items()]}

@api.post(P + "/optimize/route", tags=["03 Route optimization"])
def optimize_route(request: RouteRequest):
    check_nodes(request.origin, request.destination)
    check_models()
    return {"mode": "synthetic_demo", **routing.optimize(**request.model_dump())}

@api.get(P + "/optimize/pareto-frontier", tags=["03 Route optimization"])
def pareto_frontier(origin: str = "North Hub", destination: str = "South Hub",
                    hour: Hour = 1, vehicle: Vehicle = "petrol"):
    check_nodes(origin, destination)
    check_models()
    options = routing.frontier(origin, destination, routing.graph(hour, vehicle))
    if len(options) <= 2:
        knee = None
    else:
        # Compare normalized vertical distance below the line joining the extremes.
        t_min, t_max = options[0]["minutes"], options[-1]["minutes"]
        e_max, e_min = options[0]["pm25_exposure"], options[-1]["pm25_exposure"]
        knee = max(options[1:-1], key=lambda route: 1 - (route["minutes"] - t_min) / (t_max - t_min)
                   - (route["pm25_exposure"] - e_min) / (e_max - e_min))
    return {"mode": "synthetic_demo", "routes": options, "knee": knee}

# The website and its API share one local server.
class TripLimits(BaseModel):
    origin: str = "North Hub"
    destination: str = "South Hub"
    hour: int = Field(1, ge=1, le=24)
    vehicle: Vehicle = "petrol"
    time_detour_pct: float = Field(40, ge=0, le=300)
    distance_detour_pct: float = Field(15, ge=0, le=300)

class Priorities(BaseModel):
    minutes: float = Field(34, ge=0, le=100)
    pm25_exposure: float = Field(33, ge=0, le=100)
    co2_kg: float = Field(33, ge=0, le=100)

    @model_validator(mode="after")
    def nonzero(self):
        if not sum(self.model_dump().values()):
            raise ValueError("Set at least one positive priority.")
        return self

class RecommendationRequest(TripLimits):
    weights: Priorities = Field(default_factory=Priorities)

@api.post(P + "/optimize/constrained", tags=["03 Route optimization"])
def constrained_trip(request: TripLimits):
    check_nodes(request.origin, request.destination)
    check_models()
    return {"mode": "synthetic_demo", **recommendations.constrained(**request.model_dump())}

@api.post(P + "/recommendations", tags=["04 Recommendations"])
def recommendation_trip(request: RecommendationRequest):
    check_nodes(request.origin, request.destination)
    check_models()
    return {"mode": "synthetic_demo", **recommendations.recommend(**request.model_dump())}

@api.post(P + "/live/routes", tags=["Delhi NCR live routing"])
async def live_trip(request: live_routing.LiveTrip):
    try:
        return await live_routing.plan_trip(request)
    except live_routing.NoRoadRoute as exc:
        raise HTTPException(404, str(exc)) from exc
    except live_routing.FeedUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


api.mount("/site", StaticFiles(directory=Path(__file__).parent / "web", html=True), name="website")
