"""Route alternatives scored with an hourly, regional PM2.5 forecast."""
import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import ceil, isfinite
from os import getenv
from statistics import median
from typing import Literal

import httpx
from pydantic import BaseModel, Field, model_validator

from recommendations import recommend_candidates
from routing import VEHICLES, haversine

AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
TOMTOM_URL = "https://api.tomtom.com/routing/1/calculateRoute"
OSRM_URL = "https://router.project-osrm.org"
# Approximate coverage envelope for Delhi and surrounding NCR districts.
SOUTH, WEST, NORTH, EAST = 27.0, 75.7, 30.4, 79.1
GRID_STEP = 0.25


class Endpoint(BaseModel):
    latitude: float = Field(ge=SOUTH, le=NORTH)
    longitude: float = Field(ge=WEST, le=EAST)

    def pair(self):
        return self.latitude, self.longitude


class LiveTrip(BaseModel):
    origin: Endpoint
    destination: Endpoint
    vehicle: Literal["petrol", "diesel", "hybrid", "motorcycle", "ev"] = "petrol"
    time_detour_pct: float = Field(40, ge=0, le=300)
    distance_detour_pct: float = Field(15, ge=0, le=300)

    @model_validator(mode="after")
    def validate_trip(self):
        if haversine(self.origin.pair(), self.destination.pair()) < 0.05:
            raise ValueError("Start and destination must be at least 50 metres apart.")
        return self


class FeedUnavailable(Exception):
    """An upstream service could not supply data for the requested trip."""


class NoRoadRoute(Exception):
    """The road provider returned no route for these coordinates."""


@dataclass(frozen=True)
class RoadRoute:
    points: tuple[tuple[float, float], ...]
    distance_km: float
    minutes: float
    traffic_delay_minutes: float | None = None


async def json_feed(client, url, params, source, *, no_route_codes=()):
    try:
        response = await client.get(url, params=params)
        if response.is_success or (no_route_codes and response.status_code in (400, 404)):
            payload = response.json()
            if isinstance(payload, dict) and (
                payload.get("code") in no_route_codes
                or payload.get("detailedError", {}).get("code") in no_route_codes
            ):
                raise NoRoadRoute(f"{source} could not find a road route between these points.")
        response.raise_for_status()
        return payload
    except (httpx.HTTPError, ValueError, AttributeError):
        # Upstream URLs may include an API key. Return only the provider name.
        raise FeedUnavailable(f"{source} is temporarily unavailable. Try again shortly.") from None


async def road_routes(client, trip):
    start, end = trip.origin.pair(), trip.destination.pair()
    key = getenv("TOMTOM_API_KEY", "").strip()
    provider = "TomTom" if key else "OSRM"
    try:
        if key:
            locations = ":".join(f"{lat},{lon}" for lat, lon in (start, end))
            payload = await json_feed(client, f"{TOMTOM_URL}/{locations}/json", {
                "key": key, "traffic": "true", "routeType": "fastest", "maxAlternatives": 3,
                "alternativeType": "anyRoute", "routeRepresentation": "polyline",
                "travelMode": "motorcycle" if trip.vehicle == "motorcycle" else "car",
            }, provider, no_route_codes=("NO_ROUTE_FOUND", "MAP_MATCHING_FAILURE"))
            routes = [
                RoadRoute(
                    tuple((p["latitude"], p["longitude"]) for p in route["legs"][0]["points"]),
                    route["summary"]["lengthInMeters"] / 1000,
                    route["summary"]["travelTimeInSeconds"] / 60,
                    route["summary"]["trafficDelayInSeconds"] / 60,
                )
                for route in payload["routes"]
            ]
        else:
            locations = ";".join(f"{lon},{lat}" for lat, lon in (start, end))
            base = getenv("ECOROUTE_OSRM_URL", OSRM_URL).rstrip("/")
            payload = await json_feed(client, f"{base}/route/v1/driving/{locations}", {
                "alternatives": 3, "geometries": "geojson", "overview": "full",
            }, provider, no_route_codes=("NoRoute", "NoSegment"))
            routes = [
                RoadRoute(tuple((lat, lon) for lon, lat in route["geometry"]["coordinates"]),
                          route["distance"] / 1000, route["duration"] / 60)
                for route in payload["routes"]
            ]
        if not routes:
            raise NoRoadRoute(f"{provider} returned no road alternatives for these points.")
        for route in routes:
            if (len(route.points) < 2 or not valid(route.minutes, 1 / 60)
                    or not valid(route.distance_km, 0.001)
                    or any(not isfinite(lat) or not isfinite(lon) for lat, lon in route.points)):
                raise ValueError("Invalid route summary or geometry")
    except (KeyError, IndexError, TypeError, ValueError):
        raise FeedUnavailable(f"{provider} returned an invalid route response.") from None
    return provider, routes


