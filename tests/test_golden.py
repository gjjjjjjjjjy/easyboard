"""回归（golden）测试：同样的规格与封装焊盘，离线算出的排布与布线计划必须与存档一致。

存档在 tests/golden/*.plan.json。规则有意修改后重新生成：
  python3 -m easyboard plan examples/<名>/spec.json --footprints tests/fixtures/<名>.footprints.json --out tests/golden/<名>.plan.json
决定（位号、形状、连接、规则结果、铺铜、引擎参数）逐项相等；坐标允许 0.5 mil 的浮点误差。
"""
import json
import unittest
from pathlib import Path

from easyboard.design.lint import lint
from easyboard.design.route_plan import load_footprints, plan_offline
from easyboard.design.spec import DesignSpec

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

    def test_plan_is_repeatable(self):
        spec = DesignSpec.load(ROOT / "examples/stm32-ldo/spec.json")
        fps, direction = load_footprints(ROOT / "tests/fixtures/stm32-ldo.footprints.json")
        a = json.dumps(plan_offline(spec, fps, direction), sort_keys=True)
        b = json.dumps(plan_offline(spec, fps, direction), sort_keys=True)
        self.assertEqual(a, b)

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
        for key in (("C2.1", "U1.4"), ("C3.1", "U1.16"), ("H1.2", "U1.2"), ("H1.3", "U1.3"), ("C1.1", "J1.B4A9"), ("J1.A5", "R1.1")):
            self.assertEqual(pairs.get(key), "直线", key)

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

    def test_missing_current_and_dangling_net(self):
        d = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
        d.pop("netProps", None)
        d["nets"]["NC1"] = ["U1.10"]
        codes = {i["code"] for i in lint(DesignSpec.from_dict(d))}
        self.assertIn("L02", codes)
        self.assertIn("L01", codes)


if __name__ == "__main__":
    unittest.main()
