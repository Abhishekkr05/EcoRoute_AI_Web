"""Simulated station fusion, segment accounting, and graph optimization."""
from collections import defaultdict
from functools import lru_cache
from heapq import heappop, heappush
from itertools import count
from math import asin, cos, radians, sin, sqrt

from forecast import forecast, particle_band

NODES = {
    "North Hub": (28.76, 77.21), "South Hub": (28.56, 77.21),
    "Expressway": (28.71, 77.24), "South Interchange": (28.61, 77.24),
    "Midtown": (28.728, 77.18), "Forest Gate": (28.69, 77.165),
    "Sanctuary": (28.642, 77.16), "Park Avenue": (28.596, 77.18),
    "Radial": (28.72, 77.21), "Civil Lines": (28.668, 77.21), "CBD": (28.61, 77.21),
    "Museum": (28.662, 77.225), "Market": (28.685, 77.226),
    "Lake": (28.668, 77.148), "West Gate": (28.736, 77.16),
    "East Gate": (28.718, 77.26), "Depot": (28.6, 77.257),
    "University": (28.755, 77.193), "Stadium": (28.573, 77.185),
}
CORRIDORS = {
    "expressway": (["North Hub", "Expressway", "South Interchange", "South Hub"], "highway"),
    "green belt": (["North Hub", "Midtown", "Forest Gate", "Sanctuary", "Park Avenue", "South Hub"], "greenway"),
    "central arterial": (["North Hub", "Radial", "Civil Lines", "CBD", "South Hub"], "arterial"),
    "neighborhood": (["North Hub", "Radial", "Market", "Museum", "CBD", "South Hub"], "residential"),
}
# Base speed, road length multiplier, and roadside PM multipliers.
ROAD = {"highway": (78, 1.05, 1.15, 1.18), "greenway": (64, 1.10, .55, .60),
        "arterial": (52, 1.15, 1.20, 1.25), "residential": (42, 1.10, .95, .97)}
VEHICLES = {"petrol": 145, "diesel": 188, "hybrid": 82, "motorcycle": 68, "ev": 0}
FIELDS = ("pm25", "pm10", "temperature", "humidity", "wind", "rain")
STATION_FACTORS = {"North Hub": 1.05, "Expressway": 1.13, "CBD": 1.19,
                   "Sanctuary": .85, "South Hub": .98}

def local_reading(reading, name):
    factor = STATION_FACTORS[name]
    values = {field: reading[field] for field in (*FIELDS, "direction")}
    for field in ("pm25", "pm10"):
        values[field] *= factor
    values["temperature"] += 3 * (factor - 1)
    values["humidity"] = min(100., max(0., values["humidity"] - 5 * (factor - 1)))
    values["wind"] /= factor
    return dict(name=name, coordinates=NODES[name], timestamp=reading["timestamp"],
                particle_band=particle_band(values["pm25"]), **values)

def haversine(a, b):
    lat1, lon1 = map(radians, a)
    lat2, lon2 = map(radians, b)
    h = sin((lat2-lat1)/2)**2 + cos(lat1)*cos(lat2)*sin((lon2-lon1)/2)**2
    return 6371 * 2 * asin(sqrt(min(1., h)))

@lru_cache(maxsize=24)
def stations(hour):
    reading = forecast(hour)[-1]
    return [local_reading(reading, name) for name in STATION_FACTORS]

def interpolate(point, readings):
    weights = [(haversine(point, site["coordinates"]) + .05) ** -2 for site in readings]
    return {field: sum(w * site[field] for w, site in zip(weights, readings)) / sum(weights)
            for field in (*FIELDS, "direction")}

def segment(a, b, road, hour, vehicle, readings, distance_km=None):
    base_speed, length_factor, pm25_factor, pm10_factor = ROAD[road]
    midpoint = tuple((x + y) / 2 for x, y in zip(a, b))
    air = interpolate(midpoint, readings)
    air["pm25"] *= pm25_factor
    air["pm10"] *= pm10_factor
    clock = int(readings[0]["timestamp"][11:13])
    peak = clock in (8, 9, 17, 18, 19)
    congestion = {"highway": .04, "greenway": .04, "arterial": .27, "residential": .16}[road]
    congestion += .13 if peak else 0
    congestion += min(.1, air["rain"] * .01)
    speed = base_speed * (1 - congestion)
    distance = haversine(a, b) * length_factor if distance_km is None else distance_km
    minutes = distance / speed * 60
    exposure = air["pm25"] * minutes
    return dict(road=road, start=a, end=b, distance_km=distance, minutes=minutes,
                free_flow_minutes=distance / base_speed * 60, speed_kmh=speed,
                congestion_fraction=congestion, pm25_exposure=exposure,
                pm10_exposure=air["pm10"] * minutes,
                pm25_dose_ug=exposure * .72 * (.9 if vehicle == "motorcycle" else .45) / 60,
                co2_kg=distance * VEHICLES[vehicle] * (1 + max(0, (40-speed)/40) * .55) / 1000,
                particle_band=particle_band(air["pm25"]), **air)

