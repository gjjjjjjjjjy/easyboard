"""电源入口一类问题的通用解法：槽孔进障碍物（slots）、排布预留出线走廊（P8）、入口不受长度上限（R7）、网格寻路（R8）。"""
import json
import math
import unittest
from pathlib import Path

from easyboard.design import direct_route as D
from easyboard.design.maze import route as maze_route
from easyboard.design.slots import board_slots, fit, parse_path

FIX = Path(__file__).parent / "fixtures" / "entry"


class SlotTest(unittest.TestCase):
    def test_parse_circle_and_polygon(self):
        sh = parse_path([["CIRCLE", 114.17, 47.465, 11.811], [0, 0, "L", 10, 0, 10, 5, 0, 5]])
        self.assertEqual(sh[0], {"kind": "circle", "c": (114.17, 47.465), "r": 11.811})
        self.assertEqual(sh[1]["kind"], "poly")
        self.assertEqual(len(sh[1]["pts"]), 4)

    def test_parse_unnested_single_shape(self):
        """封装源码里单个形状的 path 可以不嵌套（滑动开关 MSK12C02 的定位孔），不能读成空。"""
        self.assertEqual(parse_path(["CIRCLE", 59.06, -21.655, 17.717]), [{"kind": "circle", "c": (59.06, -21.655), "r": 17.717}])
        poly = parse_path([7.876, -78.74, "L", 59.057, -78.74, 59.057, -141.732, 7.876, -141.732, 7.876, -78.74])
        self.assertEqual(poly[0]["kind"], "poly")
        self.assertEqual(len(poly[0]["pts"]), 5)

    def test_fit_recovers_rotation_and_mirror(self):
        fp = [(0, 0), (100, 0), (0, 50)]
        for ang, mirror in ((0, False), (90, False), (270, False), (90, True)):
            c, s = round(math.cos(math.radians(ang))), round(math.sin(math.radians(ang)))
            board = [((-x if mirror else x) * c - y * s + 300, (-x if mirror else x) * s + y * c + 400) for x, y in fp]
            t = fit(fp, board)
            self.assertLess(t["residual"], 1e-6, (ang, mirror))
            self.assertEqual(t["mirror"], mirror)

    def test_usb_c_locating_holes_from_real_footprint(self):
        """USB-C（TYPE-C-31-M-12）封装源码里的两个定位孔，按焊盘拟合换算到板上（ch340-usb3v3 的实际摆放）。"""
        data = json.loads((FIX / "typec_slots.json").read_text(encoding="utf-8"))
        pads = json.loads((FIX / "typec_board_pads.json").read_text(encoding="utf-8"))
        slots, notes = board_slots(pads, data)
        self.assertEqual(notes, [])
        self.assertEqual(sorted((round(s["c"][0], 1), round(s["c"][1], 1)) for s in slots), [(248.7, 495.8), (248.7, 724.2)])

    def test_obstacles_reject_track_through_slot(self):
        slots = [{"ref": "J1", "kind": "circle", "c": (100.0, 100.0), "r": 11.811}]
        obs = D.Obstacles({}, (500, 500), [], "GND", slots=slots)
        self.assertIn("槽孔", obs.clear("5V", [(60, 100), (140, 100)], 20))
        self.assertIsNone(obs.clear("5V", [(60, 160), (140, 160)], 20))


