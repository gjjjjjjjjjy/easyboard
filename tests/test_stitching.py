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
        vias = [{**v, "net": "GND", "d": 0.6 * MM} for v in out["thermal"]]
        rerun = plan_stitching({"U1": {"pads": qfn}}, BOARD, "GND", [], vias, POURS)
        self.assertEqual(rerun["thermal"], [])
        self.assertIn(f"保留 {len(vias)} 个、新建 0 个", rerun["notes"][0])

    def test_thermal_ground_holes_clear_inner_layer_power_tracks(self):
        pins = [pad(str(i), 70 + 20*i, 50, "SIG") for i in range(8)]
        ep = pad("EP", 180, 170, "GND", 120, 120)
        tracks = [{"net":"CORE", "layer":16, "x0":180, "y0":70, "x1":180, "y1":260, "width":8}]
        holes = plan_stitching({"U1":{"pads":pins+[ep]}}, BOARD, "GND", tracks, [], POURS)["thermal"]
        self.assertTrue(holes)
        for h in holes:
            self.assertGreaterEqual(abs(h["x"]-180), .3*MM+4+.5*MM)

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

    def test_grow_offsets_outward_either_winding(self):
        from easyboard.design.stitching import grow
        sq = [(0, 0), (10, 0), (10, 10), (0, 10)]
        for ring in (sq, sq[::-1]):
            g = grow(ring, 2)
            self.assertEqual(sorted(g), [(-2, -2), (-2, 12), (12, -2), (12, 12)])

    def test_narrow_floating_strip_gets_no_pour_region(self):
        """两条走线之间放不下过孔、又不碰任何地铜的窄条（ch340-usb-serial 实测 14 × 93 mil）：给出禁止覆铜区去掉它；
        只经地走线连上的窄条不去掉；放得下过孔的孤岛补过孔。"""
        from easyboard.design.stitching import NOPOUR_GROW, classify_islands, plan_islands
        strip = [[(415.5, 373.4), (429.9, 373.4), (429.9, 466.0), (415.5, 466.0)]]
        big = [[(600, 100), (700, 100), (700, 200), (600, 200)]]
        lines = [{"net": "V3", "layer": 1, "x0": 397.4, "y0": 409.6, "x1": 397.4, "y1": 491.8, "width": 8},
                 {"net": "USB_DP", "layer": 1, "x0": 448.0, "y0": 491.8, "x1": 448.0, "y1": 371.7, "width": 8}]
        cu = Copper({}, lines, [], [])
        r = plan_islands([strip, big], [], {}, lines, cu, "GND")
        self.assertEqual(r["need"], [0, 1])
        self.assertEqual([v["island"] for v in r["vias"]], [1])           # 大块补过孔
        self.assertEqual(r["dropped"], [0])                               # 窄条放不下过孔 → 禁止覆铜区
        xs = [p[0] for p in r["noPour"][0]]
        self.assertAlmostEqual(min(xs), 415.5 - NOPOUR_GROW)
        self.assertAlmostEqual(max(xs), 429.9 + NOPOUR_GROW)
        self.assertGreater(min(xs) - 397.4 - 4, 6)                        # 外扩后离两侧走线仍有间距
        # 同样的窄条若有地走线顶到它：已连上，不去掉，复查时单列
        gl = lines + [{"net": "GND", "layer": 1, "x0": 422, "y0": 466, "x1": 422, "y1": 520, "width": 8}]
        r2 = plan_islands([strip], [], {}, gl, Copper({}, gl, [], []), "GND")
        self.assertEqual(r2["dropped"], [])
        self.assertEqual(classify_islands([strip], [], {}, gl, "GND"), ([0], []))
        self.assertEqual(classify_islands([strip], [], {}, lines, "GND"), ([], [0]))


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


