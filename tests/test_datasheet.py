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

    def test_numeric_channel_names_in_ti_pin_table(self):
        rows = [["P", "IN", "I/O", "DESCRIPTION"], ["NAME", "NO.", "", ""],
                ["1A", "1", "I/O", "Switch terminal"], ["1B", "2", "I/O", "Switch terminal"],
                ["2C", "3", "I", "Switch control"], ["2A", "5", "I/O", "Switch terminal"],
                ["2B", "6", "I/O", "Switch terminal"], ["1C", "7", "I", "Switch control"],
                ["GND", "4", "—", "Ground"], ["VCC", "8", "—", "Supply"]]
        pins = _from_table(rows, "DCU", 8)
        self.assertEqual([pins[str(n)]["name"] for n in range(1, 9)],
                         ["1A", "1B", "2C", "GND", "2A", "2B", "1C", "VCC"])
        self.assertEqual(pins["1"]["type"], "I/O")
        self.assertIsNone(_from_table([["Pin", "I/O"], ["1", "I/O"], ["2", "I"]], None, 2))

    def test_package_column_and_dashes(self):
        rows = [["Pins", "", "Pin name", "Type"], ["001PFQL", "84PFQL", "", ""],
                ["1", "-", "PE2", "I/O"], ["7", "1", "VBAT", "S"], ["8", "2", "PC13", "I/O"], ["9", "-", "PC14", "I/O"]]
        t = _from_table(rows, "LQFP48", 48)
        self.assertEqual(t["1"]["name"], "VBAT")
        self.assertEqual(t["2"]["name"], "PC13")
        self.assertNotIn("7", t)

    def test_ap2112_sot25_numbering_is_independent_of_sot89(self):
        from easyboard.datasheet import PackageColumnError
        rows = [["Pin Number", "", "", "Pin Name", "Function"],
                ["SOT25", "SOT89-5", "SO-8", "", ""],
                ["1", "4", "8", "VIN", "Input"], ["2", "2", "6, 7", "GND", "Ground"],
                ["3", "3 (R5)", "5", "EN", "Enable"], ["—", "1 (R5)", "2, 3, 4", "NC", "No connection"],
                ["5", "5", "1", "VOUT", "Output"]]
        result = _from_table(rows, package_hint("SOT-25-5"), 5, "AP2112K-3.3TRG1")
        self.assertEqual({k: v["name"] for k,v in result.items() if k != "__head__"},
                         {"1":"VIN","2":"GND","3":"EN","5":"VOUT"})
        with self.assertRaises(PackageColumnError):
            _from_table(rows, "QFN8", 8, None)

    def test_two_row_package_header_continues_when_description_precedes_note(self):
        from pathlib import Path
        from unittest.mock import patch
        from easyboard.datasheet import extract_pins
        head = [["Pin Name", "Pin No.", "", "Type", "Function", "Note"],
                ["", "SSOP", "WQFN", "", "", ""]]
        pages = [(7, head + [["VSS", "1", "25", "P", "Ground", ""],
                             ["XOUT", "2", "3", "OSC", "Oscillator output", "1"],
                             ["VBUSM", "18", "17", "I", "Upstream VBUS monitor", ""]]),
                 (8, [["", "", "", "", "host is powered down", ""],
                      ["BUSJ", "19", "18", "I", "Bus power sense", ""],
                      ["VDD5", "20", "19", "P", "Supply", ""],
                      ["PWRJ", "25", "24", "OD", "Enable", ""]])]
        with patch("easyboard.datasheet._tables", return_value=pages):
            r = extract_pins(Path("test.pdf"), "SSOP", expected_pins={"1","2","18","19","20","25"})
        self.assertEqual(r["pins"]["19"]["name"], "BUSJ")
        self.assertEqual(r["pins"]["25"]["type"], "OD")
        self.assertEqual(r["pins"]["25"]["page"], 8)

    def test_numbered_pins_are_not_prefix_aliases(self):
        result = compare({"1":{"name":"PA10"},"2":{"name":"VSSA"}},{"1":"PA1","2":"VSS"})
        self.assertEqual([d["pin"] for d in result["diff"]], ["1","2"])

    def test_write_preserves_spec_on_used_pin_conflict(self):
        import contextlib, io, json, tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from easyboard.cli import cmd_datasheet
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"spec.json"
            raw=json.dumps({"parts":[{"ref":"U1","lcsc":"C51118"}],"nets":{"3V3":["U1.1"]},"pinNames":{"U1":{"1":"VIN"}}})
            path.write_text(raw)
            args=SimpleNamespace(cli=None,lcsc="C51118",part=None,package=None,json=True,spec=str(path),ref="U1")
            parsed={"pins":{"1":{"name":"NC"}},"symbol":{"diff":[{"pin":"1"}]},"method":"table","reliable":True}
            with patch("easyboard.cli.EdaCli.find") as cli, patch("easyboard.datasheet.read",return_value=parsed), contextlib.redirect_stdout(io.StringIO()):
                eda=cli.return_value.session.return_value.__enter__.return_value
                eda.invoke.side_effect=[{"C51118":{"footprint":"SOT-25-5"}},{"C51118":{"pins":[{"pinNumber":"1","pinName":"VIN"}]}}]
                self.assertEqual(cmd_datasheet(args),1)
            self.assertEqual(path.read_text(),raw)

    def test_symbol_and_datasheet_use_the_same_alternate_function_and_polarity(self):
        from easyboard.verify.pins import pin_name_matches, datasheet_covers
        for name in ("PD0","OSC_IN","PD0-OSC_IN"):
            self.assertTrue(pin_name_matches("PD0-OSC_IN",name))
            self.assertTrue(datasheet_covers("OSC_IN",name,"OSC_IN / - / PD0"))
        self.assertFalse(pin_name_matches("PD0-OSC_IN","PD0-OSC_OUT"))
        self.assertFalse(datasheet_covers("OSC_IN","PD1-OSC_IN","OSC_IN / - / PD0"))
        self.assertTrue(datasheet_covers("RE","RE#","Receiverenable,activelow(2-MΩinternalpull-up)"))
        for pin, symbol, desc in (("RE","RE#","Driverenable,activehigh"),
                                  ("I/O2","I/O1",""),("USB_DM","USB_DP",""),("D-","D+","")):
            self.assertEqual(compare({"1":{"name":pin,"function":desc}},{"1":symbol})["same"],0)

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
