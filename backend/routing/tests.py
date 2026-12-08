import json
from datetime import datetime, timedelta, timezone
from unittest import mock

from django.test import SimpleTestCase

from . import geo, planner, providers, risk
from .risk import HIGH, LOW, MODERATE, NO_TRAVEL, SEVERE


class RiskRulesTest(SimpleTestCase):
    def test_wind_bands(self):
        cases = [(24.9, LOW), (25, MODERATE), (34.9, MODERATE), (35, HIGH), (45, SEVERE), (54.9, SEVERE), (55, NO_TRAVEL)]
        for mph, level in cases:
            self.assertEqual(risk.wind_level(mph), level, mph)

    def test_rain_bands(self):
        cases = [(0.09, LOW), (0.10, MODERATE), (0.25, HIGH), (0.50, SEVERE), (1.00, SEVERE), (1.01, NO_TRAVEL)]
        for rate, level in cases:
            self.assertEqual(risk.rain_level(rate), level, rate)

    def test_snow_bands(self):
        cases = [(0.4, LOW), (0.5, MODERATE), (1.0, HIGH), (2.0, SEVERE), (3.0, SEVERE), (3.1, NO_TRAVEL)]
        for rate, level in cases:
            self.assertEqual(risk.snow_level(rate), level, rate)

    def test_load_rules(self):
        self.assertEqual(risk.classify(55, 0, 0, 0)[0], NO_TRAVEL)
        self.assertEqual(risk.classify(50, 0, 0, 30_000)[0], SEVERE)
        self.assertEqual(risk.classify(50, 0, 0, 30_001)[0], NO_TRAVEL)
        self.assertEqual(risk.classify(40, 0, 0, 40_000)[0], HIGH)
        self.assertEqual(risk.classify(40, 0, 0, 40_001)[0], SEVERE)
        self.assertEqual(risk.classify(30, 0, 0, 80_000)[0], MODERATE)

    def test_worst_condition_wins(self):
        level, reasons = risk.classify(10, 0.3, 2.5, 0)
        self.assertEqual(level, SEVERE)
        self.assertEqual(reasons, ["Snow 2.50 in/hr: Severe"])


def _route(label, severe=0.0, high=0.0, avg=0.0, hours=10, no_travel=0.0):
    miles = {"Low": 0, "Moderate": 0, "High": high, "Severe": severe, "No Travel": no_travel}
    return {"label": label, "duration_s": hours * 3600, "summary": {"miles_by_level": miles, "avg_risk": avg}}


class RecommendationTest(SimpleTestCase):
    def test_priority_order(self):
        routes = [
            _route("fast-but-severe", severe=10, hours=8),
            _route("more-high", high=30, hours=9),
            _route("riskier-avg", high=20, avg=1.2, hours=9),
            _route("best", high=20, avg=0.8, hours=12),
            _route("forbidden", no_travel=1, hours=5),
        ]
        reason = risk.rank_routes(routes)
        self.assertEqual([r["label"] for r in routes], ["best", "riskier-avg", "more-high", "fast-but-severe", "forbidden"])
        self.assertIn("average risk", reason)

    def test_time_breaks_ties(self):
        routes = [_route("slow", hours=11), _route("fast", hours=10)]
        risk.rank_routes(routes)
        self.assertEqual(routes[0]["label"], "fast")


class GeoTest(SimpleTestCase):
    # A straight line due north, ~69 miles per degree.
    points = [(30.0 + i * 0.1, -100.0) for i in range(11)]

    def test_checkpoints_cover_route_and_follow_guidance_times(self):
        length = geo.cumulative_m(self.points)[-1]
        # First half at 60 mph-ish (1000 s), second half twice as slow (2000 s).
        cps = geo.checkpoints(self.points, length, 10, [0, length / 2, length], [0, 1000, 3000])
        self.assertEqual(cps[0]["mile"], 0)
        self.assertAlmostEqual(cps[-1]["mile"], length / geo.METERS_PER_MILE, places=0)
        self.assertAlmostEqual(sum(c["miles"] for c in cps), length / geo.METERS_PER_MILE, places=6)
        self.assertEqual(cps[-1]["elapsed_s"], 3000)
        self.assertEqual([c["mile"] for c in cps[:3]], [0, 10, 20])

    def test_corridor_cells_stay_near_route(self):
        cells = geo.corridor_cells(self.points, 30, 0.2)
        for i, j in cells:
            nearest = min(geo.haversine_m((i * 0.2, j * 0.2), p) for p in self.points)
            self.assertLessEqual(nearest, 30 * geo.METERS_PER_MILE)


