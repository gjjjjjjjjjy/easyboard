"""电源网络仿真（ngspice）：参数解析、模型生成；装了 ngspice 时跑通三块示例板。"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from easyboard.design.spec import DesignSpec
from easyboard.sim import brief, build_model, find_ngspice, ngspice_error, parse_values, simulate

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

    def test_rail_current_with_outward_connector_is_not_charged_to_the_chip(self):
        """网络电流里含经接口流出的部分（如充电器输出网络上的电池充电电流）时，合计成整路一个负载，总量不变，
        但不写成「芯片耗电 300 mA」。没有对外接口的电源照旧按芯片分摊。"""
        spec, parts = load("stm32-ldo")          # 3V3 上有排针 H1 对外供电
        m = build_model(spec, parts)
        self.assertIn("Irest_3v3 3v3 0 DC 0.3", m["netlist"])
        self.assertNotIn("IU1_3v3", m["netlist"])
        self.assertTrue(any("对外接口 H1" in a and "不是芯片自身的耗电" in a for a in m["assumptions"]))
        spec, parts = load("stm32-min")          # 3V3 上没有对外接口
        m = build_model(spec, parts)
        self.assertIn("IU1_3v3 3v3 0 DC 0.1", m["netlist"])
        self.assertTrue(any("U1 没有供电电流参数，按 3V3 的设计电流分摊 100 mA" in a for a in m["assumptions"]))

    @unittest.skipUnless(find_ngspice(), "未安装 ngspice")
    def test_stated_external_load_is_included_without_an_unmodeled_chip(self):
        spec, parts = load("stm32-ldo")
        spec.parts = [p for p in spec.parts if p.ref != "U1"]
        spec.nets = {net: [pin for pin in ends if not pin.startswith("U1.")] for net, ends in spec.nets.items()}
        spec.nets["GND"].extend(spec.nets.pop("LED"))
        spec.net_props["3V3"].update(externalLoadMa=50, currentMa=50)
        with tempfile.TemporaryDirectory() as d:
            res = simulate(spec, parts, Path(d))
            model = (Path(d) / "sim.cir").read_text(encoding="utf-8")
        self.assertIn("Iexternal_3v3 3v3 0 DC 0.05", model)
        self.assertTrue(any("3V3 外部负载 50 mA" in a for a in res["assumptions"]))
        current = next(c for c in res["checks"] if c["item"] == "U2 输出电流")
        self.assertGreaterEqual(float(current["message"].split()[0]), 50)
        budget = next(c for c in res["checks"] if c["item"] == "3V3 满载电流预算")
        self.assertFalse(budget["ok"])
        self.assertIn("含外部 50 mA", budget["message"])

    def test_external_load_does_not_count_twice_in_unknown_chip_budget(self):
        spec, parts = load("stm32-ldo")
        spec.net_props["3V3"]["externalLoadMa"] = 50
        model = build_model(spec, parts)["netlist"]
        self.assertIn("Iexternal_3v3 3v3 0 DC 0.05", model)
        self.assertIn("IU1_3v3 3v3 0 DC 0.25", model)
        self.assertNotIn("Irest_3v3", model)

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


def shared_low_side(t):
    """stm32-ldo 上加一路：3V3 → RA / RB → LEDA / LEDB → 共阴极 LK → Q1（N 沟道 MOS）漏极，源极接地。"""
    d = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
    parts = json.loads((ROOT / "tests/fixtures/stm32-ldo.parts.json").read_text(encoding="utf-8"))
    parts["C2997136"] = {"params": {"RDS(on)": "59mΩ@2.5V", "Type": "N沟道"}}
    d["parts"] += [{"ref": r, "lcsc": c} for r, c in (("RA", "C11702"), ("RB", "C11702"), ("LEDA", "C2286"), ("LEDB", "C2286"),
                                                     ("Q1", "C2997136"), ("RG", "C25744"))]
    d["nets"]["3V3"] += ["RA.1", "RB.1"]
    d["nets"]["GND"] += ["Q1.2", "RG.2"]
    d["nets"].update({"LA": ["RA.2", "LEDA.1"], "LB": ["RB.2", "LEDB.1"], "LK": ["LEDA.2", "LEDB.2", "Q1.3"], "GATE": ["Q1.1", "RG.1"]})
    p = Path(t) / "spec.json"
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return DesignSpec.load(p), parts


class DriverAndFailureTest(unittest.TestCase):
    def test_shared_low_side_driver_is_one_source(self):
        """一颗 MOS 带多颗 LED：只建一个驱动源（重名器件 ngspice 会拒绝整个网表）；接在阴极一侧按输出低，内阻取 RDS(on)。"""
        with tempfile.TemporaryDirectory() as t:
            m = build_model(*shared_low_side(t))
        drv = [x for x in m["netlist"].splitlines() if x.startswith(("Vdrv_Q1_3 ", "Rdrv_Q1_3 "))]
        self.assertEqual(drv, ["Vdrv_Q1_3 drv_q1_3 0 DC 0", "Rdrv_Q1_3 drv_q1_3 lk 0.059"])
        self.assertTrue(any(a.startswith("Q1.3 驱动 LEDA、LEDB：按点亮建模（输出低") for a in m["assumptions"]))

    @unittest.skipUnless(find_ngspice(), "未安装 ngspice")
    def test_shared_low_side_leds_light(self):
        with tempfile.TemporaryDirectory() as t:
            res = simulate(*shared_low_side(t), Path(t) / "sim")
        self.assertTrue(res["ok"], res.get("error") or [c for c in res["checks"] if not c["ok"]])
        for ref in ("LEDA", "LEDB"):
            self.assertIn(f"{ref} 电流", [c["item"] for c in res["checks"]])

    def test_ngspice_error_line(self):
        log = ("Circuit: * x\n\nError on line 46 or its substitute:\n  vdrv_q1_3 drv_q1_3 0 dc 0\ndevice already exists, bail out\n"
               "    Simulation interrupted due to error!\n")
        self.assertEqual(ngspice_error(log), "Error on line 46 or its substitute: vdrv_q1_3 drv_q1_3 0 dc 0 device already exists, bail out")
        self.assertIsNone(ngspice_error("Circuit: * x\nv(3v3) = 3.300000e+00\n"))

    @unittest.skipUnless(find_ngspice(), "未安装 ngspice")
    def test_ngspice_failure_is_not_a_pass(self):
        """网表有错时不能报「全部通过（0 项）」：simulate 判失败，brief 以 ✗ 开头，流水线摘要写仿真失败。"""
        from easyboard.pipeline import RunLog, run_sim
        spec, parts = load("stm32-ldo")
        good = build_model(spec, parts)
        dup = next(x for x in good["netlist"].splitlines() if x.startswith("Vdrv_"))
        bad = {**good, "netlist": good["netlist"].replace(dup, dup + "\n" + dup)}
        with tempfile.TemporaryDirectory() as t, mock.patch("easyboard.sim.build_model", return_value=bad), \
                contextlib.redirect_stdout(io.StringIO()):
            res = simulate(spec, parts, Path(t) / "sim")
            self.assertFalse(res["ok"])
            self.assertIn("device already exists", res["error"])
            self.assertTrue(brief(res)[0].startswith("✗ ngspice 运行失败"))
            self.assertIn("仿真失败", (Path(t) / "sim/sim.md").read_text(encoding="utf-8"))
            log, report = RunLog(Path(t), "x"), {}
            run_sim(log, report, spec, parts)
        self.assertTrue(log.steps[-1]["summary"].startswith("⚠ 仿真失败，没有核对任何一项"))
        self.assertFalse(report["simulation"]["ok"])

    def test_zero_checks_is_not_a_pass(self):
        spec, parts = load("stm32-ldo")
        empty = {"ok": True, "values": {"temp": 27.0}, "log": "temp = 27", "exe": "ngspice"}
        with tempfile.TemporaryDirectory() as t, mock.patch("easyboard.sim.run_ngspice", return_value=empty):
            res = simulate(spec, parts, Path(t))
        self.assertFalse(res["ok"])
        self.assertIn("0 项", res["error"])


if __name__ == "__main__":
    unittest.main()
