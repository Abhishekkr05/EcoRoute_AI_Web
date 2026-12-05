import unittest

import numpy as np
from fastapi.testclient import TestClient

from app import api
from forecast import demo_history, features, forecast
import routing

client = TestClient(api)
P = "/api/v1"

class ForecastTests(unittest.TestCase):
    def test_seeded_dataset(self):
        self.assertEqual(len(demo_history()), 17520)
        self.assertTrue(demo_history().index.is_monotonic_increasing)

    def test_feature_schema_and_no_target_leakage(self):
        data = demo_history().iloc[:50].copy()
        before = features(data)
        data.iloc[-1, data.columns.get_indexer(["pm25", "pm10"])] = [999, 1000]
        after = features(data)
        self.assertEqual(after.shape[1], 72)
        np.testing.assert_array_equal(before.iloc[-1], after.iloc[-1])

    def test_horizons(self):
        rows = forecast(24)
        self.assertEqual(rows[:1], forecast(1))
        self.assertEqual([row["hour"] for row in rows], list(range(1, 25)))
        self.assertTrue(all(row["pm10"] >= row["pm25"] >= 0 for row in rows))
        self.assertEqual(len({row["timestamp"] for row in rows}), 24)

    def test_api_forecast(self):
        response = client.post(P + "/forecast/air-quality", json={"hours": 24})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["forecast"]), 24)

    def test_invalid_horizon(self):
        self.assertEqual(client.post(P + "/forecast/air-quality", json={"hours": 25}).status_code, 422)

    def test_metrics(self):
        result = client.get(P + "/model/metrics").json()
        for particle in ("pm25", "pm10"):
            self.assertEqual(len(result["targets"][particle]["cv_mae"]), 5)
            self.assertGreater(result["targets"][particle]["xgboost"]["mae"], 0)

class IntegrationTests(unittest.TestCase):
    def test_haversine(self):
        self.assertAlmostEqual(routing.haversine((0, 0), (0, 1)), 111.195, places=3)

    def test_idw(self):
        readings = routing.stations(1)
        estimate = routing.interpolate(readings[0]["coordinates"], readings)
        self.assertAlmostEqual(estimate["pm25"], readings[0]["pm25"], delta=.02)

    def test_segment_exposure(self):
        edge = routing.graph(1, "petrol")["North Hub", "Expressway"]
        self.assertAlmostEqual(edge["pm25_exposure"], edge["minutes"] * edge["pm25"])
        self.assertAlmostEqual(edge["pm25_dose_ug"], edge["pm25_exposure"] * .72 * .45 / 60)

    def test_congestion(self):
        edge = routing.graph(1, "petrol")["North Hub", "Expressway"]
        self.assertGreater(edge["minutes"], edge["free_flow_minutes"])

    def test_ev(self):
        self.assertTrue(all(edge["co2_kg"] == 0 for edge in routing.graph(1, "ev").values()))

    def test_corridors(self):
        routes = client.get(P + "/routes/compare-corridors").json()["corridors"]
        self.assertEqual(len(routes), 4)
        for route in routes.values():
            self.assertAlmostEqual(route["pm25_exposure"], sum(s["pm25_exposure"] for s in route["segments"]))

    def test_custom_route(self):
        points = [{"latitude": 28.76, "longitude": 77.21}, {"latitude": 28.71, "longitude": 77.24}]
        response = client.post(P + "/routes/evaluate-custom",
                               json={"waypoints": points, "segment_distances_km": [8]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["route"]["distance_km"], 8)

    def test_bad_custom_route(self):
        point = {"latitude": 28.76, "longitude": 77.21}
        self.assertEqual(client.post(P + "/routes/evaluate-custom",
                                    json={"waypoints": [point, point]}).status_code, 422)

class RoutingTests(unittest.TestCase):
    def test_topology(self):
        response = client.get(P + "/optimize/network-graph").json()
        self.assertEqual((len(response["nodes"]), len(response["edges"])), (19, 48))
        self.assertEqual(len(client.get(P + "/optimize/nodes").json()), 19)

    def test_pareto_against_exhaustive_paths(self):
        origin, destination = "North Hub", "South Hub"
        edges = routing.graph(1, "petrol")
        def walk(path, minutes, exposure):
            if path[-1] == destination:
                yield minutes, exposure
                return
            for (a, b), edge in edges.items():
                if a == path[-1] and b not in path:
                    yield from walk((*path, b), minutes + edge["minutes"], exposure + edge["pm25_exposure"])
        best = float("inf")
        expected = []
        for minutes, exposure in sorted(set(walk((origin,), 0., 0.))):
            if exposure < best:
                best = exposure
                expected.append((minutes, exposure))
        found = routing.frontier(origin, destination, edges)
        np.testing.assert_allclose([(route["minutes"], route["pm25_exposure"]) for route in found], expected, rtol=1e-12)

    def test_strategy_limits(self):
        def result(strategy, **kwargs):
            return client.post(P + "/optimize/route", json=dict(strategy=strategy, **kwargs)).json()
        fastest = result("fastest")
        constrained = result("constrained", beta=.4)
        self.assertEqual(result("constrained", beta=0)["route"]["path"], fastest["route"]["path"])
        self.assertLessEqual(constrained["route"]["minutes"], constrained["time_limit_minutes"])
        self.assertGreater(constrained["exposure_saved_pct"], 0)
        self.assertEqual(result("balanced", alpha=1)["route"]["path"], fastest["route"]["path"])
        self.assertEqual(result("balanced", alpha=0)["route"]["path"], result("cleanest")["route"]["path"])

    def test_emissions_strategy(self):
        route = client.post(P + "/optimize/route", json={"strategy": "low_emission", "vehicle": "ev"}).json()
        self.assertEqual(route["route"]["co2_kg"], 0)
        self.assertEqual(route["route"]["minutes"], route["fastest_minutes"])

    def test_invalid_nodes(self):
        self.assertEqual(client.post(P + "/optimize/route", json={"origin": "Invalid"}).status_code, 404)
        self.assertEqual(client.post(P + "/optimize/route", json={"origin": "South Hub"}).status_code, 422)

    def test_frontier_endpoint(self):
        response = client.get(P + "/optimize/pareto-frontier")
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(len(response.json()["routes"]), 2)

class SystemTests(unittest.TestCase):
    def test_health(self):
        self.assertEqual(client.get("/health").json(), {"status": "ok", "mode": "synthetic_demo"})

    def test_stations(self):
        result = client.get(P + "/forecast/monitoring-stations")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(result.json()["stations"]), 5)

if __name__ == "__main__":
    unittest.main(verbosity=2)
