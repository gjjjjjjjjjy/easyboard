import unittest

from easyboard.skills.easyboard.scripts.review_paths import candidates, outlines, overlap_pairs, silk_crossings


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
    def test_adjacent_bodies_overlap_despite_separate_origins(self):
        # Closed body with a split vertical edge, touches two neighbours.
        text = "%FSLAX45Y45*%\n%MOMM*%\nG04 PolygonModel Start*\n"
        for x, y, w, h in [(1, 1, 6, 8), (0, 8, 3, 5), (1, 12, 6, 8)]:
            vertices = [(x, y), (x+w, y), (x+w, y+h), (x, y+h), (x, y+2), (x, y)]
            for i, (a, b) in enumerate(vertices):
                text += f"G01X{a*100000}Y{b*100000}D0{2 if i == 0 else 1}*\n"
        probe = {"lengthUnit": "mil", "components": {
            "fields": ["LAYER", "Y_COORDINATE", "COMPONENT_NAME", "X_COORDINATE"],
            "rows": [["T", 200, "J1", 160], ["T", 410, "JP1", 60],
                     ["T", 640, "J2", 160], ["B", 200, "J3", 160]]}}
        boxes = outlines(text, probe, "T")
        self.assertEqual(list(overlap_pairs(boxes)), [("J1", "JP1", 2, 1), ("J2", "JP1", 2, 1)])
        self.assertEqual(list(overlap_pairs(outlines(text, probe, "B"))), [])
