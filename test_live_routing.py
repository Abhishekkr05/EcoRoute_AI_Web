"""Coverage for the Delhi NCR live API and the AOD/PBL scoring path."""
from datetime import UTC, datetime, timedelta
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import api
from live_routing import FeedUnavailable, LiveTrip, RoadRoute, blended_forecast, road_routes, route_samples

URL = "/api/v1/live/routes"
TRIP = {"origin": {"latitude": 28.6, "longitude": 77.2},
        "destination": {"latitude": 28.7, "longitude": 77.3}}
HOUR = datetime(2026, 12, 5, 7, tzinfo=UTC)


def forecasts(departure):
    start = departure.replace(minute=0, second=0, microsecond=0)
    air = {start + timedelta(hours=i): (100, 130, 0.4) for i in range(-24, 24)}
    weather = {at: (250 if at < start else 500,) for at in air}
    return air, weather


class LiveRouteTests(TestCase):
    def test_pbl_and_satellite_aod_affect_surface_estimate(self):
        air, weather = forecasts(HOUR)
        estimate, raw, _, _, _, applied = blended_forecast(air, weather, HOUR)[HOUR]
        self.assertEqual((estimate, raw, applied), (87.5, 100, True))
        air[HOUR] = (100, 130, 0.8)
        self.assertEqual(blended_forecast(air, weather, HOUR)[HOUR][0], 100)
        without_pbl = blended_forecast(air, {}, HOUR)[HOUR]
        self.assertEqual((without_pbl[0], without_pbl[-1]), (100, False))

    def test_sampling_uses_trip_hours_and_preserves_total_eta(self):
        road = RoadRoute(((28.6, 77.2), (28.7, 77.3)), 20, 35)
        samples = list(route_samples(road, HOUR + timedelta(minutes=50)))
        self.assertEqual({at for _, at, _ in samples}, {HOUR, HOUR + timedelta(hours=1)})
        self.assertAlmostEqual(sum(minutes for _, _, minutes in samples), road.minutes)

    def test_live_planner_ranks_exposure_and_handles_weather_outage(self):
        roads = [
            RoadRoute(((28.6, 77.2), (28.7, 77.3)), 18, 25),
            RoadRoute(((28.6, 77.2), (28.8, 77.3), (28.7, 77.3)), 25, 32),
        ]

        async def grid(client, url, cells, fields, extra, source):
            air, weather = forecasts(datetime.now(UTC))
            if fields == ("boundary_layer_height",) and weather_down:
                raise FeedUnavailable("Weather temporarily unavailable.")
            return {cell: weather if fields == ("boundary_layer_height",) else air for cell in cells}

        with patch("live_routing.road_routes", return_value=("OSRM", roads)), \
                patch("live_routing.hourly_grid", side_effect=grid), TestClient(api) as client:
            for weather_down in (False, True):
                response = client.post(URL, json={**TRIP, "time_detour_pct": 0})
                self.assertEqual(response.status_code, 200)
                result = response.json()
                self.assertFalse(result["traffic_aware"])
                self.assertEqual(result["eligible_count"], 1)
                self.assertEqual(result["profiles"]["low_pollution"]["id"], 1)
                first = result["candidates"][0]
                self.assertAlmostEqual(first["mean_pm25_ug_m3"], 100 if weather_down else 87.5)
                self.assertAlmostEqual(first["adjusted_time_pct"], 0 if weather_down else 100)
                if weather_down:
                    self.assertIsNone(first["mean_pbl_height_m"])
                else:
                    self.assertAlmostEqual(first["mean_pbl_height_m"], 500)

    def test_endpoint_checks_bounds_and_site_serves_live_entry_point(self):
        with TestClient(api) as client:
            self.assertEqual(client.get("/site/live.html").status_code, 200)
            self.assertIn('href="live.html"', client.get("/site/").text)
            result = client.post(URL, json={**TRIP, "origin": {"latitude": 19.0, "longitude": 72.8}})
            self.assertEqual(result.status_code, 422)


class TrafficProviderTests(IsolatedAsyncioTestCase):
    async def test_tomtom_requests_traffic_and_extracts_road_geometry(self):
        def provider(request):
            self.assertEqual(request.url.params["traffic"], "true")
            self.assertEqual(request.url.params["travelMode"], "motorcycle")
            self.assertEqual(request.url.params["maxAlternatives"], "3")
            return httpx.Response(200, json={"routes": [{
                "summary": {"travelTimeInSeconds": 900, "lengthInMeters": 14000, "trafficDelayInSeconds": 120},
                "legs": [{"points": [TRIP["origin"], TRIP["destination"]]}],
            }]})

        with patch.dict("os.environ", {"TOMTOM_API_KEY": "test-value"}):
            async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
                source, routes = await road_routes(client, LiveTrip(**TRIP, vehicle="motorcycle"))
        self.assertEqual(source, "TomTom")
        self.assertEqual(routes, [RoadRoute(((28.6, 77.2), (28.7, 77.3)), 14, 15, 2)])