def route_samples(route, departure):
    """Assign portions of the provider's ETA to hourly points along the route."""
    links = [(a, b, haversine(a, b)) for a, b in zip(route.points, route.points[1:])]
    length = sum(km for _, _, km in links)
    if not length:
        raise FeedUnavailable("The road provider returned a route without usable geometry.")
    elapsed = 0.0
    for start, end, km in links:
        if not km:
            continue
        pieces = ceil(km)
        minutes = route.minutes * km / (length * pieces)
        for index in range(pieces):
            fraction = (index + 0.5) / pieces
            lat, lon = (a + (b - a) * fraction for a, b in zip(start, end))
            cell = tuple(round(value / GRID_STEP) * GRID_STEP for value in (lat, lon))
            at = departure + timedelta(minutes=elapsed + minutes / 2)
            yield cell, at.replace(minute=0, second=0, microsecond=0), minutes
            elapsed += minutes


async def hourly_grid(client, url, cells, fields, extra, source):
    lat, lon = zip(*cells)
    params = {
        "latitude": ",".join(map(str, lat)), "longitude": ",".join(map(str, lon)),
        "hourly": ",".join(fields), "timezone": "GMT", "cell_selection": "nearest",
        "past_hours": 24, "forecast_hours": 24, **extra,
    }
    payload = await json_feed(client, url, params, source)
    records = payload if isinstance(payload, list) else [payload]
    try:
        if len(records) != len(cells):
            raise ValueError("Unexpected number of forecast cells")
        return {
            cell: {
                datetime.fromisoformat(at).replace(tzinfo=UTC): values
                for at, *values in zip(series["time"], *(series[key] for key in fields), strict=True)
            }
            for cell, record in zip(cells, records)
            for series in [record["hourly"]]
        }
    except (KeyError, TypeError, ValueError):
        raise FeedUnavailable(f"{source} returned an invalid hourly forecast.") from None


def valid(value, minimum=0):
    return isinstance(value, (int, float)) and isfinite(value) and value >= minimum


def column_proxy(aod, height):
    """Use a 100 m floor to limit sensitivity to very shallow model layers."""
    if valid(aod, 0.02) and valid(height, 1):
        return aod / max(height, 100)
    return None


def blended_forecast(air, weather, departure):
    """Anchor the AOD/PBL proxy to past CAMS PM2.5 and expose its availability."""
    past = []
    departure_hour = departure.replace(minute=0, second=0, microsecond=0)
    for at, (pm25, _, aod) in air.items():
        if departure_hour - timedelta(hours=24) <= at < departure_hour:
            proxy = column_proxy(aod, weather.get(at, (None,))[0])
            if valid(pm25, 1) and proxy is not None:
                past.append(pm25 / proxy)
    scale = median(past) if len(past) >= 6 else None

    result = {}
    for at, (pm25, pm10, aod) in air.items():
        height = weather.get(at, (None,))[0]
        if not valid(pm25) or not valid(pm10):
            continue
        proxy = column_proxy(aod, height)
        adjusted = scale is not None and proxy is not None and pm25 > 0
        estimate = pm25
        if adjusted:
            # Limit adjustment to ±12.5% of the uncorrected CAMS forecast.
            estimate = 0.75 * pm25 + 0.25 * min(1.5 * pm25, max(0.5 * pm25, scale * proxy))
        result[at] = estimate, pm25, pm10, aod if valid(aod) else None, height if valid(height, 1) else None, adjusted
    return result


