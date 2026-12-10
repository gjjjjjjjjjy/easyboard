"""P2 板边器件：连接器之外，开关 / 按键、天线和写了 edge 的器件也放到板边，并由 check_pcb 核对距板边距离。"""
import json
import unittest
from pathlib import Path

from easyboard.design.pcb_place import EDGE_NORMAL, MIL, check_pcb, edge_kind, pads_from_plan, plan_pcb
from easyboard.design.route_plan import load_footprints
from easyboard.design.spec import DesignSpec

ROOT = Path(__file__).resolve().parents[1]

# 侧拨开关 MSK12C02 的封装焊盘（555-breathe 实测读回）：1–3 脚一排在一条长边，4 脚是四个固定脚
SLIDE_SWITCH = [
    {"num": "1", "dx": -88.6, "dy": 66.9, "rot": 90, "w": 60, "h": 23.6, "tht": False},
    {"num": "2", "dx": 29.5, "dy": 66.9, "rot": 90, "w": 60, "h": 23.6, "tht": False},
    {"num": "3", "dx": 88.6, "dy": 66.9, "rot": 90, "w": 60, "h": 23.6, "tht": False},
    {"num": "4", "dx": -141.7, "dy": 23.6, "rot": 180, "w": 47.2, "h": 27.6, "tht": False},
    {"num": "4", "dx": -141.7, "dy": -66.9, "rot": 180, "w": 47.2, "h": 27.6, "tht": False},
    {"num": "4", "dx": 141.7, "dy": -66.9, "rot": 180, "w": 47.2, "h": 27.6, "tht": False},
    {"num": "4", "dx": 141.7, "dy": 23.6, "rot": 180, "w": 47.2, "h": 27.6, "tht": False},
]


def board_with_switch(hints: dict | None = None):
    """stm32-min 加一颗侧拨开关 SW1：1 脚接地，2 脚接 U1.10（按键输入）。"""
    data = json.loads((ROOT / "examples/stm32-min/spec.json").read_text(encoding="utf-8"))
    data["parts"].append({"ref": "SW1", "lcsc": "C47020936"})
    data["nets"]["GND"].append("SW1.1")
    data["nets"]["KEY"] = ["U1.10", "SW1.2"]
    data["noConnect"] = ["SW1.3"]
    if hints:
        data.setdefault("pcb", {})["placement"] = hints
    spec = DesignSpec.from_dict(data)
    fps, direction = load_footprints(ROOT / "tests/fixtures/stm32-min.footprints.json")
    net_of = {pin: net for net, ends in spec.nets.items() for pin in ends}
    fps["SW1"] = {"primitiveId": "sw1", "pads": [{**p, "net": net_of.get(f"SW1.{p['num']}", "")} for p in SLIDE_SWITCH]}
    return spec, fps, direction


class EdgeKindTest(unittest.TestCase):
    def test_recognised_by_whole_letter_prefix(self):
        smd = {"pads": [{"tht": False}, {"tht": False}]}
        tht = {"pads": [{"tht": True}, {"tht": True}]}
        self.assertEqual(edge_kind("J1", smd), "connector")
        self.assertEqual(edge_kind("USB2", smd), "connector")
        self.assertEqual(edge_kind("X1", tht), "connector")          # 焊盘全是通孔
        self.assertEqual(edge_kind("SW1", smd), "operator")
        self.assertEqual(edge_kind("SW2", tht), "operator")         # 通孔按键仍按开关处理
        self.assertEqual(edge_kind("KEY1", smd), "operator")
        self.assertEqual(edge_kind("ANT1", smd), "antenna")
        self.assertIsNone(edge_kind("SH1", smd))                    # 屏蔽罩不是开关
        self.assertIsNone(edge_kind("K1", smd))                     # K 常指继电器
        self.assertIsNone(edge_kind("LED1", smd))
        self.assertEqual(edge_kind("LED1", smd, {"edge": "top"}), "hint")


