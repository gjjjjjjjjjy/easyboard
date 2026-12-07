"""电源网络仿真（ngspice）：参数解析、模型生成；装了 ngspice 时跑通三块示例板。"""
import json
import tempfile
import unittest
from pathlib import Path

from easyboard.design.spec import DesignSpec
from easyboard.sim import build_model, find_ngspice, parse_values, simulate

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ("stm32-min", "stm32-ldo", "ch340-usb-serial")


def load(name):
    return DesignSpec.load(ROOT / f"examples/{name}/spec.json"), json.loads((ROOT / f"tests/fixtures/{name}.parts.json").read_text(encoding="utf-8"))


class ParseTest(unittest.TestCase):
    def test_values(self):
        self.assertEqual(parse_values("5.1kΩ"), [5100.0])
        self.assertEqual(parse_values("1.8V~2.4V"), [1.8, 2.4])
        self.assertEqual(parse_values("1.1V@(800mA)"), [1.1, 0.8])
        self.assertAlmostEqual(parse_values("100nF")[0], 1e-7)
        self.assertEqual(parse_values("3.3V；5V"), [3.3, 5.0])


class ModelTest(unittest.TestCase):
    def test_ldo_model(self):
        spec, parts = load("stm32-ldo")
        m = build_model(spec, parts)
        self.assertIn("BU2", m["netlist"])            # 稳压器行为模型
        self.assertIn("Vdrv_U1_2", m["netlist"])      # PC13 驱动 LED，按点亮建模
        self.assertTrue(any("U1 没有供电电流参数" in a for a in m["assumptions"]))

    @unittest.skipUnless(find_ngspice(), "未安装 ngspice")
    def test_examples_pass(self):
        for name in EXAMPLES:
            spec, parts = load(name)
            with tempfile.TemporaryDirectory() as d:
                res = simulate(spec, parts, Path(d))
            self.assertTrue(res["ok"], (name, [c for c in res["checks"] if not c["ok"]]))
            if name == "stm32-ldo":
                head = next(c for c in res["checks"] if c["item"] == "U2 压差余量")
                self.assertIn("手册压差 1.1 V", head["message"])

    @unittest.skipUnless(find_ngspice(), "未安装 ngspice")
    def test_floating_nets_are_anchored(self):
        """没有直流通路到地的网络（如 RS-485 的 A / B / TERM 只经电容、终端电阻相连）要锚定，否则工作点不唯一，
        稳压器电流会被解成安培级假值（rs485-3v3 实测 1849.5 mA；去掉锚定后本例解出 3.3 A，而 5 V 源只给 0.59 A）。"""
        from easyboard.sim import run_ngspice
        d = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
        parts = json.loads((ROOT / "tests/fixtures/stm32-ldo.parts.json").read_text(encoding="utf-8"))
        d["parts"] += [{"ref": "CA", "lcsc": "C1525"}, {"ref": "CB", "lcsc": "C1525"}, {"ref": "RT", "lcsc": "C11702"}]
        d["nets"].update({"A": ["CA.1", "RT.1"], "B": ["CB.1", "RT.2"], "TERM": ["CA.2", "CB.2"]})
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "spec.json"
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            m = build_model(DesignSpec.load(p), parts)
            for n in ("a", "b", "term"):
                self.assertIn(f"RLEAK_{n} {n} 0 1e9", m["netlist"])
            cir = Path(t) / "sim.cir"
            cir.write_text(m["netlist"], encoding="utf-8")
            v = run_ngspice(cir)["values"]
        i_reg, i_src = v["i(vsu2)"], -v["i(vsrc_j1_5v)"]
        self.assertLess(i_reg, 0.35)                       # 3V3 设计电流 300 mA + LED
        self.assertAlmostEqual(i_reg, i_src, delta=0.005)  # 线性稳压器：输入电流 ≈ 输出电流


if __name__ == "__main__":
    unittest.main()
