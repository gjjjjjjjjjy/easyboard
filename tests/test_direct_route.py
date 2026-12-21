"""直连布线（固定脚本）的单元测试：形状、间距、确定性、保留核对。"""
import json
import math
import random
import unittest
from pathlib import Path

from easyboard.design.direct_route import CLEAR, DIAG_LIMIT, pad_box, plan_direct, seg_rect, seg_seg, shapes, verify_kept
from easyboard.design.netclass import net_props, pcb_net_props
from easyboard.design.pcb_place import pads_from_plan, plan_pcb, MIL
from easyboard.design.route_plan import load_footprints
from easyboard.design.spec import DesignSpec

ROOT = Path(__file__).resolve().parents[1]


def pad(num, x, y, net, w=20, h=20):
    return {"num": num, "x": x, "y": y, "w": w, "h": h, "rot": 0, "net": net}


def octilinear(pts):
    for a, b in zip(pts, pts[1:]):
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        if not (dx < 1e-6 or dy < 1e-6 or abs(dx - dy) < 1e-3):
            return False
    return True


class ShapeTest(unittest.TestCase):
    def test_aligned_is_single_straight(self):
        self.assertEqual(shapes((0, 0), (100, 0)), [("直线", [(0, 0), (100, 0)])])
        self.assertEqual(shapes((0, 0), (0, -80))[0][0], "直线")

    def test_near_aligned_ends_inside_pad(self):
        # b 的焊盘铜皮覆盖 a 的水平线：直线从 a 中心出发，在 b 的铜皮内结束
        box_a = (-10, -10, 10, 10)
        box_b = (90, -6, 110, 14)
        out = shapes((0, 0), (100, 4), box_a, box_b, 8)
        self.assertEqual(out[0][0], "直线")
        self.assertEqual(out[0][1], [(0, 0), (100, 0)])

    def test_all_candidates_octilinear(self):
        for b in [(100, 30), (-70, 200), (40, -40), (15, 90)]:
            for name, pts in shapes((0, 0), b):
                self.assertTrue(octilinear(pts), (b, name, pts))
                self.assertEqual(pts[0], (0, 0))
                self.assertEqual(pts[-1], b)

    def test_clearance_envelope_matches_exact_distances(self):
        from easyboard.design.direct_route import Obstacles, _pt_seg
        pads = {"J": {"pads": [pad("1", 150, 140, "P"), pad("2", 240, 200, "P")]}}
        obs = Obstacles(pads, (400, 400), [], None,
                        existing_vias=[{"x": 180, "y": 180, "d": 22, "net": "V"}],
                        existing=[{"x0": 110, "y0": 235, "x1": 250, "y1": 170, "width": 12, "net": "T"}])
        rng = random.Random(12)
        cases = [((120, y), (180, y)) for y in (117.999, 118, 118.001, 140)]
        cases += [((180, 180), (180, 180)), ((230, 240), (130, 110))]
        cases += [(tuple(rng.uniform(60, 320) for _ in range(2)),
                   tuple(rng.uniform(60, 320) for _ in range(2))) for _ in range(300)]
        for a, b in cases:
            margin = 4 + CLEAR
            expected = None
            if any(seg_rect(a, b, box) < margin for box, _ in obs.pads):
                expected = "靠近 P 焊盘"
            elif any(_pt_seg(c, a, b) < margin + r for c, r, _ in obs.vias):
                expected = "靠近 V 过孔"
            elif any(seg_seg(a, b, c, d) < margin + r for c, d, r, _ in obs.tracks):
                expected = "靠近 T 走线"
            self.assertEqual(obs.clear("USB", [a, b], 8), expected, (a, b))
            self.assertEqual(obs.clear("USB", [b, a], 8), expected, (b, a))

    def test_geometry(self):
        self.assertEqual(seg_seg((0, 0), (10, 10), (0, 10), (10, 0)), 0)
        self.assertAlmostEqual(seg_seg((0, 0), (10, 0), (0, 5), (10, 5)), 5)
        self.assertAlmostEqual(seg_rect((0, 0), (10, 0), (12, -1, 14, 1)), 2)


