import math
import unittest
from itertools import pairwise

from easyboard.design.route_shape import plan_cleanup, staircase_report


POINTS = [(40, 40), (40, 64), (46, 70), (46, 94), (52, 100), (52, 124), (58, 130), (58, 154)]


def _route(points=POINTS, ox=0, oy=0):
    return {"lines": [{"id": str(i), "net": "BATN", "layer": 2, "width": 8,
                       "x0": a[0] + ox, "y0": a[1] + oy, "x1": b[0] + ox, "y1": b[1] + oy}
                      for i, (a, b) in enumerate(pairwise(points))],
            "vias": [{"net": "BATN", "x": x + ox, "y": y + oy, "d": 23.6}
                     for x, y in (points[0], points[-1])]}


class RouteShapeTest(unittest.TestCase):
    def test_coalesces_mil_grid_stairs_without_moving_vias(self):
        ox, oy = 350, -92
        routed = _route(ox=ox, oy=oy)
        edits = plan_cleanup(routed, {}, (200, 200), [], set(), origin=(ox, oy))
        self.assertEqual(len(edits), 1)
        edit = edits[0]
        self.assertEqual(edit["ids"], [str(i) for i in range(7)])
        first, diagonal, last = edit["lines"]
        self.assertEqual((first["x0"], first["y0"]), (POINTS[0][0] + ox, POINTS[0][1] + oy))
        self.assertEqual((last["x1"], last["y1"]), (POINTS[-1][0] + ox, POINTS[-1][1] + oy))
        self.assertEqual(diagonal["x1"] - diagonal["x0"], diagonal["y1"] - diagonal["y0"])
        self.assertEqual({(l["net"], l["layer"], l["width"]) for l in edit["lines"]}, {("BATN", 2, 8)})
        length = lambda lines: sum(math.hypot(l["x1"] - l["x0"], l["y1"] - l["y0"]) for l in lines)
        self.assertAlmostEqual(length(routed["lines"]), length(edit["lines"]))
        self.assertEqual(staircase_report(edit["lines"]), [])

    def test_leaves_report_when_fixed_trace_or_differential_pair_is_protected(self):
        routed = _route()
        fixed = [{"net": "BATN", "layer": 2, "from": "A.1", "to": "B.2", "points": POINTS[2:4]}]
        self.assertEqual(plan_cleanup(routed, {}, (200, 200), [], set(), fixed=fixed), [])
        self.assertEqual(staircase_report(routed["lines"])[0]["segments"], 7)
        self.assertEqual(staircase_report(routed["lines"], {"BATN"}), [])

    def test_follows_physical_clearance(self):
        routed = _route()
        routed["vias"] += [{"net": "OTHER", "x": 49, "y": y, "d": 12} for y in (65, 85, 105, 125)]
        self.assertEqual(plan_cleanup(routed, {}, (200, 200), [], set()), [])


