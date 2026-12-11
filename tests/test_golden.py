"""回归（golden）测试：同样的规格与封装焊盘，离线算出的排布与布线计划必须与存档一致。

存档在 tests/golden/*.plan.json。规则有意修改后重新生成：
  python3 -m easyboard plan examples/<名>/spec.json --footprints tests/fixtures/<名>.footprints.json --out tests/golden/<名>.plan.json
决定（位号、形状、连接、规则结果、铺铜、引擎参数）逐项相等；坐标允许 0.5 mil 的浮点误差。
"""
import json
import unittest
from pathlib import Path

from easyboard.design.lint import lint
from easyboard.design.netclass import reference_ground
from easyboard.design.pcb_place import MIL, check_pcb, pads_from_plan, plan_pcb
from easyboard.design.route_plan import load_footprints, plan_offline
from easyboard.design.spec import DesignSpec, SpecError

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ("stm32-min", "stm32-ldo", "ch340-usb-serial")


def close(a, b, tol=0.5, path="") -> list[str]:
    """递归比较；数值允许 tol 误差，返回不一致的位置。"""
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            return [f"{path}: 键不同 {sorted(set(a) ^ set(b))}"]
        return [d for k in a for d in close(a[k], b[k], tol, f"{path}.{k}")]
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: 长度 {len(a)} ≠ {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in close(x, y, tol, f"{path}[{i}]")]
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return [] if abs(a - b) <= tol else [f"{path}: {a} ≠ {b}"]
    return [] if a == b else [f"{path}: {a!r} ≠ {b!r}"]