class PlanTest(unittest.TestCase):
    props = {"A": {"kind": "signal", "widthMil": 8}, "B": {"kind": "signal", "widthMil": 8}, "GND": {"kind": "ground"}}

    def test_short_power_entry_keeps_its_simultaneous_load_width(self):
        pads={"J1":{"pads":[pad("1",100,200,"5V_IN",40,40)]},
              "U1":{"pads":[pad("2",195,200,"5V_IN",12,28)]}}
        for current,expected in ((1200,48),(100,12)):
            props={"5V_IN":{"kind":"power","currentMa":current,"widthMil":48}}
            tracks=plan_direct(pads,(420,370),props,None)["tracks"]
            self.assertEqual(len(tracks),1)
            self.assertEqual(tracks[0]["width"],expected)

    def test_equidistant_ground_shell_lands_with_same_pin_number(self):
        from easyboard.design.direct_route import plan_ground_links
        left = {**pad("5", 100, 150, "GND"), "tht": True}
        right = {**pad("5", 200, 150, "GND"), "tht": True}
        for lands in ([left, right], [right, left]):
            pads = {"J1":{"pads":lands}, "R1":{"pads":[pad("2", 150, 150, "GND")]}}
            routes, linked = plan_ground_links(pads, (350, 300), "GND")
            self.assertEqual(linked, {"R1.2"})
            self.assertEqual(routes[0]["points"][-1], [100, 150])

    def test_straight_when_clear(self):
        pads = {"R1": {"pads": [pad("1", 100, 100, "A"), pad("2", 140, 100, "GND")]},
                "U1": {"pads": [pad("1", 200, 100, "A"), pad("2", 200, 160, "B")]},
                "R2": {"pads": [pad("1", 260, 160, "B"), pad("2", 300, 160, "GND")]}}
        d = plan_direct(pads, (400, 300), self.props, "GND")
        shapes_ = {(t["from"], t["to"]): t["shape"] for t in d["tracks"]}
        self.assertEqual(shapes_, {("R2.1", "U1.2"): "直线"})  # R1.1→U1.1 被 R1.2(GND) 挡住
        self.assertEqual(d["left"][0]["from"], "R1.1")

    def test_blocked_goes_around_with_45(self):
        pads = {"R1": {"pads": [pad("1", 100, 100, "A")]}, "U1": {"pads": [pad("1", 200, 130, "A")]},
                "X1": {"pads": [pad("1", 150, 100, "B", 10, 10)]}}
        d = plan_direct(pads, (400, 300), self.props, "GND")
        t = d["tracks"][0]
        self.assertNotEqual(t["shape"], "直线")
        self.assertTrue(octilinear([tuple(p) for p in t["points"]]))

    def test_deterministic_under_input_order(self):
        spec = DesignSpec.load(ROOT / "examples/stm32-ldo/spec.json")
        fps, direction = load_footprints(ROOT / "tests/fixtures/stm32-ldo.footprints.json")
        plan = plan_pcb(spec, fps, (spec.board_mm[0] * MIL, spec.board_mm[1] * MIL), direction)
        pads = pads_from_plan(fps, plan)
        props = pcb_net_props(spec, pads, net_props(spec, 8))
        ref = plan_direct(pads, tuple(plan["boardMil"]), props, "GND")
        keys = list(pads)
        random.Random(1).shuffle(keys)
        shuffled = {k: {**pads[k], "pads": list(reversed(pads[k]["pads"]))} for k in keys}
        again = plan_direct(shuffled, tuple(plan["boardMil"]), props, "GND")
        self.assertEqual(json.dumps(ref, sort_keys=True), json.dumps(again, sort_keys=True))

    def test_fixture_tracks_keep_clearance(self):
        """直连走线之间、走线与其他网络焊盘之间都满足间距；不出现长斜线。"""
        for name in ("stm32-min", "stm32-ldo"):
            spec = DesignSpec.load(ROOT / f"examples/{name}/spec.json")
            fps, direction = load_footprints(ROOT / f"tests/fixtures/{name}.footprints.json")
            plan = plan_pcb(spec, fps, (spec.board_mm[0] * MIL, spec.board_mm[1] * MIL), direction)
            pads = pads_from_plan(fps, plan)
            d = plan_direct(pads, tuple(plan["boardMil"]), pcb_net_props(spec, pads, net_props(spec, 8)), "GND")
            segs = [(t["net"], tuple(a), tuple(b), t["width"]) for t in d["tracks"] for a, b in zip(t["points"], t["points"][1:])]
            for i, (n1, a1, b1, w1) in enumerate(segs):
                self.assertLessEqual(math.dist(a1, b1) if abs(a1[0] - b1[0]) > 0.5 and abs(a1[1] - b1[1]) > 0.5 else 0, DIAG_LIMIT + 1e-6)
                for n2, a2, b2, w2 in segs[i + 1:]:
                    if n1 != n2:
                        self.assertGreaterEqual(seg_seg(a1, b1, a2, b2), CLEAR + (w1 + w2) / 2 - 1e-6, (name, n1, n2))
                for c in pads.values():
                    for p in c["pads"]:
                        if p["net"] != n1:
                            self.assertGreaterEqual(seg_rect(a1, b1, pad_box(p)), CLEAR + w1 / 2 - 1e-6, (name, n1, p))
            self.assertGreaterEqual(d["stats"]["straight"], 7, name)


