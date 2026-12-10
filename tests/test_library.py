"""常用器件表：数据完整、查询规则、与模板里写死的编号一致、厚声阻值代码。"""
import re
import unittest

from easyboard import circuits, library


class Library(unittest.TestCase):
    def test_connector_refresh_preserves_mating_fields(self):
        from easyboard.library_refresh import _spec
        desc = "产品说明:" + "长" * 100 + ";公母:母;排数:2;行距:1.27mm;定位:7号封孔;颜色:-"
        result = _spec(desc, "J")
        for field in ("公母 母", "排数 2", "行距 1.27mm", "定位 7号封孔"):
            self.assertIn(field, result)
        self.assertNotIn("颜色", result)

    def test_entries_well_formed(self):
        seen = set()
        for p in library.parts():
            self.assertIn(p["kind"], library.KINDS, p)
            self.assertRegex(p["lcsc"], r"^C\d+$")
            self.assertTrue(p["mpn"])
            self.assertNotIn(p["lcsc"], seen, f"重复编号 {p['lcsc']}")
            seen.add(p["lcsc"])

    def test_parse_value(self):
        for text, v in (("4.7k", 4700), ("4k7", 4700), ("4.7kΩ", 4700), ("100nF", 1e-7), ("2u2", 2.2e-6), ("8MHz", 8e6), ("0Ω", 0), ("32.768kHz", 32768)):
            self.assertAlmostEqual(library.parse_value(text), v, delta=abs(v) * 1e-9)
        self.assertIsNone(library.parse_value("abc"))

    def test_resistor_prefers_basic_small_package(self):
        r = library.resistor(4700)
        self.assertEqual((r["lcsc"], r["package"], r["basic"]), ("C25900", "0402", True))
        r = library.resistor(6800)          # 0402 只有扩展库，0603 有基础库
        self.assertEqual((r["package"], r["basic"]), ("0603", True))
        self.assertEqual(library.resistor(4700, "0805")["package"], "0805")

    def test_template_constants_match_table(self):
        for ohm, code in circuits.R0402.items():
            self.assertEqual(library.resistor(ohm, "0402")["lcsc"], code, ohm)

    def test_every_template_part_is_in_table(self):
        """模板里写死的器件都要在常用器件表里（表是唯一的核对来源）。"""
        c = circuits
        used = set(c.R0402.values()) | set(c.C0402.values()) | set(c.C_BULK.values()) | {c.LED_RED, c.NMOS, c.SCHOTTKY, c.BUTTON, c.XTAL_8M[0]}
        used |= {r["lcsc"] for r in c.REGULATORS.values()} | {b["cin"][0] for b in c.BUCK.values()} | {x[2] for x in c.INDUCTORS}
        used |= {c.TERMINAL_2P, c.PPTC_05A, c.TVS_28V, c.SCHOTTKY_3A, c.TYPEC, c.USB_ESD, c.RS485, c.OPTO, c.AHT20, c.SIGNAL_DIODE, c.RELAY_5V}
        have = {p["lcsc"] for p in library.parts()}
        self.assertEqual(sorted(used - have), [])

    def test_pin_notes_match_template_comments(self):
        """模板注释里写的脚序与表里的符号引脚一致（二极管 1 脚不一定是阴极，逐个器件看）。"""
        pins = {p["lcsc"]: p.get("pins", {}) for p in library.parts()}
        self.assertEqual(pins[circuits.TVS_28V], {"1": "A", "2": "K"})      # SMBJ28A
        self.assertEqual(pins[circuits.NMOS], {"1": "G", "2": "S", "3": "D"})
        self.assertEqual(pins["C356754"], {"1": "K", "2": "A"})             # SMBJ24A 与 SMBJ28A 相反

    def test_crystal_caps_resolved_from_table(self):
        f = circuits.t_crystal({"parts": [], "nets": {"GND": []}}, "U1.5", "U1.6")
        self.assertEqual(f.todo, [])                                          # 8 MHz、CL 20 pF → 约 32 pF，表里有 33 pF C0G

    def test_uniroyal_code(self):
        for ohm, code in ((0, "0000"), (4.7, "470K"), (47, "470J"), (100, "1000"), (120, "1200"), (4700, "4701"), (10e3, "1002"), (1e6, "1004")):
            self.assertEqual(circuits.uniroyal_code(ohm), code)
        # 表里的厚声电阻型号都符合这个规则
        for p in library.find("R"):
            m = re.match(r"(?:0402WGF|0603WAF|0805W8F|1206W4F)(\w{4})T", p["mpn"])
            if m:
                self.assertEqual(circuits.uniroyal_code(p["value"]), m[1], p["mpn"])

    def test_unknown_value_is_todo(self):
        r = circuits.resistor(4320)          # E96 值，表里只有 E24
        self.assertIsNone(r["lcsc"])
        self.assertIn("easyboard parts", r["todo"])


if __name__ == "__main__":
    unittest.main()
