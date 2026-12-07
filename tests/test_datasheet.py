"""读数据手册：引脚号展开、表格识别、与符号比对（离线，不下载）。"""
import unittest

from easyboard.datasheet import _from_table, _pins_from_lines, compare, package_hint, pin_numbers


class DatasheetTest(unittest.TestCase):
    def test_text_pins_with_garbled_number(self):
        # 有的 PDF 把「1」映射成控制字符：按顺序补，且要下一行编号确认
        text = "Pin Function SP3485\nPin \x18 - RO - Receiver output\nPin 2 - RE - Receiver Output Enable\nPin 3 - DE - Driver Enable\n"
        got = _pins_from_lines(text, 8, 4)
        self.assertEqual({k: v["name"] for k, v in got.items()}, {"1": "RO", "2": "RE", "3": "DE"})
        # 乱码行后面接的编号对不上：不采用
        bad = _pins_from_lines("Pin \x18 - RO - x\nPin 5 - GND - y\n", 8, 1)
        self.assertEqual(set(bad), {"5"})

    def test_pin_numbers(self):
        self.assertEqual(pin_numbers("1,2,11,14, 36-38"), ["1", "2", "11", "14", "36", "37", "38"])
        self.assertEqual(pin_numbers("A4B9"), ["A4B9"])
        self.assertEqual(pin_numbers("-"), [])

    def test_package_hint(self):
        self.assertEqual(package_hint("LQFP-48(7x7)"), "LQFP48")
        self.assertEqual(package_hint("SOP-16"), "SOP16")

    def test_chinese_table_with_pin_list(self):
        rows = [["名称", "序号", "类型", "功能"], ["GND", "1,2,11, 36-38", "P", "接地"], ["3V3", "3", "P", "供电"],
                ["EN", "8", "I", "使能"], ["IO0", "12", "I/O/T", "GPIO0"]]
        t = _from_table(rows, None, 38)
        self.assertEqual(t["37"]["name"], "GND")
        self.assertEqual(t["12"]["name"], "IO0")

    def test_package_column_and_dashes(self):
        rows = [["Pins", "", "Pin name", "Type"], ["001PFQL", "84PFQL", "", ""],
                ["1", "-", "PE2", "I/O"], ["7", "1", "VBAT", "S"], ["8", "2", "PC13", "I/O"], ["9", "-", "PC14", "I/O"]]
        t = _from_table(rows, "LQFP48", 48)
        self.assertEqual(t["1"]["name"], "VBAT")
        self.assertEqual(t["2"]["name"], "PC13")
        self.assertNotIn("7", t)

    def test_skip_electrical_table(self):
        rows = [["Name", "Parameter", "Min.", "Typ.", "Max.", "Unit"], ["VCC", "Supply", "3.0", "3.3", "3.6", "V"], ["ICC", "Current", "", "7", "20", "mA"]]
        self.assertIsNone(_from_table(rows, None, 8))

    def test_compare_aliases(self):
        ds = {"5": {"name": "OSC_IN"}, "6": {"name": "D+"}, "7": {"name": "XI"}}
        r = compare(ds, {"5": "PD0-OSC_IN", "6": "UD+", "7": "NC.", "9": "VCC"})
        self.assertEqual(r["same"], 2)
        self.assertEqual(r["missing"], ["9"])
        self.assertEqual(r["diff"][0]["pin"], "7")


if __name__ == "__main__":
    unittest.main()
