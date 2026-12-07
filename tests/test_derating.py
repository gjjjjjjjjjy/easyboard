"""器件降额核对（design/derating.py）：用真实的立创参数字段（tests/fixtures/*.parts.json）与模板拼出的规格。"""
import copy
import glob
import json
import subprocess
import sys
import unittest
from pathlib import Path

from easyboard.circuits import TEMPLATES, apply
from easyboard.design.derating import check, classify, lint_items
from easyboard.design.lint import lint
from easyboard.design.spec import DesignSpec

ROOT = Path(__file__).resolve().parents[1]
PARTS = {}
for f in sorted(glob.glob(str(ROOT / "tests/fixtures/*.parts.json"))):
    PARTS.update(json.loads(Path(f).read_text(encoding="utf-8")))


def spec_of(*steps, base="stm32-min"):
    d = json.loads((ROOT / f"examples/{base}/spec.json").read_text(encoding="utf-8"))
    for name, kw in steps:
        apply(d, TEMPLATES[name](d, **kw))
    return d


# 24 V 输入：防护（保险丝 + SS34 + SMBJ28A）→ TPS54202 降压到 5 V / 1 A；继电器、USB-C
POWER = (("input-protect", dict(vin_net="VIN")),
         ("buck", dict(vin_net="VIN", vout_net="5V", vin=24.0, vout=5.0, current_ma=1000)),
         ("relay", dict(pin="U1.12", coil_supply="5V")),
         ("usb-c-power", dict(vout_net="5V")))


def run(spec_dict, parts=None, mutate=None):
    parts = copy.deepcopy(parts or PARTS)
    if mutate:
        mutate(parts)
    return check(DesignSpec.from_dict(spec_dict), parts)


def codes(r, level=None):
    return [i["code"] for i in r["items"] if level in (None, i["level"])]


def ref_of(spec_dict, prefix, lcsc):
    return next(p["ref"] for p in spec_dict["parts"] if p["ref"].startswith(prefix) and p["lcsc"] == lcsc)


class ClassifyTest(unittest.TestCase):
    def test_kinds_from_real_lcsc_fields(self):
        kind = lambda ref, c: classify(ref, PARTS[c])
        self.assertEqual(kind("Q1", "C20917"), "mosfet")          # AO3400A
        self.assertEqual(kind("D1", "C2480"), "diode")            # SS14
        self.assertEqual(kind("D2", "C356769"), "tvs")            # SMBJ28A
        self.assertEqual(kind("D3", "C7519"), "tvs")              # USBLC6-2SC6（ESD）
        self.assertEqual(kind("F1", "C46970786"), "fuse")         # 自恢复保险丝
        self.assertEqual(kind("U2", "C6186"), "regulator")        # AMS1117
        self.assertEqual(kind("U3", "C191884"), "regulator")      # 降压芯片同样核对输入范围与输出电流
        self.assertEqual(kind("L1", "C2903010"), "inductor")
        self.assertEqual(kind("L1", "C52164340"), "inductor")     # 参数里没有 Isat，仍识别为电感，核对时说明
        self.assertEqual(kind("C1", "C1525"), "cap-ceramic")
        self.assertEqual(kind("C9", "C18791"), "cap-ceramic")     # 字段名是 Voltage Rated
        self.assertIsNone(kind("J1", "C165948"))                  # 连接器的 Voltage Rating 不是电容
        self.assertIsNone(kind("R1", "C11702"))


class ExampleBoardsTest(unittest.TestCase):
    def test_stm32_ldo_example_passes(self):
        spec = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
        r = run(spec)
        self.assertEqual(r["items"], [])
        self.assertGreaterEqual(r["checked"], 6)

    def test_lint_includes_derating_only_when_parts_given(self):
        spec = DesignSpec.load(ROOT / "examples/stm32-ldo/spec.json")
        self.assertFalse([i for i in lint(spec) if i["code"].startswith("D")])
        items = lint(spec, PARTS)
        d00 = [i for i in items if i["code"] == "D00"]
        self.assertEqual(len(d00), 1)
        self.assertIn("通过", d00[0]["message"])