class WeatherCacheTest(SimpleTestCase):
    def test_reuses_forecasts_for_same_start_and_shorter_window(self):
        start = datetime(2030, 1, 1, tzinfo=timezone.utc)
        series = {"wind": [1.0], "gust": [1.0], "rain": [0.0], "snow": [0.0]}
        fetch = mock.Mock(side_effect=lambda nodes, s, e: {n: series for n in nodes})
        with mock.patch.object(providers, "_fetch_weather", fetch):
            providers.hourly_weather([(1.0, 2.0)], start, start + timedelta(hours=48))
            providers.hourly_weather([(1.0, 2.0)], start, start + timedelta(hours=24))
            providers.hourly_weather([(1.0, 2.0)], start, start + timedelta(hours=60))
        self.assertEqual([len(c.args[0]) for c in fetch.call_args_list], [1, 0, 1])


class PlanEndpointTest(SimpleTestCase):
    """Full pipeline with providers faked: no network."""

    def setUp(self):
        self.depart = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=2)

    def _fake_routes(self, stops, depart_at, load_lb, max_alternatives):
        a, b = stops[0], stops[-1]
        out = []
        for k in range(3 if max_alternatives else 1):
            pts = [(a[0] + (b[0] - a[0]) * t / 20, a[1] + (b[1] - a[1]) * t / 20 + k * 0.05) for t in range(21)]
            length = geo.cumulative_m(pts)[-1] * (1 + k * 0.1)
            out.append({"points": pts, "length_m": length, "duration_s": 3600 * (3 + k),
                        "eta_offsets_m": [0.0, length], "eta_seconds": [0.0, 3600.0 * (3 + k)]})
        return out

    def _fake_weather(self, nodes, start, end):
        hours = int((end - start).total_seconds() // 3600) + 1
        # Strong wind everywhere west of -104.5: routes there get Severe/No Travel with heavy loads.
        return {n: {"wind": [50.0 if n[1] < -104.5 else 5.0] * hours, "gust": [60.0] * hours,
                    "rain": [0.0] * hours, "snow": [0.0] * hours} for n in nodes}

    def test_plan(self):
        geocodes = {"Denver": {"name": "Denver", "lat": 39.74, "lon": -104.99},
                    "Cheyenne": {"name": "Cheyenne", "lat": 41.14, "lon": -104.82}}
        with mock.patch.object(providers, "geocode", side_effect=geocodes.__getitem__), \
             mock.patch.object(providers, "truck_routes", side_effect=self._fake_routes), \
             mock.patch.object(providers, "hourly_weather", side_effect=self._fake_weather):
            resp = self.client.post("/api/plan", json.dumps({
                "origin": "Denver", "destination": "Cheyenne", "departure": self.depart.isoformat(),
                "load_lb": 35_000, "interval_miles": 10}), content_type="application/json")
        self.assertEqual(resp.status_code, 200, resp.content)
        data = resp.json()
        self.assertEqual(len(data["routes"]), 3)
        self.assertTrue(data["routes"][0]["recommended"])
        self.assertEqual(data["heatmap"]["hours"], planner.HEATMAP_HOURS + 1)
        self.assertTrue(all(len(c["risk"]) == 49 for c in data["heatmap"]["cells"]))
        first_cp = data["routes"][0]["checkpoints"][0]
        self.assertEqual(first_cp["eta"], self.depart.isoformat())
        # Every route starts at Denver (lon -104.99, windy side) with a 35,000 lb load: No Travel there.
        self.assertEqual(first_cp["level_name"], "No Travel")

    def test_rejects_bad_input(self):
        resp = self.client.post("/api/plan", json.dumps({
            "origin": "A", "destination": "B", "departure": self.depart.isoformat(),
            "load_lb": 35_000, "interval_miles": 15}), content_type="application/json")
        self.assertEqual(resp.status_code, 400)