class IslandRoundsTest(unittest.TestCase):
    """去孤岛多轮：去掉一块后重新铺铜又冒出新的，再去一轮；没有新孤岛时停（编辑器用假会话代替）。"""

    def test_new_island_after_first_round_is_removed_too(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from easyboard import pipeline as P
        from easyboard.eda import cli as ecli

        def ring(x0, y0, x1, y1):           # 铜皮轮廓，单位 10 mil（编辑器 complexPolygon）
            return [[x0 / 10, y0 / 10, "L", x1 / 10, y0 / 10, x1 / 10, y1 / 10, x0 / 10, y1 / 10]]
        main = {"layer": 1, "polygon": ring(20, 20, 380, 120)}          # 含地焊盘的大块
        strip_a = {"layer": 1, "polygon": ring(200, 200, 214, 290)}     # 窄条（放不下过孔、不碰地铜）
        strip_b = {"layer": 1, "polygon": ring(300, 200, 314, 290)}     # 去掉 A 后冒出的新窄条
        calls = []

        class Sess:
            def invoke(self, name, args, timeout):
                if name == "pcb_silk":                      # 丝印位号：原样读回
                    return {"done": [{k: i[k] for k in ("ref", "x", "y", "fontSize", "lineWidth", "rotation")} | {"visible": i["visible"]}
                                     for i in args["items"]], "saved": True}
                calls.append(args)
                n = len(calls)
                fills = [main, strip_a] if n == 1 else ([main, strip_b] if n == 2 else [main])
                return {"fills": fills, "vias": [], "drc": {"groups": [],"violationCount":0}, "regions": len(args.get("noPour") or []),
                        "regionIds": [f"r{n}"] if args.get("noPour") else [], "regionsCleared": 0}
        pads = {"U1": {"pads": [pad("1", 100, 70, "GND")]}}
        rp = {"groundNet": "GND", "pours": {"pours": []}, "groundVias": {"vias": []}, "slots": [], "direct": {"tracks": []}}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ecli, "state_dir", lambda: Path(d)), \
                mock.patch.object(P, "remember_no_pour", lambda *a: None), mock.patch.object(P, "no_pour_ids", lambda *a: []):
            log = P.RunLog(Path(d), "t")
            report = {}
            P.run_stitch(Sess(), log, report, None, pads, (400, 300), rp, {"lines": [], "vias": []})
        self.assertEqual(len(calls), 3)                               # 第一次补缝合孔，之后两轮去孤岛
        self.assertEqual(report["stitching"]["islandsRemoved"], 2)
        self.assertEqual(report["stitching"]["islandRounds"], 2)
        self.assertEqual(report["stitching"]["islandsLeft"], 0)
        self.assertTrue(calls[1]["noPour"] and calls[2]["noPour"])


class SilkTest(unittest.TestCase):
    """丝印位号：放在自己器件旁边，不上焊盘、不进别的器件外框；字高线宽取工艺表；放不下才隐藏。"""

    def test_designators_beside_parts_and_clear_of_pads(self):
        from easyboard.design.silk import check_designators, plan_designators
        pads = {"U1": {"pads": [pad(str(i), 300 + 50 * i, 300, "S", 24, 60) for i in range(4)]},
                "C1": {"pads": [pad("1", 300, 500, "3V3"), pad("2", 340, 500, "GND")]}}
        fab = {"minTextHeight": 1.0, "minLineWidth": 0.15, "padToSilk": 0.15}
        r = plan_designators(pads, [], (800, 800), fab)
        got = {i["ref"]: i for i in r["items"]}
        self.assertEqual(r["hidden"], [])
        self.assertTrue(all(i["visible"] for i in r["items"]))
        self.assertAlmostEqual(got["U1"]["fontSize"], 1.0 / 0.0254, places=1)    # 字高 1.0 mm（工艺表）
        self.assertEqual(check_designators(r["items"], pads, [], (800, 800), fab), [])
        self.assertGreater(got["U1"]["y"], 330)                                     # 外框上方优先

    def test_no_room_hides_instead_of_covering_pads(self):
        from easyboard.design.silk import plan_designators
        # 板子只比器件大一点：四周和本体上都放不下，宁可隐藏也不压焊盘
        pads = {"R1": {"pads": [pad("1", 30, 30, "A", 30, 30), pad("2", 70, 30, "B", 30, 30)]}}
        r = plan_designators(pads, [], (100, 60), {"minTextHeight": 1.0, "minLineWidth": 0.15, "padToSilk": 0.15})
        self.assertEqual(r["hidden"], ["R1"])


class SilkReadbackTest(unittest.TestCase):
    """丝印位号读回逐个比对：没读回、位置或字号与计划不符时这一步不通过（不能只核对读回到的那部分）。"""

    def run_silk(self, mutate):
        import tempfile
        from pathlib import Path
        from easyboard import pipeline as P

        class Sess:
            def invoke(self, name, args, timeout):
                done = [{k: i[k] for k in ("ref", "x", "y", "fontSize", "lineWidth", "rotation")} | {"visible": i["visible"]} for i in args["items"]]
                return {"done": mutate(done), "saved": True, "missing": [], "errors": []}
        pads = {"U1": {"pads": [pad("1", 300, 300, "A"), pad("2", 360, 300, "B")]},
                "R1": {"pads": [pad("1", 300, 500, "A"), pad("2", 340, 500, "B")]}}
        with tempfile.TemporaryDirectory() as d:
            log, report = P.RunLog(Path(d), "t"), {}
            try:
                P.run_silk(Sess(), log, report, pads, [], (800, 800))
                return True, report["silk"]["problems"]
            except P.StepFailed as e:
                return False, str(e)

    def test_exact_readback_passes(self):
        ok, problems = self.run_silk(lambda done: done)
        self.assertTrue(ok, problems)

    def test_missing_or_moved_readback_fails(self):
        ok, msg = self.run_silk(lambda done: done[:1])                                   # 少读回一个
        self.assertFalse(ok)
        self.assertIn("没有读回", msg)
        ok, msg = self.run_silk(lambda done: [{**done[0], "x": done[0]["x"] + 20}] + done[1:])   # 位置不对
        self.assertFalse(ok)
        self.assertIn("读回与计划不符", msg)