class MazeTest(unittest.TestCase):
    def test_routes_around_a_blocking_pad_and_is_deterministic(self):
        pads = {"U1": {"pads": [{"num": "1", "x": 100, "y": 100, "w": 20, "h": 20, "rot": 0, "net": "5V"},
                                 {"num": "2", "x": 300, "y": 100, "w": 20, "h": 20, "rot": 0, "net": "5V"}]},
                "X1": {"pads": [{"num": "1", "x": 200, "y": 100, "w": 40, "h": 120, "rot": 0, "net": "GND"}]}}
        obs = D.Obstacles(pads, (500, 400), [], "GND")
        box_b = D.pad_box(pads["U1"]["pads"][1])
        pa = maze_route(obs, "5V", (100, 100), (300, 100), box_b, 20)
        pb = maze_route(obs, "5V", (100, 100), (300, 100), box_b, 20)
        self.assertIsNotNone(pa)
        self.assertEqual(pa, pb)
        a = [pt for q, w in pa for pt in q]
        self.assertTrue(all(obs.clear("5V", q, w) is None for q, w in pa))
        self.assertTrue(all(abs(p[0] - q[0]) < 1e-6 or abs(p[1] - q[1]) < 1e-6 or abs(abs(p[0] - q[0]) - abs(p[1] - q[1])) < 1e-6
                            for p, q in zip(a, a[1:])))          # 只有横、竖、45°
        self.assertTrue(all(not D._turn_exceeds_45(p, q, r) for p, q, r in zip(a, a[1:], a[2:])))
        diagonals = [math.dist(p, q) for p, q in zip(a, a[1:]) if p[0] != q[0] and p[1] != q[1]]
        self.assertTrue(diagonals)
        self.assertGreaterEqual(min(diagonals), 20)

    def test_approaches_existing_track_without_right_angle_before_join(self):
        obs = D.Obstacles({}, (400, 300), [], "GND")
        target = {"seg": ((155, 104), (300, 104), 5)}
        pieces = maze_route(obs, "5V", (100, 100), (200, 104), (195, 99, 205, 109), 10, targets=[target])
        self.assertEqual(len(pieces), 1)
        points, width = pieces[0]
        self.assertEqual(points[-1][1], 104)
        self.assertIsNone(obs.clear("5V", points, width))
        self.assertTrue(all(not D._turn_exceeds_45(p, q, r) for p, q, r in zip(points, points[1:], points[2:])))

    def test_new_branch_reuses_source_copper_without_drawing_it_again(self):
        obs = D.Obstacles({}, (400, 300), [], "GND")
        trunk = ((100, 100), (200, 100))
        obs.add("5V", list(trunk), 10)
        pieces = maze_route(obs, "5V", (100, 100), (250, 100), (245, 95, 255, 105), 10, source_segments=[trunk])
        self.assertEqual(pieces, [([(200, 100), (250, 100)], 10)])

    def test_new_branch_reuses_centerline_intersection_between_grid_points(self):
        obs = D.Obstacles({}, (400, 300), [], "GND")
        trunk = ((107, 90), (127, 110))
        obs.add("5V", list(trunk), 10)
        pieces = maze_route(obs, "5V", (100, 100), (250, 100), (245, 95, 255, 105), 10, source_segments=[trunk])
        self.assertEqual(pieces, [([(117, 100), (250, 100)], 10)])

    def test_no_path_returns_none(self):
        pads = {"U1": {"pads": [{"num": "1", "x": 100, "y": 100, "w": 20, "h": 20, "rot": 0, "net": "5V"},
                                 {"num": "2", "x": 300, "y": 100, "w": 20, "h": 20, "rot": 0, "net": "5V"}]},
                "W": {"pads": [{"num": "1", "x": 200, "y": 200, "w": 30, "h": 400, "rot": 0, "net": "GND"}]}}
        obs = D.Obstacles(pads, (400, 400), [], "GND")
        self.assertIsNone(maze_route(obs, "5V", (100, 100), (300, 100), D.pad_box(pads["U1"]["pads"][1]), 20, margin=150))


class EntryRuleTest(unittest.TestCase):
    def test_prefers_diagonal_at_both_pads_when_spacing_allows(self):
        pads = {"R1": {"pads": [{"num": "1", "x": 200, "y": 140, "w": 20, "h": 20, "net": "SIG"}]},
                "U1": {"pads": [{"num": "1", "x": 100, "y": 100, "w": 20, "h": 20, "net": "SIG"}]}}
        tracks = D.plan_direct(pads, (400, 350), {"SIG": {"kind": "signal", "widthMil": 8}}, None)["tracks"]
        self.assertEqual(len(tracks), 1)
        points = tracks[0]["points"]
        self.assertEqual(points, [[200, 140], [180, 120], [120, 120], [100, 100]])

    def test_connector_escape_and_following_shape_have_no_right_angle_between_them(self):
        obs = D.Obstacles({}, (400, 400), [], "GND")
        edge = {"net": "5V", "a": (100, 100), "b": (155, 200), "escA": ((1, 0), 20), "escB": None}
        candidates = D._stub_candidates(edge, 10, obs)
        self.assertTrue(candidates)
        for _, _, _, _, points in candidates:
            self.assertTrue(all(not D._turn_exceeds_45(p, q, r) for p, q, r in zip(points, points[1:], points[2:])))

    def test_power_entry_from_connector_is_rank_zero_and_not_length_limited(self):
        pads = {"J1": {"pads": [{"num": "1", "x": 50, "y": 100, "w": 50, "h": 24, "rot": 0, "net": "5V"},
                                 {"num": "2", "x": 50, "y": 300, "w": 50, "h": 24, "rot": 0, "net": "GND"}]},
                "C1": {"pads": [{"num": "1", "x": 450, "y": 420, "w": 20, "h": 20, "rot": 0, "net": "5V"},
                                 {"num": "2", "x": 450, "y": 460, "w": 20, "h": 20, "rot": 0, "net": "GND"}]}}
        props = {"5V": {"kind": "power", "widthMil": 20}, "GND": {"kind": "ground", "widthMil": 20}}
        r = D.plan_direct(pads, (600, 600), props, "GND")
        five = [t for t in r["tracks"] if t["net"] == "5V"]
        self.assertEqual(len(five), 1)                       # 约 13 mm、带拐角：旧规则（夹角 ≤ 8 mm）会交给引擎
        self.assertTrue(five[0]["entry"])
        self.assertEqual(r["left"], [])

    def test_placement_reserves_entry_corridor(self):
        from easyboard.design import pcb_place as P
        b = P.Board(1000, 1000, nets={"R2": {"CC2", "GND"}, "C1": {"5V", "GND"}})
        b.keep["J1.A4B9"] = ((100, 90, 160, 110), "5V")
        self.assertFalse(b.fits("R2", (120, 105, 150, 130)))   # 其他网络（CC 下拉电阻）不能挡在 VBUS 前面
        self.assertTrue(b.fits("R2", (120, 140, 150, 170)))
        self.assertTrue(b.fits("C1", (120, 95, 150, 105)))     # 同网络的输入电容可以正对 VBUS 放
        self.assertTrue(b.fits("J1", (120, 95, 150, 105)))     # 连接器自己的走廊不挡它自己


