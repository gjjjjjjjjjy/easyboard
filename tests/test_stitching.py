"""布线后过孔（地缝合、孤岛、散热）的单元测试。"""
import unittest

from easyboard.design.ground import _pt_seg
from easyboard.design.stitching import Copper, islands, parse_rings, plan_island_vias, plan_stitching

MM = 1 / 0.0254


def pad(num, x, y, net, w=20, h=20):
    return {"num": num, "x": x, "y": y, "w": w, "h": h, "rot": 0, "net": net}


BOARD = (400.0, 300.0)
POURS = [{"net": "GND", "layer": 1, "rect": [12, 12, 388, 288]}, {"net": "GND", "layer": 2, "rect": [12, 12, 388, 288]}]


class StitchTest(unittest.TestCase):
    def test_grid_avoids_copper_and_parts(self):
        pads = {"R1": {"pads": [pad("1", 100, 150, "SIG"), pad("2", 140, 150, "GND")]}}
        lines = [{"net": "SIG", "layer": 1, "x0": 100, "y0": 150, "x1": 300, "y1": 150, "width": 8}]
        out = plan_stitching(pads, BOARD, "GND", lines, [], POURS)
        self.assertTrue(out["stitch"])
        for v in out["stitch"]:
            self.assertGreaterEqual(_pt_seg((v["x"], v["y"]), (100, 150), (300, 150)), 0.3 * MM + 4 + 0.5 * MM - 1e-6)  # 半径 + 半线宽 + 0.5 mm
            self.assertTrue(0.8 * MM <= v["x"] <= BOARD[0] - 0.8 * MM)

    def test_no_top_ground_no_stitch(self):
        pours = [{"net": "3V3", "layer": 1, "rect": [12, 12, 388, 288]}, POURS[1]]
        out = plan_stitching({}, BOARD, "GND", [], [], pours)
        self.assertEqual(out["stitch"], [])
        self.assertIn("不打地缝合过孔", out["notes"][-1])

    def test_thermal_only_on_exposed_ground_pad(self):
        qfn = [pad(str(i), 100 + 20 * i, 100, "SIG", 10, 30) for i in range(1, 9)] + [pad("EP", 180, 160, "GND", 120, 120)]
        sot = [pad("1", 300, 100, "GND", 40, 90), pad("2", 330, 100, "3V3", 40, 90), pad("3", 360, 100, "5V", 40, 90),
               pad("4", 330, 200, "3V3", 140, 90)]
        out = plan_stitching({"U1": {"pads": qfn}, "U2": {"pads": sot}}, BOARD, "GND", [], [], POURS)
        self.assertTrue(out["thermal"])
        self.assertEqual({v["pad"] for v in out["thermal"]}, {"U1.EP"})
        self.assertTrue(any("U2.4" in n and "不打过孔" in n for n in out["notes"]))

    def test_parse_rings_and_islands(self):
        ring = [0, 0, "L", 10, 0, 10, 10, "ARC", 90, 0, 10, "L", 0, 0]
        rings = parse_rings([ring])
        self.assertEqual(rings[0][:3], [(0, 0), (100, 0), (100, 100)])
        fills = [rings, parse_rings([[20, 20, "L", 30, 20, 30, 30, 20, 30, 20, 20]])]
        self.assertEqual(islands(fills, [(50, 50)]), [1])
        made, failed = plan_island_vias(fills, [1], Copper({}, [], [], []), "GND")
        self.assertEqual(failed, [])
        self.assertTrue(200 < made[0]["x"] < 300 and 200 < made[0]["y"] < 300)

    def test_piece_touching_ground_track_or_pad_edge_is_not_an_island(self):
        """与编辑器一致：碰到地走线、或贴着地焊盘边（焊盘中心不在铜皮外框内）的铜皮已连上，不是孤岛。"""
        from easyboard.design.stitching import ground_touch, island_info
        piece = [[(200, 200), (300, 200), (300, 260), (200, 260)]]          # 中间没有过孔 / 焊盘中心
        self.assertEqual(islands([piece], []), [0])
        track = [{"net": "GND", "layer": 1, "x0": 300, "y0": 230, "x1": 400, "y1": 230, "width": 10}]   # 地走线顶到铜皮边
        self.assertEqual(islands([piece], [], ground_touch({}, track, "GND")), [])
        other = [{**track[0], "net": "SIG"}]                                  # 其他网络的走线不算
        self.assertEqual(islands([piece], [], ground_touch({}, other, "GND")), [0])
        bottom = [{**track[0], "layer": 2}]                                   # 另一层的地走线不算
        self.assertEqual(islands([piece], [], ground_touch({}, bottom, "GND")), [0])
        edge_pad = {"J1": {"pads": [pad("1", 200, 230, "GND", 40, 20)]}}     # 焊盘中心在铜皮左边沿上
        self.assertEqual(islands([piece], [], ground_touch(edge_pad, [], "GND")), [])
        far_pad = {"J1": {"pads": [pad("1", 100, 230, "GND", 40, 20)]}}
        self.assertEqual(islands([piece], [], ground_touch(far_pad, [], "GND")), [0])
        info = island_info(piece)
        self.assertEqual(info["bbox"], [200, 200, 300, 260])
        self.assertEqual(info["areaMil2"], 6000)


class PowerPourTest(unittest.TestCase):
    def test_theta_to_area(self):
        from easyboard.design.power import theta_to_area
        self.assertAlmostEqual(theta_to_area(136), 8)          # TI LM1117：最小焊盘 8 mm² → 136 °C/W
        self.assertAlmostEqual(theta_to_area(84), 194)
        self.assertTrue(8 < theta_to_area(130) < 43)
        self.assertIsNone(theta_to_area(60))                  # 645 mm² 也只到 66 °C/W

    def test_package_family(self):
        from easyboard.design.power import package_family
        self.assertEqual(package_family("C5446")[0], "SOT-23")     # XC6206，SOT-23-3L
        self.assertEqual(package_family("C82942")[0], "SOT-23")    # ME6211，SOT-23-5
        self.assertEqual(package_family("C6186")[0], "SOT-223")    # AMS1117
        self.assertEqual(package_family("C99999999"), (None, ""))

    def test_stitch_skips_power_patch(self):
        pours = POURS + [{"net": "3V3", "layer": 1, "rect": [100, 100, 250, 200]}]
        out = plan_stitching({}, BOARD, "GND", [], [], pours)
        self.assertTrue(out["stitch"])
        self.assertFalse([v for v in out["stitch"] if 100 - 40 <= v["x"] <= 250 + 40 and 100 - 40 <= v["y"] <= 200 + 40])


if __name__ == "__main__":
    unittest.main()