class KeptTest(unittest.TestCase):
    def test_split_segment_counts_as_kept(self):
        tracks = [{"net": "A", "layer": 1, "from": "R1.1", "to": "U1.1", "points": [[0, 0], [100, 0]]}]
        lines = [{"net": "A", "layer": 1, "x0": 0, "y0": 0, "x1": 60, "y1": 0},
                 {"net": "A", "layer": 1, "x0": 100, "y0": 0, "x1": 60, "y1": 0}]
        self.assertEqual(verify_kept(tracks, lines)["kept"], 1)
        self.assertEqual(verify_kept(tracks, lines[:1])["missing"], ["A R1.1→U1.1 第 1 段"])


class RoutePriorityTest(unittest.TestCase):
    def test_shared_priority_and_single_width_per_class(self):
        from easyboard.design.netclass import width_classes
        props = {"5V": dict(kind="power", priority="power", widthMil=20, topOnly=True),
                 "LED": dict(kind="signal", widthMil=8),
                 "CLK": dict(kind="signal", widthMil=8, priority="highSpeed")}
        classes = width_classes(props, set())
        self.assertEqual([c["nets"][0] for c in classes], ["CLK", "LED", "5V"])
        self.assertEqual(len({c["name"] for c in classes}), 3)
        for c in classes:
            self.assertEqual(c["widths"], [c["width"]])
            self.assertEqual(c["neck"], c["width"])
        pads = {f"R{2*i+j+1}": {"pads": [pad("1", 100+80*j, 100+100*i, n, 30, 30)]}
                for i, n in enumerate(props) for j in range(2)}
        tracks = plan_direct(pads, (500, 500), props, "GND")["tracks"]
        self.assertEqual([t["net"] for t in tracks], ["CLK", "LED", "5V"])

    def test_escape_uses_actual_source_pad(self):
        from easyboard.design.direct_route import _launch_width
        rail = dict(kind="power", currentMa=100)
        self.assertEqual(_launch_width((0, 0, 12, 30), 20, 8, rail), 12)
        self.assertEqual(_launch_width((0, 0, 21, 30), 20, 8, rail), 20)
        self.assertEqual(_launch_width((0, 0, 12, 30), 20, 8, {"kind": "signal"}), 20)

    def test_only_a_constrained_launch_can_start_thin(self):
        from easyboard.design.direct_route import Obstacles
        from easyboard.design.maze import route

        def widths(x):
            obs = Obstacles({"R1": {"pads": [pad("1", x, 120, "OTHER", 10, 10)]}}, (400, 300), [], "GND")
            pieces = route(obs, "P", (100, 100), (300, 100), (280, 80, 320, 120), 20,
                           neck=10, launch_box=(95, 90, 105, 110))
            return [w for pts, w in pieces]

        self.assertEqual(widths(100), [10, 20])
        self.assertEqual(widths(145), [20])
        self.assertEqual(widths(240), [20])


if __name__ == "__main__":
    unittest.main()