class BridgeLinkTeardropTest(unittest.TestCase):
    """R9 连接器同网络电源脚底层桥接、R10 地焊盘就近直连、泪滴。"""

    def usb_like(self):
        # 竖排的连接器焊盘：两组 5V 被中间的信号脚隔开，信号脚各有一条横向出线（顶层无法不交叉地连通两组 5V）
        pads = {"J1": {"pads": [{"num": str(i), "x": 100, "y": 100 + 40 * i, "w": 50, "h": 12, "rot": 0,
                                 "net": {0: "5V", 5: "5V", 6: "GND"}.get(i, f"S{i}")} for i in range(7)]
                       + [{"num": "SH", "x": 60, "y": 380, "w": 40, "h": 40, "rot": 0, "net": "GND", "tht": True}]}}
        props = {"5V": {"kind": "power", "widthMil": 20}, "GND": {"kind": "ground", "widthMil": 20}}
        props.update({f"S{i}": {"kind": "signal", "widthMil": 8} for i in range(1, 5)})
        lines = [{"x0": 100, "y0": 100 + 40 * i, "x1": 400, "y1": 100 + 40 * i, "width": 8, "net": f"S{i}"} for i in range(1, 5)]
        return pads, props, lines

    def test_split_power_pins_bridged_on_bottom(self):
        pads, props, lines = self.usb_like()
        r = D.plan_direct(pads, (600, 600), props, "GND", existing=lines)
        bottom = [t for t in r["tracks"] if t["layer"] == 2]
        self.assertEqual(len(bottom), 1)
        self.assertEqual(len(r["vias"]), 2)
        self.assertTrue(all(v["x"] > 125 + 8 for v in r["vias"]))            # 过孔在焊盘端头之外（出线走廊里）
        self.assertNotIn(("J1.0", "J1.5"), {(l["from"], l["to"]) for l in r["left"]})

    def test_ground_pad_linked_to_nearby_through_hole_pad(self):
        pads, props, _ = self.usb_like()
        links, linked = D.plan_ground_links(pads, (600, 600), "GND")
        self.assertEqual(linked, {"J1.6"})
        self.assertEqual(links[0]["to"], "J1.SH")
        from easyboard.design.ground import plan_ground_vias
        gv = plan_ground_vias(pads, (600, 600), "GND", skip_pads=linked)
        self.assertFalse([v for v in gv["vias"] if v["pin"] == "6"])          # 已直连的不再打过孔

    def test_teardrops_fit_or_are_skipped(self):
        from easyboard.design.teardrop import plan_teardrops
        pads = {"U1": {"pads": [{"num": "1", "x": 100, "y": 100, "w": 60, "h": 60, "rot": 0, "net": "5V"}]},
                "C1": {"pads": [{"num": "1", "x": 400, "y": 100, "w": 60, "h": 60, "rot": 0, "net": "5V"},
                                {"num": "2", "x": 100, "y": 160, "w": 40, "h": 20, "rot": 0, "net": "GND"}]}}
        track = {"net": "5V", "layer": 1, "width": 10, "from": "U1.1", "to": "C1.1", "points": [[100, 100], [400, 100]]}
        obs = D.Obstacles(pads, (600, 600), [], "GND", existing=[{"x0": 100, "y0": 100, "x1": 400, "y1": 100, "width": 10, "net": "5V"}])
        tds = plan_teardrops([track], pads, obs)["items"]
        self.assertEqual(sorted(t["kind"] for t in tds), ["焊盘入口", "焊盘入口"])
        for t in tds:                                                           # 底宽不超过 2 × 线宽，且离 GND 焊盘有间距
            self.assertIsNone(obs.clear("5V", [t["poly"][0], t["poly"][-1]], 0.2))
        # 先细后粗：同一连接两段，宽度不同、首尾相接
        neck = [{"net": "5V", "layer": 1, "width": 8, "from": "U1.1", "to": "C1.1", "points": [[100, 300], [160, 300]]},
                {"net": "5V", "layer": 1, "width": 20, "from": "U1.1", "to": "C1.1", "points": [[160, 300], [400, 300]]}]
        kinds = [t["kind"] for t in plan_teardrops(neck, {}, D.Obstacles({}, (600, 600), [], "GND"))["items"]]
        self.assertEqual(kinds, ["先细后粗"])
        # 何时加：高速 / 差分不加；线宽接近焊盘宽不加；通孔焊盘加
        from easyboard.design.clearance import teardrop_wanted
        self.assertFalse(teardrop_wanted("USB_DP", 8, {"tht": False}, 30)[0])
        self.assertFalse(teardrop_wanted("5V", 20, {"tht": False}, 24)[0])
        self.assertTrue(teardrop_wanted("5V", 20, {"tht": True}, 24)[0])
        self.assertTrue(teardrop_wanted("3V3", 10, {"tht": False}, 60)[0])