def score_route(route_id, route, samples, forecasts, vehicle):
    exposure = baseline = coarse = aod_sum = aod_minutes = pbl_sum = pbl_minutes = adjusted_minutes = 0.0
    for cell, at, minutes in samples:
        row = forecasts[cell].get(at)
        if row is None:
            raise FeedUnavailable("CAMS particulate forecasts do not cover all candidate routes and hours.")
        pm25, raw_pm25, pm10, aod, pbl, adjusted = row
        exposure += pm25 * minutes
        baseline += raw_pm25 * minutes
        coarse += pm10 * minutes
        if aod is not None:
            aod_sum += aod * minutes
            aod_minutes += minutes
        if pbl is not None:
            pbl_sum += pbl * minutes
            pbl_minutes += minutes
        if adjusted:
            adjusted_minutes += minutes
    return {
        "id": route_id, "minutes": route.minutes, "distance_km": route.distance_km,
        "traffic_delay_minutes": route.traffic_delay_minutes,
        "pm25_exposure": exposure, "cams_pm25_exposure": baseline, "pm10_exposure": coarse,
        "mean_pm25_ug_m3": exposure / route.minutes,
        "mean_pbl_height_m": pbl_sum / pbl_minutes if pbl_minutes else None,
        "mean_aod_550": aod_sum / aod_minutes if aod_minutes else None,
        "adjusted_time_pct": min(100, 100 * adjusted_minutes / route.minutes),
        "co2_kg": route.distance_km * VEHICLES[vehicle] / 1000,
    }


async def plan_trip(trip):
    async with httpx.AsyncClient(timeout=12, headers={"User-Agent": "EcoRoute-AI/1.0"}) as client:
        provider, roads = await road_routes(client, trip)
        departure = datetime.now(UTC)
        samples = [list(route_samples(route, departure)) for route in roads]
        cells = sorted({cell for route in samples for cell, _, _ in route})
        air, weather = await asyncio.gather(
            hourly_grid(client, AIR_URL, cells, ("pm2_5", "pm10", "aerosol_optical_depth"),
                        {"domains": "cams_global"}, "CAMS / Open-Meteo"),
            hourly_grid(client, WEATHER_URL, cells, ("boundary_layer_height",),
                        {"models": "ecmwf_ifs"}, "ECMWF / Open-Meteo"),
            return_exceptions=True,
        )
    if isinstance(air, Exception):
        raise air
    if isinstance(weather, FeedUnavailable):
        weather = {}
    elif isinstance(weather, Exception):
        raise weather
    forecasts = {cell: blended_forecast(air[cell], weather.get(cell, {}), departure) for cell in cells}
    candidates = [score_route(index, route, samples[index - 1], forecasts, trip.vehicle)
                  for index, route in enumerate(roads, 1)]
    rankings = recommend_candidates(
        candidates, trip.vehicle, trip.time_detour_pct, trip.distance_detour_pct,
        {"minutes": 1, "pm25_exposure": 1, "co2_kg": 1},
    )
    return {
        **rankings, "mode": "delhi_ncr", "departure_utc": departure.isoformat(),
        "routing_provider": provider, "traffic_aware": provider == "TomTom",
        "air_source": "CAMS global (satellite-assimilated AOD) via Open-Meteo",
        "pbl_source": "ECMWF IFS via Open-Meteo",
        "candidates": [{**route, "geometry": road.points} for route, road in zip(candidates, roads)],
    }