class GoldenTest(unittest.TestCase):
    def test_plans_match_golden(self):
        for name in EXAMPLES:
            spec = DesignSpec.load(ROOT / f"examples/{name}/spec.json")
            fps, direction = load_footprints(ROOT / f"tests/fixtures/{name}.footprints.json")
            out = plan_offline(spec, fps, direction, "chamfer45", 8.0)
            out.pop("pads")
            got = json.loads(json.dumps(out, ensure_ascii=False, sort_keys=True))
            want = json.loads((ROOT / f"tests/golden/{name}.plan.json").read_text(encoding="utf-8"))
            diff = close(got, want)
            self.assertEqual(diff, [], f"{name}: 与存档不一致（前 10 处）{diff[:10]}")

    def test_full_offline_plan_names_both_overlapping_parts(self):
        data=json.loads((ROOT/"examples/stm32-min/spec.json").read_text())
        data["board"]={"widthMm":32,"heightMm":32}
        data["pcb"]={"placement":{"LED1":{"atMm":[8,8]},"R1":{"atMm":[8,8]}}}
        spec=DesignSpec.from_dict(data)
        fps,direction=load_footprints(ROOT/"tests/fixtures/stm32-min.footprints.json")
        result=plan_offline(spec,fps,direction)
        failed=[r for r in result["rules"] if not r["ok"]]
        self.assertTrue(any("LED1" in str(r["detail"]) and "R1" in str(r["detail"]) for r in failed))

    def test_previous_footprint_capture_preserves_geometry_but_uses_current_connections(self):
        from easyboard.design.route_plan import spec_footprints
        data = json.loads((ROOT / "examples/stm32-min/spec.json").read_text())
        fps, direction = load_footprints(ROOT / "tests/fixtures/stm32-min.footprints.json")
        old = DesignSpec.from_dict(data)
        source, dest = "LED_K", "BOOT0"
        a, b = data["nets"][source][0], data["nets"][dest][0]
        data["nets"][source][0], data["nets"][dest][0] = b, a
        spec = DesignSpec.from_dict(data)
        def read(pads, pin):
            ref, num = pin.split(".")
            return next(p["net"] for p in pads[ref]["pads"] if p["num"] == num)
        self.assertEqual(read(spec_footprints(old, fps), a), read(fps, a))
        out = plan_offline(spec, fps, direction)
        self.assertEqual(read(out["pads"], a), dest)
        self.assertEqual(read(out["pads"], b), source)
        self.assertTrue(read(fps, a).startswith("$"))

    def test_multilayer_plan_reserves_internal_ground_planes(self):
        data = json.loads((ROOT / "examples/stm32-min/spec.json").read_text(encoding="utf-8"))
        fps, direction = load_footprints(ROOT / "tests/fixtures/stm32-min.footprints.json")
        for layers, reference, signals in ((4, [15, 16], [1, 2]), (6, [15, 18], [1, 16, 17, 2])):
            with self.subTest(layers=layers):
                data["board"]["layers"] = layers
                plan = plan_offline(DesignSpec.from_dict(data), fps, direction)
                stack = plan["layerStack"]
                self.assertEqual(stack["groundPlanes"], reference)
                self.assertEqual(stack["signal"], signals)
                config = plan["routing"]["engine"]["config"]
                self.assertEqual([layer["id"] for layer in config["layers"]], signals)
                self.assertTrue(config["classes"])
                self.assertTrue(all(net_class["layers"] == signals for net_class in config["classes"]))
                self.assertEqual(config["pairClasses"][0]["layers"], signals)
                self.assertEqual([q["layer"] for q in plan["pours"]["pours"] if q["role"] == "内层整板参考地"], reference)
                self.assertTrue(all(track["layer"] in signals for track in plan["routing"]["direct"]["tracks"]))

    def test_multilayer_reference_ground_is_independent_of_net_order(self):
        data = json.loads((ROOT / "examples/stm32-min/spec.json").read_text(encoding="utf-8"))
        data["board"]["layers"] = 4
        data["nets"] = {"AGND": [], **data["nets"]}
        self.assertEqual(reference_ground(DesignSpec.from_dict(data)), "GND")
        data["nets"]["DGND"] = data["nets"].pop("GND")
        spec = DesignSpec.from_dict(data)
        self.assertIsNone(reference_ground(spec))
        self.assertIn("L17", {item["code"] for item in lint(spec)})

    def test_layers_are_optional_and_typed(self):
        data = {"project": {"name": "stackup"}, "parts": [{"ref": "R1", "lcsc": "C1"}]}
        self.assertEqual(DesignSpec.from_dict(data).copper_layers, 2)
        for invalid in (3, 10, 4.0, True, "4"):
            with self.subTest(value=invalid), self.assertRaisesRegex(SpecError, "board.layers"):
                DesignSpec.from_dict({**data, "board": {"layers": invalid}})

    def test_plan_is_repeatable(self):
        spec = DesignSpec.load(ROOT / "examples/stm32-ldo/spec.json")
        fps, direction = load_footprints(ROOT / "tests/fixtures/stm32-ldo.footprints.json")
        a = json.dumps(plan_offline(spec, fps, direction), sort_keys=True)
        b = json.dumps(plan_offline(spec, fps, direction), sort_keys=True)
        self.assertEqual(a, b)

    def test_p3_pairs_capacitors_on_supply_rails_only(self):
        from easyboard.design.spec import Part
        from copy import deepcopy
        spec = DesignSpec.load(ROOT / "examples/stm32-min/spec.json")
        fps, direction = load_footprints(ROOT / "tests/fixtures/stm32-min.footprints.json")
        ref = "C1"
        pp = spec.pins_by_ref()[ref]
        supply = next(n for n in pp.values() if n != "GND")
        spec.parts.append(Part("R88","C25744"))
        fps["R88"] = deepcopy(fps[ref])
        for k,n in pp.items():
            spec.nets[n].append(f"R88.{k}")
        plan = plan_pcb(spec,fps,(40*MIL,40*MIL),direction)
        self.assertNotIn("R88",plan["decapPairs"])
        self.assertIn(ref,plan["decapPairs"])
        spec.net_props[supply] = {"kind":"signal"}
        plan = plan_pcb(spec,fps,(40*MIL,40*MIL),direction)
        self.assertNotIn(ref,plan["decapPairs"])

    def test_fixed_capacitor_still_claims_its_power_pin_and_checks_distance(self):
        spec = DesignSpec.load(ROOT / "examples/stm32-ldo/spec.json")
        spec.board_auto = False
        spec.pcb_placement["C1"] = {"atMm": [3, 3], "near": "U1.24"}
        fps, direction = load_footprints(ROOT / "tests/fixtures/stm32-ldo.footprints.json")
        size = (45 * MIL, 35 * MIL)
        plan = plan_pcb(spec, fps, size, direction)
        c1 = next(p for p in plan["placements"] if p["ref"] == "C1")
        self.assertEqual((c1["x"], c1["y"]), (round(3 * MIL, 1),) * 2)
        self.assertEqual(plan["decapPairs"]["C1"]["vdd"], "24")
        self.assertEqual(plan["decapPairs"]["C2"]["vdd"], "9")
        rules = check_pcb(pads_from_plan(fps, plan), size, spec, plan)["rules"]
        c1_rule = next(r for r in rules if r["id"] == "P3" and r["rule"].startswith("C1 "))
        self.assertFalse(c1_rule["ok"])
        self.assertGreater(c1_rule["detail"], 3)

    def test_connector_must_be_close_to_the_specified_edge(self):
        spec = DesignSpec.load(ROOT / "examples/ch340-usb-serial/spec.json")
        fps, direction = load_footprints(ROOT / "tests/fixtures/ch340-usb-serial.footprints.json")
        plan = plan_pcb(spec, fps, tuple(x * MIL for x in spec.board_mm), direction)
        size = tuple(plan["boardMil"])
        pads = pads_from_plan(fps, plan)
        connector = next(p for p in plan["placements"] if p["ref"] == "H1")
        original = connector["edge"]
        connector["edge"] = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}[original]
        rules = check_pcb(pads, size, spec, plan)["rules"]
        h1_rule = next(r for r in rules if r["id"] == "P2" and r["rule"].startswith("H1 "))
        self.assertFalse(h1_rule["ok"])

    def test_golden_quality(self):
        """存档本身满足设计要求：排布规则全部通过，靠在一起的器件直线直连，无长斜线。"""
        for name in EXAMPLES[:2]:
            g = json.loads((ROOT / f"tests/golden/{name}.plan.json").read_text(encoding="utf-8"))
            self.assertTrue(all(r["ok"] for r in g["rules"]), name)
            pairs = {(t["from"], t["to"]): t["shape"] for t in g["routing"]["direct"]["tracks"]}
            for cap, pin in (("C1.1", "U1.9"), ("C2.1", "U1.24"), ("C3.1", "U1.36"), ("C4.1", "U1.48"), ("R2.1", "U1.2")):
                self.assertEqual(pairs.get((cap, pin)), "直线", (name, cap, pin))
            self.assertIn(("LED1.2", "R2.2"), pairs, name)


    def test_usb_serial_quality(self):
        """CH340 USB 转串口：连接器靠板边、挂在连接器上的小器件在板内一侧对齐直连，串口线直线直连。"""
        g = json.loads((ROOT / "tests/golden/ch340-usb-serial.plan.json").read_text(encoding="utf-8"))
        self.assertTrue(all(r["ok"] for r in g["rules"]))
        at = {p["ref"]: p for p in g["placement"]["placements"]}
        self.assertEqual({at["J1"].get("edge"), at["H1"].get("edge")} - {None}, {at["J1"]["edge"], at["H1"]["edge"]})
        self.assertNotEqual(at["J1"]["edge"], at["H1"]["edge"])
        pairs = {(t["from"], t["to"]): t["shape"] for t in g["routing"]["direct"]["tracks"]}
        for key in (("C2.1", "U1.4"), ("C3.1", "U1.16"), ("H1.2", "U1.2"), ("H1.3", "U1.3")):
            self.assertEqual(pairs.get(key), "直线", key)
        # CC 下拉电阻由固定脚本直连（不留给引擎）；P2b 自动选板边按「面积 + 飞线」选方案（这块板小了约 28 %），
        # 换边后它可能是倒角 L 而不是直线
        self.assertIn(pairs.get(("J1.A5", "R1.1")), ("直线", "倒角 L"))
        # 输入电容正对 VBUS 直线直连：USB-C 两个 VBUS 焊盘在底层连通，对哪一个取决于连接器朝哪条板边（P2b 自动选板边）
        self.assertIn("直线", {pairs.get(("C1.1", v)) for v in ("J1.A4B9", "J1.B4A9")})

    def test_reroute_plan_carries_via_size(self):
        """原位重布（不新建地过孔）时，底层桥接过孔仍要有孔径 / 外径（2026-12-07 曾传成 null，桥接过孔建不出来、5V 端头悬空）。"""
        from easyboard.design.route_plan import plan_routing
        spec = DesignSpec.load(ROOT / "examples/ch340-usb-serial/spec.json")
        fps, direction = load_footprints(ROOT / "tests/fixtures/ch340-usb-serial.footprints.json")
        out = plan_offline(spec, fps, direction, "chamfer45", 8.0)
        rp = plan_routing(spec, out["pads"], tuple(out["placement"]["boardMil"]), "chamfer45", 8.0, make_ground=False)
        self.assertTrue(rp["direct"].get("vias"))                       # 有底层桥接过孔
        self.assertGreater(rp["groundVias"]["holeMil"] or 0, 0)
        self.assertGreater(rp["groundVias"]["diameterMil"] or 0, rp["groundVias"]["holeMil"])