class ActualCopperTest(unittest.TestCase):
    def check(self, points, widths, **options):
        from easyboard.design.route_shape import trace_review
        board = _route(points)
        board["vias"] = options.pop("vias", [])
        for t, w in zip(board["lines"], widths, strict=True):
            t["width"] = w
        return trace_review(board, options.pop("pads", {}), **options)

    def test_signed_turns_across_editor_splits_and_stops(self):
        path = [(0, 0), (50, 0), (52, 2), (54, 4), (54, 60)]
        for route in (path, path[::-1]):
            row, = self.check(route, [8] * 4)["shortChamfers"]
            self.assertAlmostEqual(row["spanMil"], math.sqrt(32), places=4)
            self.assertEqual(row["turnDeg"], 90)
        self.assertFalse(self.check(path, [5] * 4)["shortChamfers"])
        self.assertFalse(self.check(path, [8] * 4, vias=[dict(net="BATN", x=52, y=2, d=1)])["shortChamfers"])
        self.assertFalse(self.check([(0, 0), (50, 0), (52, 2), (80, 2)], [8]*3)["shortChamfers"])
        self.assertEqual(self.check([(0, 0), (50, 0), (40, 10)], [8]*2)["acuteAngles"][0]["insideDeg"], 45)

    def test_local_bump_is_measured_without_editing_routes(self):
        path = [(0, 0), (50, 0), (54, 4), (60, 4), (64, 0), (70, 0)]
        for route in (path, path[::-1]):
            row, = self.check(route, [6]*5)["inlineBumps"]
            self.assertEqual(row["heightMil"], 4)
            self.assertAlmostEqual(row["addedMm"], 8*(math.sqrt(2)-1)*.0254, places=5)
        self.assertFalse(self.check(path[:-1], [6]*4)["inlineBumps"])
        self.assertFalse(self.check(POINTS, [6]*7)["inlineBumps"])
        pads = {"J": {"pads": [dict(x=54, y=4, layer=2, net="BATN", w=2, h=2)]}}
        self.assertFalse(self.check(path, [6]*5, pads=pads)["inlineBumps"])
        tri = [(0,0), (10,10), (10,13), (13,13), (20,20)]
        self.assertEqual(len(self.check(tri, [4]*4)["inlineBumps"]), 1)

    def test_uniform_supply_is_visible_without_a_width_change(self):
        from easyboard.design.route_shape import trace_review, trace_summary
        board = _route([(0, 0), (300, 0), (400, 100), (400, 400)])
        for t in board["lines"]:
            t.update(net="+5V", width=6)
        board["lines"][1].update(x0=400, y0=100, x1=300, y1=0)
        review = trace_review(board, {})
        self.assertEqual(review["necks"], [])
        span, = review["powerSpans"]
        self.assertEqual(span["widthMil"], 6)
        self.assertAlmostEqual(span["lengthMm"], (600 + math.hypot(100, 100)) * .0254, places=5)
        self.assertIn("+5V", trace_summary(review))
        self.assertEqual(trace_review(board, {}, net_props={"+5V": {"kind": "signal"}})["powerSpans"], [])

    def test_power_span_stops_at_via_and_splits_pad_escape(self):
        r = self.check([(0, 0), (3, 0), (103, 0), (203, 0)], [4, 20, 20],
                       vias=[dict(x=103, y=0, d=10, net="BATN")], net_props={"BATN": {"kind": "power"}})
        span, = r["powerSpans"]
        self.assertEqual((span["widthMil"], span["squares"]), (20, 5))
        self.assertEqual(span["lengthMm"], 2.54)

    def test_native_control_names_and_explicit_supply_kind(self):
        from easyboard.design.route_shape import trace_review
        board = _route()
        for line in board["lines"]:
            line["net"] = "VBUS_FLT"
        self.assertEqual(trace_review(board, {})["powerSpans"], [])
        props = {"VBUS_FLT": {"kind": "power"}}
        self.assertEqual(trace_review(board, {}, net_props=props)["powerSpans"][0]["net"], "VBUS_FLT")

    def test_closed_supply_counts_each_link_once(self):
        r = self.check([(0, 0), (50, 0), (50, 50), (0, 50), (0, 0)], [10] * 4,
                       net_props={"BATN": {"kind": "power"}})
        self.assertEqual(r["powerSpans"][0]["squares"], 20)

    def test_two_diagonals_and_width_valley_across_segments(self):
        review = self.check([(0, 0), (30, 30), (50, 10), (60, 0), (90, 0)], [16, 7, 7, 16])
        self.assertEqual([t["atMil"] for t in review["rightAngles"]], [(30, 30)])
        self.assertEqual(review["necks"][0]["startMil"], (30, 30))
        self.assertEqual(review["necks"][0]["atMil"], (60, 0))
        self.assertEqual(len(review["widthChanges"]), 2)

    def test_pad_escape_via_and_layer_boundaries(self):
        points = [(0, 0), (50, 0), (50, 30), (80, 30)]
        self.assertEqual(self.check(points, [8, 15, 15])["necks"], [])
        pads = {"J1": {"pads": [dict(x=30, y=-5, layer=2, net="BATN", w=8, h=18, rot=90)]}}
        r = self.check(points, [16, 8, 16], pads=pads, origin=(20, 5),
                       vias=[dict(x=50, y=30, d=10, net="BATN")])
        for key in ("rightAngles", "widthChanges", "necks"):
            self.assertEqual(r[key], [])

    def test_closed_loop_and_t_junction(self):
        from easyboard.design.route_shape import trace_review
        ring = self.check([(0, 0), (0, 30), (30, 30), (30, 0), (0, 0)], [8, 16, 16, 8])
        self.assertEqual(len(ring["rightAngles"]), 4)
        self.assertEqual(len(ring["necks"]), 1)
        board = _route([(0, 0), (60, 0), (60, 60)])
        branch, = _route([(60, 0), (120, 0)])["lines"]
        board["lines"].append(branch)
        self.assertEqual(trace_review(board, {})["rightAngles"], [])
        branch["layer"] = 1
        self.assertEqual(len(trace_review(board, {})["rightAngles"]), 1)
