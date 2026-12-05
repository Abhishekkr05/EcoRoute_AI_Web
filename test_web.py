"""Regression tests for the four-objective website and recommendation API."""
from unittest import TestCase

from fastapi.testclient import TestClient

from app import api
from recommendations import alternatives

client = TestClient(api)
P = "/api/v1"

class WebsiteTests(TestCase):
    def test_navigation_pages(self):
        self.assertEqual(client.get("/", follow_redirects=False).headers["location"], "/site/")
        for path in ("", "forecast.html", "integration.html", "optimizer.html", "recommend.html"):
            with self.subTest(path=path):
                response = client.get("/site/" + path)
                self.assertEqual(response.status_code, 200)
                self.assertIn('aria-current="page"', response.text)
        self.assertEqual(client.get("/site/site.js").status_code, 200)
        self.assertEqual(client.get("/site/style.css").status_code, 200)

    def test_local_forecast_matches_station(self):
        horizon = 6
        location = "Sanctuary"
        forecast = client.post(P+"/forecast/air-quality", params={"station":location},
                               json={"hours":horizon}).json()["forecast"]
        stations = client.get(P+"/forecast/monitoring-stations", params={"hour":horizon}).json()["stations"]
        location_reading = next(s for s in stations if s["name"] == location)
        self.assertAlmostEqual(forecast[-1]["pm25"], location_reading["pm25"])
        self.assertEqual(forecast[-1]["timestamp"], location_reading["timestamp"])

    def test_web_optimizer_minimizes_exposure_with_both_caps(self):
        path = P + "/optimize/constrained"
        result = client.post(path, json={}).json()
        selected = result["selected"]
        valid = [r for r in alternatives("North Hub", "South Hub", 1, "petrol")
                 if all(r[key] <= value for key, value in result["limits"].items())]
        self.assertEqual(len(valid), result["eligible_count"])
        self.assertEqual(selected["pm25_exposure"], min(r["pm25_exposure"] for r in valid))
        for constraint in ("time_detour_pct", "distance_detour_pct"):
            restricted = client.post(path, json={constraint:0}).json()
            self.assertEqual(restricted["selected"]["path"], restricted["fastest"]["path"])

    def test_profiles_and_priorities(self):
        path = P + "/recommendations"
        for key, profile in (("minutes", "fastest"), ("pm25_exposure", "low_pollution"),
                             ("co2_kg", "low_emission")):
            with self.subTest(key=key):
                weights = dict.fromkeys(("minutes", "pm25_exposure", "co2_kg"), 0)
                weights[key] = 100
                result = client.post(path, json={"weights":weights}).json()
                self.assertEqual(set(result["profiles"]), {"fastest", "low_pollution", "low_emission", "balanced"})
                self.assertEqual(result["profiles"][profile]["path"], result["preferred"]["path"])
                for route in result["profiles"].values():
                    self.assertTrue(all(route[field] <= cap for field, cap in result["limits"].items()))

    def test_recommendation_validation(self):
        path = P + "/recommendations"
        zero = dict(minutes=0, pm25_exposure=0, co2_kg=0)
        self.assertEqual(client.post(path, json={"weights":zero}).status_code, 422)
        self.assertEqual(client.post(path, json={"origin":"South Hub"}).status_code, 422)

    def test_ev_constant_emissions(self):
        result = client.post(P+"/recommendations", json={"vehicle":"ev"}).json()
        self.assertEqual(result["preferred"]["co2_kg"], 0)
        self.assertEqual(result["profiles"]["fastest"]["path"], result["profiles"]["low_emission"]["path"])