class PowerBoardTest(unittest.TestCase):
    def setUp(self):
        self.spec = spec_of(*POWER)

    def test_tvs_clamp_above_downstream_ratings(self):
        r = run(self.spec)
        d04 = [i for i in r["items"] if i["code"] == "D04"]
        self.assertEqual(len(d04), 1)
        self.assertIn("53.3", d04[0]["message"])             # 24 V × 1.2 = 28.8 V → SMBJ33A（Vrwm 33 V，钳位 53.3 V）
        self.assertNotIn("D1（", d04[0]["message"])          # 防反接二极管已按钳位电压选 SS210（100 V）
        self.assertIn("U2（28 V）", d04[0]["message"])       # TPS54202 的最大输入
        # 24 V 工业电源上限 28.8 V（+5 % 容差 30.2 V）超过 TPS54202 的 28 V：D07 报错，降压模板同时列出待办
        self.assertEqual(codes(r, "error"), ["D07"])

    def test_buck_template_flags_supply_upper_limit(self):
        from easyboard.circuits import t_buck
        f = t_buck(self.spec, vin_net="VIN", vout_net="5V", vin=24.0, vout=5.0, current_ma=500)
        self.assertTrue(any("60 V 级" in t for t in f.todo))

    def test_inductor_without_isat_is_reported_not_skipped_silently(self):
        r = run(self.spec)
        why = dict(r["skipped"])
        self.assertIn("饱和电流", why[ref_of(self.spec, "L", "C52164340")])

    def test_inductor_isat_from_buck_ripple(self):
        ref = ref_of(self.spec, "L", "C52164340")

        def with_isat(isat, irms):
            def m(parts):
                parts["C52164340"]["params"].update({"Saturation Current (Isat)": isat, "Rated Current": irms})
            return m
        # 24 V → 5 V、1 A、500 kHz、22 µH：纹波 0.36 A，峰值 1.18 A
        bad = run(self.spec, mutate=with_isat("1A", "1.5A"))
        self.assertIn("D09", codes(bad, "error"))
        self.assertIn("1.18", [i for i in bad["items"] if i["code"] == "D09"][0]["message"])
        marginal = run(self.spec, mutate=with_isat("1.3A", "1.5A"))           # 1.18 / 1.3 = 91 %
        self.assertIn("D09", codes(marginal, "warn"))
        good = run(self.spec, mutate=with_isat("2A", "1.5A"))                 # 59 %
        self.assertNotIn("D09", codes(good))
        self.assertNotIn("D10", codes(good))
        self.assertNotIn(ref, dict(good["skipped"]))

    def test_mosfet_vds_from_load_side_supply(self):
        def vds(v):
            return lambda parts: parts["C20917"]["params"].update({"Drain to Source Voltage": v})
        self.assertNotIn("D05", codes(run(self.spec)))                          # 5 V / 30 V
        self.assertIn("D05", codes(run(self.spec, mutate=vds("6V")), "warn"))   # 83 %
        self.assertIn("D05", codes(run(self.spec, mutate=vds("4V")), "error"))  # 125 %

    def test_mosfet_without_pin_names_is_skipped_with_reason(self):
        spec = copy.deepcopy(self.spec)
        q = ref_of(spec, "Q", "C20917")
        spec["pinNames"].pop(q)
        why = dict(run(spec)["skipped"])
        self.assertIn("漏极", why[q])

    def test_fuse_hold_current_needs_currentma(self):
        f = ref_of(self.spec, "F", "C46970786")
        self.assertIn("currentMa", dict(run(self.spec)["skipped"])[f])
        spec = copy.deepcopy(self.spec)                                          # 电流写在保险丝后面经 SS34 接到的 VIN 上
        spec["netProps"]["VIN"]["currentMa"] = 450                              # 保持电流 0.5 A 的 90 %
        self.assertIn("D06", codes(run(spec), "warn"))
        spec["netProps"]["VIN"]["currentMa"] = 600
        self.assertIn("D06", codes(run(spec), "error"))
        spec["netProps"]["VIN"]["currentMa"] = 300                              # 60 %
        self.assertNotIn("D06", codes(run(spec)))

    def test_capacitor_voltage(self):
        c = ref_of(self.spec, "C", "C1525")                                      # 100 nF，去耦在 3V3 或 5V
        nets = {n for n in self.spec["nets"] if any(e.startswith(c + ".") for e in self.spec["nets"][n])}
        v = max(float(self.spec["netProps"].get(n, {}).get("voltageV") or {"3V3": 3.3, "5V": 5.0}.get(n, 0)) for n in nets)

        def cap(v_rated):
            return lambda parts: parts["C1525"]["params"].update({"Voltage Rating": f"{v_rated}V"})
        self.assertIn("D01", codes(run(self.spec, mutate=cap(v * 0.9)), "error"))      # 额定低于工作电压
        self.assertIn("D01", codes(run(self.spec, mutate=cap(v * 1.3)), "warn"))       # 77 %，高于 2/3
        self.assertNotIn("D01", codes(run(self.spec, mutate=cap(v * 2))))

    def test_regulator_current_and_input(self):
        spec = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
        spec["netProps"]["3V3"]["currentMa"] = 800                               # AMS1117 额定 1 A 的 80 %
        self.assertIn("D08", codes(run(spec), "warn"))
        spec["netProps"]["3V3"]["currentMa"] = 1200
        self.assertIn("D08", codes(run(spec), "error"))
        spec["netProps"]["3V3"]["currentMa"] = 300
        self.assertNotIn("D08", codes(run(spec)))

        def vin_max(v):
            return lambda parts: parts["C6186"]["params"].update({"Voltage - Supply": v})
        spec = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
        self.assertIn("D07", codes(run(spec, mutate=vin_max("5V")), "error"))    # 5 V 输入 × 1.05 > 5 V
        self.assertNotIn("D07", codes(run(spec, mutate=vin_max("15V"))))

    def test_missing_part_data_is_skipped_not_guessed(self):
        r = run(self.spec, parts={k: v for k, v in PARTS.items() if k != "C20917"})
        self.assertIn("器件参数", dict(r["skipped"])[ref_of(self.spec, "Q", "C20917")])


class CliTest(unittest.TestCase):
    def test_lint_parts_flag(self):
        out = subprocess.run([sys.executable, "-m", "easyboard", "lint", str(ROOT / "examples/stm32-ldo/spec.json"),
                              "--parts", str(ROOT / "tests/fixtures/stm32-ldo.parts.json")],
                             cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("D00 降额核对", out.stdout)


if __name__ == "__main__":
    unittest.main()