class LintTest(unittest.TestCase):
    def test_examples_clean(self):
        for name in EXAMPLES:
            items = lint(DesignSpec.load(ROOT / f"examples/{name}/spec.json"))
            self.assertFalse([i for i in items if i["level"] == "error"], name)

    def test_described_pinout_must_match_nets(self):
        """描述里的排针线序与网络不符时报 L13（其他模型写规格时常见），改对后不再报。"""
        d = json.loads((ROOT / "examples/ch340-usb-3v3/spec.json").read_text(encoding="utf-8"))
        self.assertNotIn("L13", {i["code"] for i in lint(DesignSpec.from_dict(d))})
        d["project"]["description"] += "；排针：GND/5V/3V3/TXD/RXD/DTR/RTS"
        msgs = [i["message"] for i in lint(DesignSpec.from_dict(d)) if i["code"] == "L13"]
        self.assertTrue(msgs)
        self.assertIn("1 5V、2 3V3、3 GND", msgs[0])

    def test_voltage_sense_signal_does_not_request_a_rail_current(self):
        data = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
        data["nets"]["VBUS_SENSE"] = data["nets"].pop("SWCLK")
        data["netProps"]["VBUS_SENSE"] = {"kind": "signal"}
        def current_warnings():
            return [i["message"] for i in lint(DesignSpec.from_dict(data)) if i["code"] == "L02"]
        self.assertFalse(any("VBUS_SENSE" in message for message in current_warnings()))
        del data["netProps"]["VBUS_SENSE"]
        self.assertTrue(any("VBUS_SENSE" in message for message in current_warnings()))

    def test_missing_current_and_dangling_net(self):
        d = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
        d.pop("netProps", None)
        d["nets"]["NC1"] = ["U1.10"]
        codes = {i["code"] for i in lint(DesignSpec.from_dict(d))}
        self.assertIn("L02", codes)
        self.assertIn("L01", codes)


