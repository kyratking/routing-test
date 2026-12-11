from datetime import UTC, datetime, timedelta
from unittest import TestCase

from .core import H, decode_polyline, elapsed_s, grid, haversine_mi, plan, rank_key, risk, summarize

DEPART = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)


def straight_route(distance_mi=60.0, drive_s=3600, profile="truck"):
    """East along lat 40 from lon -100 to -99 at a steady pace, stretched to distance_mi by the planner."""
    return {"geometry": [[-100 + i / 10, 40.0] for i in range(11)], "distance_mi": distance_mi,
            "stretches": [(0, drive_s, False)], "profile": profile}


def weather_by_lon(points, start_ts, n_hours):
    """Severe wind west of -99.5, calm in the middle, no data east of -99.1."""
    def at(lon):
        if lon < -99.5:
            return (50.0, 0.0, 0.0)
        return (None, 0.0, 0.0) if lon > -99.1 else (0.0, 0.0, 0.0)
    return [[at(lon)] * n_hours for _, lon in points]


def calm(points, start_ts, n_hours):
    return [[(0.0, 0.0, 0.0)] * n_hours for _ in points]


def calm_for_49_hours(points, start_ts, n_hours):
    """Like a provider whose forecast stops 48 hours after start_ts."""
    return [[(0.0, 0.0, 0.0)] * min(n_hours, 49) + [(None, None, None)] * (n_hours - 49) for _ in points]


class RiskTests(TestCase):
    def test_threshold_edges(self):
        self.assertEqual(risk(24.9, 0, 0, 0), (0, None))
        self.assertEqual(risk(25, 0, 0, 0), (1, "wind"))
        self.assertEqual(risk(0, 0.249, 0, 0), (1, "rain"))
        self.assertEqual(risk(0, 0.25, 0, 0), (2, "rain"))
        self.assertEqual(risk(0, 0.99, 0, 0), (3, "rain"))
        self.assertEqual(risk(0, 1.0, 0, 0), (3, "rain"))
        self.assertEqual(risk(0, 1.01, 0, 0), (4, "rain"))
        self.assertEqual(risk(0, 0, 2.99, 0), (3, "snow"))
        self.assertEqual(risk(0, 0, 3, 0), (3, "snow"))
        self.assertEqual(risk(0, 0, 3.01, 0), (4, "snow"))
        self.assertEqual(risk(54.9, 0, 0, 0), (3, "wind"))
        self.assertEqual(risk(55, 0, 0, 0), (4, "wind"))

    def test_load_overrides_trigger_only_above_the_weight(self):
        self.assertEqual(risk(45, 0, 0, 30001), (4, "wind"))
        self.assertEqual(risk(45, 0, 0, 30000), (3, "wind"))
        self.assertEqual(risk(35, 0, 0, 40001), (3, "wind"))
        self.assertEqual(risk(35, 0, 0, 40000), (2, "wind"))
        self.assertEqual(risk(35, 0, 0, 35000), (2, "wind"))  # the 30000 rule needs wind level 3

    def test_cause_is_the_max_with_ties_in_wind_rain_snow_order(self):
        self.assertEqual(risk(25, 0.1, 0.5, 0), (1, "wind"))
        self.assertEqual(risk(0, 0.1, 0.5, 0), (1, "rain"))
        self.assertEqual(risk(30, 0, 3.5, 0), (4, "snow"))

    def test_any_unknown_value_makes_risk_unknown(self):
        self.assertEqual(risk(None, 0, 0, 0), (None, None))
        self.assertEqual(risk(60, None, 0, 0), (None, None))


class RestBreakTests(TestCase):
    def test_ten_hour_break_after_each_full_eleven_hours(self):
        self.assertEqual(elapsed_s(10.9 * H), 10.9 * H)
        self.assertEqual(elapsed_s(11 * H), 11 * H)
        self.assertAlmostEqual(elapsed_s(11.1 * H), 21.1 * H)
        self.assertAlmostEqual(elapsed_s(22.5 * H), 42.5 * H)


