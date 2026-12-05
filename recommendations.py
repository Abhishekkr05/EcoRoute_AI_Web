"""Route choices for the small, fixed EcoRoute demonstration graph."""
from collections import defaultdict
from functools import lru_cache

from routing import graph, summarize

CRITERIA = ("minutes", "pm25_exposure", "co2_kg")

@lru_cache(maxsize=120)
def alternatives(origin, destination, hour, vehicle):
    edges = graph(hour, vehicle)
    neighbors = defaultdict(list)
    for a, b in edges:
        neighbors[a].append(b)

    def visit(path):
        if path[-1] == destination:
            yield summarize(path, [edges[a, b] for a, b in zip(path, path[1:])])
            return
        for node in neighbors[path[-1]]:
            if node not in path:
                yield from visit((*path, node))

    return tuple(visit((origin,)))

def describe(route, baseline):
    return {
        **route,
        "extra_minutes": route["minutes"] - baseline["minutes"],
        "extra_distance_km": route["distance_km"] - baseline["distance_km"],
        "exposure_saved_pct": (100 * (1 - route["pm25_exposure"] / baseline["pm25_exposure"])
                              if baseline["pm25_exposure"] else None),
    }

def shortlist(origin, destination, hour, vehicle, time_detour_pct, distance_detour_pct):
    routes = alternatives(origin, destination, hour, vehicle)
    return shortlist_candidates(routes, time_detour_pct, distance_detour_pct)

def shortlist_candidates(routes, time_detour_pct, distance_detour_pct):
    fastest = min(routes, key=lambda r: (r["minutes"], r["pm25_exposure"], r["distance_km"]))
    limits = {
        "minutes": fastest["minutes"] * (1 + time_detour_pct / 100),
        "distance_km": fastest["distance_km"] * (1 + distance_detour_pct / 100),
    }
    feasible = tuple(r for r in routes if all(r[key] <= value for key, value in limits.items()))
    return routes, fastest, limits, feasible

def constrained(origin, destination, hour, vehicle, time_detour_pct, distance_detour_pct):
    routes, fastest, limits, feasible = shortlist(origin, destination, hour, vehicle,
                                                   time_detour_pct, distance_detour_pct)
    cleanest = min(feasible, key=lambda r: (r["pm25_exposure"], r["minutes"], r["distance_km"]))
    frontier = []
    for route in sorted(feasible, key=lambda r: (r["minutes"], r["pm25_exposure"])):
        if not frontier or route["pm25_exposure"] < frontier[-1]["pm25_exposure"]:
            frontier.append(route)
    return {"limits": limits, "candidate_count": len(routes), "eligible_count": len(feasible),
            "fastest": describe(fastest, fastest), "selected": describe(cleanest, fastest),
            "frontier": [describe(route, fastest) for route in frontier]}

def recommend(origin, destination, hour, vehicle, time_detour_pct, distance_detour_pct, weights):
    return recommend_candidates(alternatives(origin, destination, hour, vehicle), vehicle,
                                time_detour_pct, distance_detour_pct, weights)

def recommend_candidates(candidates, vehicle, time_detour_pct, distance_detour_pct, weights):
    routes, fastest, limits, feasible = shortlist_candidates(
        candidates, time_detour_pct, distance_detour_pct
    )
    # Normalize against all feasible candidates so unlike units can be combined.
    low = {key: min(r[key] for r in feasible) for key in CRITERIA}
    high = {key: max(r[key] for r in feasible) for key in CRITERIA}
    total = sum(weights.values())
    normalized = {key: weights[key] / total for key in CRITERIA}

    def cost(route, priorities):
        return sum(priorities[key] * (route[key] - low[key]) / (high[key] - low[key])
                   for key in CRITERIA if high[key] > low[key])

    def best(priorities):
        return min(feasible, key=lambda r: (cost(r, priorities), r["minutes"], r["pm25_exposure"],
                                            r["co2_kg"], r["distance_km"]))

    profiles = {
        "fastest": best(dict(minutes=1, pm25_exposure=0, co2_kg=0)),
        "low_pollution": best(dict(minutes=0, pm25_exposure=1, co2_kg=0)),
        "low_emission": best(dict(minutes=0, pm25_exposure=0, co2_kg=1)),
        "balanced": best(dict.fromkeys(CRITERIA, 1 / 3)),
    }
    preferred = best(normalized)
    return {"limits": limits, "candidate_count": len(routes), "eligible_count": len(feasible),
            "weights": normalized, "vehicle": vehicle,
            "profiles": {name: describe(route, fastest) for name, route in profiles.items()},
            "preferred": {**describe(preferred, fastest), "normalized_cost": cost(preferred, normalized)}}