if __name__ == "__main__":
    unittest.main()


class DesignatorFormatTest(unittest.TestCase):
    """紧凑排布的依附关系按已知位号精确匹配：带下划线的合法位号（如 U_LDO1）不能把稳压器组拆散——旧正则只认出其中的 LDO1。"""

    def test_unusual_designators_keep_regulator_group(self):
        import re
        from easyboard.design.pcb_place import plan_pcb, MIL
        d = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
        ren = {"U2": "U_LDO1", "C5": "C_IN5", "C6": "C_OUT6"}
        text = json.dumps(d, ensure_ascii=False)
        for old, new in ren.items():
            text = re.sub(r'"%s(?=["\.])' % old, '"' + new, text)
        spec = DesignSpec.from_dict(json.loads(text))
        fps, direction = load_footprints(ROOT / "tests/fixtures/stm32-ldo.footprints.json")
        fps = {ren.get(k, k): v for k, v in fps.items()}
        plan = plan_pcb(spec, fps, (spec.board_mm[0] * MIL, spec.board_mm[1] * MIL) if spec.board_mm else (0, 0), direction)
        rule = {p["ref"]: p["rule"] for p in plan["placements"]}
        moved = [r for r in ("C_IN5", "C_OUT6") if "P9" in rule[r]]
        for r in moved:                                     # 电容若被紧凑移动，必须是随稳压器那组
            self.assertIn("随 U_LDO1 组", rule[r], rule[r])
        self.assertIn("P9", rule["U_LDO1"])                 # 稳压器组确实被紧凑移动了，测试才有意义
        self.assertEqual(sorted(moved), ["C_IN5", "C_OUT6"])


class AutoEdgeTest(unittest.TestCase):
    """P2b 自动选板边：没写 edge 的连接器比较各板边组合（按面积 + 飞线）；用户写了 edge 的照用户的。"""

    def plan(self, hints):
        from easyboard.design.pcb_place import plan_pcb, MIL
        d = json.loads((ROOT / "examples/ch340-usb-serial/spec.json").read_text(encoding="utf-8"))
        d.setdefault("pcb", {})["placement"] = hints
        spec = DesignSpec.from_dict(d)
        fps, direction = load_footprints(ROOT / "tests/fixtures/ch340-usb-serial.footprints.json")
        return plan_pcb(spec, fps, (spec.board_mm[0] * MIL, spec.board_mm[1] * MIL) if spec.board_mm else (0, 0), direction)

    def test_scans_when_no_edge_given(self):
        plan = self.plan({})
        self.assertTrue(any("P2b 自动选板边" in n for n in plan["notes"]))

    def test_user_edges_are_kept(self):
        plan = self.plan({"J1": {"edge": "top"}, "H1": {"edge": "bottom"}})
        self.assertFalse(any("P2b" in n for n in plan["notes"]))
        edges = {p["ref"]: p.get("edge") for p in plan["placements"]}
        self.assertEqual((edges["J1"], edges["H1"]), ("top", "bottom"))