class PlanTests(TestCase):
    def test_checkpoints_segments_and_summary(self):
        result = plan([straight_route()], DEPART, 0, 25, weather_by_lon)
        route = result["routes"][0]
        cps = route["checkpoints"]
        self.assertEqual([c["mile"] for c in cps], [0, 25, 50, 60])
        self.assertEqual([c["risk"] for c in cps], [3, 3, 0, None])
        self.assertEqual([c["cause"] for c in cps], ["wind", "wind", None, None])
        self.assertIsNone(cps[3]["wind_mph"])
        self.assertEqual(cps[0]["eta"], "2026-12-10T15:00:00Z")
        self.assertEqual(cps[3]["eta"], "2026-12-10T16:00:00Z")
        # worse of the two ends, and unknown when either end is unknown
        self.assertEqual([s["risk"] for s in route["segments"]], [3, 3, None])
        self.assertEqual(route["segments"][0]["coords"][0], [-100.0, 40.0])
        self.assertAlmostEqual(route["segments"][1]["coords"][-1][0], -100 + 50 / 60)
        self.assertEqual(route["summary"], {"miles_by_risk": [0, 0, 0, 50, 0], "unknown_miles": 10,
                                            "avg_risk": 3.0, "travel_s": 3600})
        self.assertEqual((route["rank"], result["recommended_id"]), (1, "r1"))
        self.assertEqual(len(result["warnings"]), 2)  # unknown miles, fewer than three routes

    def test_etas_follow_the_router_timing_not_the_distance(self):
        route = straight_route()
        route["stretches"] = [(0, 3 * H, False), (5, H, False)]  # slow first half, fast second half
        cps = plan([route], DEPART, 0, 10, calm)["routes"][0]["checkpoints"]
        self.assertEqual([c["eta"][11:16] for c in cps], ["15:00", "16:00", "17:00", "18:00", "18:20", "18:40", "19:00"])

    def test_ferry_time_adds_to_the_clock_but_not_to_drive_hours(self):
        route = straight_route()
        route["stretches"] = [(0, 10 * H, False), (5, 2 * H, True), (6, H / 2, False)]
        result = plan([route], DEPART, 0, 30, calm)["routes"][0]
        self.assertEqual([c["eta"][11:16] for c in result["checkpoints"]], ["15:00", "01:00", "03:30"])
        self.assertEqual((result["drive_s"], result["travel_s"]), (10.5 * H, 12.5 * H))  # no break: 10.5 h driven

    def test_car_profile_routes_warn(self):
        warnings = plan([straight_route(profile="car")], DEPART, 0, 25, calm)["warnings"]
        self.assertTrue(any("car profile" in w for w in warnings))

    def test_end_on_an_interval_mark_is_not_duplicated(self):
        cps = plan([straight_route(distance_mi=50)], DEPART, 0, 25, calm)["routes"][0]["checkpoints"]
        self.assertEqual([c["mile"] for c in cps], [0, 25, 50])

    def test_heavy_load_in_severe_wind_warns_do_not_travel(self):
        result = plan([straight_route()], DEPART, 31000, 25, weather_by_lon)
        self.assertEqual(result["routes"][0]["summary"]["miles_by_risk"][4], 50)
        self.assertIn("do not travel", result["warnings"][0])

    def test_checkpoints_past_48_hours_get_a_forecast(self):
        route = plan([straight_route(drive_s=100 * H)], DEPART, 0, 25, calm)["routes"][0]
        self.assertEqual([c["risk"] for c in route["checkpoints"]], [0, 0, 0, 0])
        self.assertEqual(route["summary"]["unknown_miles"], 0)

    def test_checkpoints_past_the_forecast_range_are_unknown(self):
        route = plan([straight_route(drive_s=100 * H)], DEPART, 0, 25, calm_for_49_hours)["routes"][0]
        cps = route["checkpoints"]
        self.assertEqual([c["risk"] for c in cps], [0, None, None, None])
        self.assertEqual((cps[1]["wind_mph"], cps[1]["rain_in_hr"], cps[1]["snow_in_hr"]), (None, None, None))
        # mile 25 is 41.7h of driving, so three breaks have been taken
        self.assertEqual(cps[1]["eta"], (DEPART + timedelta(seconds=150000 + 30 * H)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(route["summary"]["unknown_miles"], 60)
        self.assertIsNone(route["summary"]["avg_risk"])
        self.assertEqual(route["travel_s"], 190 * H)

    def test_heatmap_has_49_hours_per_cell(self):
        heat = plan([straight_route()], DEPART, 0, 25, calm)["heatmap"]
        self.assertEqual(len(heat["hours"]), 49)
        self.assertEqual(heat["hours"][0], "2026-12-10T15:00:00Z")
        self.assertTrue(heat["cells"])
        self.assertTrue(all(c["risk"] == [0] * 49 for c in heat["cells"]))


class RankingTests(TestCase):
    def summary(self, travel_s=0, **miles_at_level):
        segments, start = [], 0.0
        for level, miles in miles_at_level.items():
            segments.append({"from_mile": start, "to_mile": start + miles, "risk": int(level[1:])})
            start += miles
        return summarize(segments, travel_s)

    def order(self, *summaries):
        return sorted(range(len(summaries)), key=lambda i: rank_key(summaries[i]))

    def test_tuple_order(self):
        self.assertEqual(self.order(self.summary(1, l0=99, l4=1), self.summary(9, l3=50)), [1, 0])
        self.assertEqual(self.order(self.summary(1, l3=1), self.summary(9, l2=100)), [1, 0])
        self.assertEqual(self.order(self.summary(1, l0=90, l2=10), self.summary(9, l1=95, l2=5)), [1, 0])
        self.assertEqual(self.order(self.summary(1, l1=10), self.summary(9, l0=10)), [1, 0])

    def test_near_tie_on_avg_risk_goes_to_the_faster_route(self):
        slower = self.summary(9 * H, l0=4, l1=96)  # 0.96 rounds to 1.0
        faster = self.summary(8 * H, l1=100)
        self.assertEqual((slower["avg_risk"], faster["avg_risk"]), (1.0, 1.0))
        self.assertEqual(self.order(slower, faster), [1, 0])


class GridTests(TestCase):
    def test_long_routes_coarsen_to_at_most_300_cells_near_the_route(self):
        route = [[-120 + i / 20, 40.0] for i in range(901)]
        step, cells = grid([route])
        self.assertLessEqual(len(cells), 300)
        self.assertGreater(step, 0.25)
        self.assertTrue(all(min(haversine_mi((lon, lat), v) for v in route) <= 31.5 for lat, lon in cells))

    def test_short_route_keeps_quarter_degree(self):
        self.assertEqual(grid([straight_route()["geometry"]])[0], 0.25)

    def test_cells_follow_the_route_between_far_apart_vertices(self):
        step, cells = grid([[[-104.0, 40.0], [-96.0, 40.0]]])
        self.assertIn((40.0, -100.0), cells)


class PolylineTests(TestCase):
    def test_decodes_googles_reference_polyline(self):
        self.assertEqual(decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", 5),
                         [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]])


class FlexPolylineTests(TestCase):
    def test_decodes_here_reference_example(self):
        from .core import decode_flexpolyline
        self.assertEqual(decode_flexpolyline("BFoz5xJ67i1B1B7PzIhaxL7Y"),
                         [[8.69821, 50.10228], [8.69567, 50.10201], [8.6915, 50.10063], [8.68752, 50.09878]])