class EdgePlacementTest(unittest.TestCase):
    def check(self, spec, fps, direction):
        size = tuple(mm * MIL for mm in spec.board_mm)
        plan = plan_pcb(spec, fps, size, direction)
        res = check_pcb(pads_from_plan(fps, plan), tuple(plan["boardMil"]), spec, plan)
        self.assertTrue(res["ok"], [r for r in res["rules"] if not r["ok"]])
        return plan, res, {p["ref"]: p for p in plan["placements"]}

    def test_switch_goes_to_an_edge_with_its_pins_inward(self):
        spec, fps, direction = board_with_switch()
        plan, res, by = self.check(spec, fps, direction)
        sw = by["SW1"]
        self.assertIn("开关 / 按键靠", sw["rule"])
        self.assertIn("edge", sw)
        p2 = next(r for r in res["rules"] if r["id"] == "P2" and r["rule"].startswith("SW1"))
        self.assertLessEqual(p2["detail"], 3)
        # 接线的一排焊盘朝板内：它离板边比器件中心远（拨杆一侧朝板外）
        nx, ny = EDGE_NORMAL[sw["edge"]]
        pads = pads_from_plan(fps, plan)["SW1"]["pads"]
        wired = [q for q in pads if q["num"] in ("1", "2")]
        outward = sum(q["x"] * nx + q["y"] * ny for q in wired) / len(wired)
        self.assertLess(outward, sw["x"] * nx + sw["y"] * ny - 20)

    def test_edge_hint_applies_to_any_part(self):
        spec, fps, direction = board_with_switch()
        _, _, by = self.check(spec, fps, direction)
        self.assertNotIn("edge", by["LED1"])                       # 没写 edge 的指示灯照常靠限流电阻
        spec, fps, direction = board_with_switch({"LED1": {"edge": "top"}})
        _, res, by = self.check(spec, fps, direction)
        self.assertEqual(by["LED1"]["edge"], "top")
        self.assertIn("按提示靠top板边", by["LED1"]["rule"])
        p2 = next(r for r in res["rules"] if r["id"] == "P2" and r["rule"].startswith("LED1"))
        self.assertLessEqual(p2["detail"], 3)


    def test_panel_board_honours_every_edge(self):
        _, templates, direction = board_with_switch()
        edges = {"SW1": "left", "H1": "right"}
        data = {
            "project": {"name": "panel-switch"},
            "parts": [{"ref": "SW1", "lcsc": "C47020936"}, {"ref": "H1", "lcsc": "C492404"}],
            "nets": {"GND": ["SW1.1", "H1.1"], "KEY": ["SW1.2", "H1.2"]},
            "noConnect": ["SW1.3", "H1.3", "H1.4"],
            "pcb": {"placement": {ref: {"edge": edge} for ref, edge in edges.items()}},
        }
        for board in ({"widthMm": 30, "heightMm": 20}, {"auto": True}):
            with self.subTest(board=board):
                spec = DesignSpec.from_dict({**data, "board": board})
                pins = spec.pins_by_ref()
                fps = {
                    ref: {
                        **templates[ref],
                        "pads": [{**pad, "net": pins[ref].get(pad["num"], "")} for pad in templates[ref]["pads"]],
                    }
                    for ref in edges
                }
                _, result, by_ref = self.check(spec, fps, direction)
                self.assertEqual({ref: part.get("edge") for ref, part in by_ref.items()}, edges)
                edge_rules = {r["rule"].split()[0] for r in result["rules"] if r["id"] == "P2"}
                self.assertEqual(edge_rules, set(edges))



