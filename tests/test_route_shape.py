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
