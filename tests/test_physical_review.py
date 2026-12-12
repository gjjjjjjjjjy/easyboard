import unittest

from easyboard.skills.easyboard.scripts.review_paths import candidates, silk_crossings


class PhysicalReview(unittest.TestCase):
    def test_silk_intersection_excludes_endpoints_and_text(self):
        data = """%FSLAX45Y45*%
%MOMM*%
G01X0Y200000D02*
G01X900000Y200000D01*
G04 PolygonModel Start*
G01X300000Y300000D02*
G01X300000Y0D01*
G01X300000Y120000D02*
G01X0Y120000D01*
G01X500000Y100000D02*
G01X-100000Y100000D01*"""
        self.assertEqual(silk_crossings(data), [(3.0, 1.0)])

    def test_unknown_format(self):
        with self.assertRaises(ValueError):
            silk_crossings("%MOIN*%")

    def test_inventory_includes_unpaired_sections_and_multiple_clocks(self):
        spec = {"nets": {"A": ["U2.4"], "B": ["U2.5"], "USB_DM_R": ["R1.2"],
                         "CLK1": ["Y1.2"], "CLK2": ["U3.4"], "OUT": ["P1.2"]},
                "pinNames": {"U3": {"4": "OSC1"}},
                "netProps": {"OUT": {"currentMa": 900}},
                "pcb": {"routing": {"differentialPairs": [{"positive": "A", "negative": "B"}]}}}
        items = {name: group for group, name in candidates(spec)}
        self.assertEqual(set(items), set(spec["nets"]))
        self.assertEqual(items["A"], items["B"])
        self.assertIn("USB", items["USB_DM_R"])
        self.assertEqual(items["CLK1"], items["CLK2"])
        self.assertIn("载流", items["OUT"])