class EdgeClearanceTest(unittest.TestCase):
    def test_occupied_right_edge_uses_space_below_connector_without_recessing(self):
        from easyboard.design.pcb_place import Board, _edge_site, CLEAR
        from easyboard.design.spec import SpecError
        board = Board(900, 300)
        board.rects["J2"] = (780, 140, 880, 290)
        box = (-50, -45, 50, 45)
        x, y = _edge_site(board, "J3", 830, 210, box, "right")
        self.assertEqual(x, 830)
        self.assertLessEqual(y + 45 + CLEAR, 140)
        board.rects["J4"] = (780, 0, 880, 160)
        with self.assertRaisesRegex(SpecError, "J3.*right"):
            _edge_site(board, "J3", 830, 210, box, "right")

    def test_multiple_auto_edge_connectors_share_a_face(self):
        _, templates, direction = board_with_switch()
        data = {"project": {"name": "panel-dual-port"}, "board": {"auto": True, "marginMm": 1},
                "parts": [{"ref": ref, "lcsc": "C492404"} for ref in ("H1", "H2", "H3")],
                "nets": {"GND": ["H1.1", "H2.1", "H3.1"], "SIG": ["H1.2", "H2.2", "H3.2"]},
                "noConnect": [f"{ref}.{n}" for ref in ("H1", "H2", "H3") for n in (3, 4)],
                "pcb": {"placement": {"H1": {"edge": "left"}, "H2": {"edge": "right"}, "H3": {"edge": "right"}}}}
        spec = DesignSpec.from_dict(data)
        pins = spec.pins_by_ref()
        fps = {ref: {**templates["H1"], "pads": [{**p, "net": pins[ref].get(p["num"], "")}
                                                   for p in templates["H1"]["pads"]]} for ref in pins}
        plan = plan_pcb(spec, fps, (0, 0), direction)
        pads = pads_from_plan(fps, plan)
        rules = check_pcb(pads, tuple(plan["boardMil"]), spec, plan)["rules"]
        self.assertTrue(all(r["ok"] for r in rules if r["id"] in ("P2", "P6a", "P6b")), rules)
        self.assertAlmostEqual(pads["H2"]["x"], pads["H3"]["x"], places=1)



class AdjacentQfnDecouplingTest(unittest.TestCase):
    def test_adjacent_supply_pads_both_have_legal_local_capacitors(self):
        # RP2040 0.4 mm 引脚节距，北侧 U1.44/.48/.49 和东北角 U1.42 是同一小范围内的供电脚。
        refs = dict(C4=44,C6=1,C7=10,C8=22,C9=33,C10=42,C11=49,C12=48)
        data={"project":{"name":"qfn-decoupling"},"board":{"widthMm":45,"heightMm":40},
              "parts":[{"ref":"U1","lcsc":"C2040"}]+[{"ref":c,"lcsc":"C1525"} for c in refs],
              "pcb":{"placement":{c:{"near":f"U1.{j}"} for c,j in refs.items()}},
              "nets":{"3V3":[f"U1.{j}" for j in refs.values()]+[c+".1" for c in refs],
                      "GND":["U1.57"]+[c+".2" for c in refs]}}
        spec=DesignSpec.from_dict(data)
        pads=[]
        for i in range(56):
            u=round(102.4-(i%14)*15.75,1)
            dx,dy,rot=((-134.8,u,0),(-u,-134.8,90),(134.8,-u,180),(u,134.8,270))[i//14]
            pads.append(dict(num=str(i+1),dx=dx,dy=dy,rot=rot,w=33.5,h=7.9,tht=False,
                             net="3V3" if i+1 in refs.values() else ""))
        pads.append(dict(num="57",dx=0,dy=0,rot=0,w=122,h=122,tht=False,net="GND"))
        fps={"U1":{"primitiveId":"ic","pads":pads}}
        for c in refs:
            fps[c]={"primitiveId":c,"pads":[dict(num=str(i),dx=x,dy=0,rot=0,w=19.7,h=21.3,net=net,tht=False)
                                               for i,x,net in [(1,-16.5,"3V3"),(2,16.5,"GND")]]}
        size=tuple(mm*MIL for mm in spec.board_mm)
        plan=plan_pcb(spec,fps,size,"ccw")
        result=check_pcb(pads_from_plan(fps,plan),size,spec,plan)
        self.assertTrue(result["ok"],[r for r in result["rules"] if not r["ok"]])
        self.assertEqual(len([r for r in result["rules"] if r["id"]=="P3"]),8)


if __name__ == "__main__":
    unittest.main()