class PlacementCheckTest(unittest.TestCase):
    """排布检查与排布引擎同一个标准，规格里用 atMm 指定坐标的器件同样要满足（2026-12-07 ch340-3v3-mini：C3 离 U1 焊盘 0.19 mm 也通过了）。"""

    def spec(self):
        from easyboard.design.spec import DesignSpec
        return DesignSpec.from_dict({
            "project": {"name": "t", "board": "b"}, "board": {"widthMm": 20, "heightMm": 20},
            "parts": [{"ref": "J1", "lcsc": "C1"}, {"ref": "U1", "lcsc": "C2"}, {"ref": "R1", "lcsc": "C3"}],
            "nets": {"5V": ["J1.1", "U1.1"], "GND": ["J1.2", "U1.2", "R1.2"], "SIG": ["U1.3", "R1.1"]},
            "netProps": {"5V": {"voltageV": 5, "currentMa": 100}}})

    def pads(self, r1_at):
        pad = lambda n, x, y, net, w=24, h=24: {"num": n, "x": x, "y": y, "w": w, "h": h, "rot": 0, "net": net}
        return {"J1": {"pads": [pad("1", 40, 300, "5V", 60, 24), pad("2", 40, 400, "GND", 60, 24)]},
                "U1": {"pads": [pad("1", 400, 300, "5V"), pad("2", 400, 340, "GND"), pad("3", 400, 380, "SIG")]},
                "R1": {"pads": [pad("1", r1_at[0], r1_at[1], "SIG"), pad("2", r1_at[0] + 40, r1_at[1], "GND")]}}

    def rules(self, r1_at):
        from easyboard.design.pcb_place import check_pcb
        plan = {"main": "U1", "placements": [{"ref": "J1", "edge": "left"}], "decapPairs": {}}
        return {r["id"]: r for r in check_pcb(self.pads(r1_at), (787, 787), self.spec(), plan)["rules"]}

    def test_part_too_close_to_chip_pins_fails(self):
        self.assertTrue(self.rules((500, 600))["P6b"]["ok"])
        bad = self.rules((440, 380))["P6b"]                          # R1 焊盘离 U1.3 只有 16 mil（0.4 mm）
        self.assertFalse(bad["ok"])
        self.assertIn("R1–U1", bad["detail"][0])

    def test_other_net_part_in_power_entry_corridor_fails(self):
        r = self.rules((110, 300))["P8"]                              # R1（SIG / GND）正挡在 J1.1（5V）前面
        self.assertFalse(r["ok"])
        self.assertIn("R1 挡在 J1.1", r["detail"][0])
        self.assertTrue(self.rules((500, 600))["P8"]["ok"])


class PolicyDocTest(unittest.TestCase):
    def test_skill_spacing_table_matches_code(self):
        from easyboard.design.clearance import policy_rows
        text = (Path(__file__).resolve().parents[1] / "easyboard/skills/easyboard/references/layout-rules.md").read_text(encoding="utf-8")
        for a, b, c in policy_rows():
            self.assertIn(f"| {a} | {b} | {c} |", text, a)


if __name__ == "__main__":
    unittest.main()