SUM_FIELDS = ("distance_km", "minutes", "free_flow_minutes", "pm25_exposure",
              "pm10_exposure", "pm25_dose_ug", "co2_kg")

def summarize(path, segments):
    return dict(path=path, segments=segments,
                **{field: sum(edge[field] for edge in segments) for field in SUM_FIELDS})

def links():
    edges = {}
    for path, road in CORRIDORS.values():
        for a, b in zip(path, path[1:]):
            edges.setdefault(tuple(sorted((a, b))), road)
    for a, b, road in [
        ("Forest Gate", "Lake", "greenway"), ("Midtown", "West Gate", "greenway"),
        ("Expressway", "East Gate", "highway"), ("South Interchange", "Depot", "residential"),
        ("North Hub", "University", "residential"), ("Park Avenue", "Stadium", "greenway"),
        ("West Gate", "Lake", "greenway"), ("Lake", "Sanctuary", "greenway"),
        ("Market", "East Gate", "arterial"),
    ]:
        edges[tuple(sorted((a, b)))] = road
    return edges

@lru_cache(maxsize=120)
def graph(hour, vehicle):
    readings = stations(hour)
    edges = {}
    for (a, b), road in links().items():
        for src, dst in ((a, b), (b, a)):
            edges[src, dst] = segment(NODES[src], NODES[dst], road, hour, vehicle, readings)
    return edges

def corridors(hour, vehicle):
    edges = graph(hour, vehicle)
    return {name: summarize(path, [edges[a, b] for a, b in zip(path, path[1:])])
            for name, (path, _) in CORRIDORS.items()}

def frontier(origin, destination, edges):
    """Keep only non-dominated partial labels for each node."""
    adjacency = defaultdict(list)
    for (src, dst), edge in edges.items():
        adjacency[src].append((dst, edge))
    labels = defaultdict(list)
    order = count()
    initial = (0., 0., next(order), (origin,))
    labels[origin].append(initial)
    queue = [initial]
    while queue:
        label = heappop(queue)
        time, exposure, _, path = label
        if label not in labels[path[-1]] or path[-1] == destination:
            continue
        for node, edge in adjacency[path[-1]]:
            t, e = time + edge["minutes"], exposure + edge["pm25_exposure"]
            current = labels[node]
            if any(old[0] <= t and old[1] <= e for old in current):
                continue
            candidate = (t, e, next(order), (*path, node))
            labels[node] = [old for old in current if not (t <= old[0] and e <= old[1])]
            labels[node].append(candidate)
            heappush(queue, candidate)
    return [summarize(path, [edges[a, b] for a, b in zip(path, path[1:])])
            for _, _, _, path in sorted(labels[destination])]

def lowest_emissions(origin, destination, edges):
    queue = [(0., 0., (origin,))]
    best = {}
    while queue:
        carbon, time, path = heappop(queue)
        node = path[-1]
        if node in best:
            continue
        best[node] = (carbon, time)
        if node == destination:
            return summarize(path, [edges[a, b] for a, b in zip(path, path[1:])])
        for (src, dst), edge in edges.items():
            if src == node and dst not in best:
                heappush(queue, (carbon + edge["co2_kg"], time + edge["minutes"], (*path, dst)))
    raise ValueError("No route connects these points")

def optimize(origin, destination, hour, vehicle, strategy, alpha=.5, beta=.4):
    edges = graph(hour, vehicle)
    options = frontier(origin, destination, edges)
    if not options:
        raise ValueError("No route connects these points")
    fastest = options[0]
    limit = fastest["minutes"] * (1 + beta)
    if strategy == "fastest":
        chosen = fastest
    elif strategy == "low_emission":
        chosen = lowest_emissions(origin, destination, edges)
    elif strategy in ("cleanest", "constrained"):
        eligible = options if strategy == "cleanest" else [r for r in options if r["minutes"] <= limit]
        chosen = min(eligible, key=lambda r: (r["pm25_exposure"], r["minutes"]))
    else:
        time_scale = fastest["minutes"]
        exposure_scale = fastest["pm25_exposure"]
        chosen = min(options, key=lambda r: alpha * (r["minutes"] - fastest["minutes"]) / time_scale
                     + (1-alpha) * (r["pm25_exposure"] - options[-1]["pm25_exposure"]) / exposure_scale)
    return dict(strategy=strategy, route=chosen, fastest_minutes=fastest["minutes"],
                time_limit_minutes=limit if strategy == "constrained" else None,
                extra_minutes=chosen["minutes"] - fastest["minutes"],
                exposure_saved_pct=100 * (1 - chosen["pm25_exposure"] / fastest["pm25_exposure"]))
