"""工艺取值文件：两层到八层齐全；EasyBoard 设计取值不低于编辑器 DRC 规则；叠层厚度合理。"""
import unittest

from easyboard import fab
from easyboard.design import clearance as C

MIL = 1 / 0.0254


class FabTest(unittest.TestCase):
    def test_profiles(self):
        for n in (2, 4, 6, 8):
            p = fab.profile(n)
            self.assertEqual(p["layers"], n)
            self.assertIn("JLCPCB Capability", p["drc"]["ruleName"])
        self.assertFalse(fab.profile(2)["fab"]["impedanceControl"])
        self.assertTrue(fab.profile(4)["fab"]["impedanceControl"])

    def test_design_values_not_below_drc(self):
        for n in (2, 4, 6, 8):
            d = fab.profile(n)["drc"]
            self.assertGreaterEqual(C.TRACK_CLEAR, d["trackToPad"] * MIL, n)        # 8 mil ≥ 0.152 mm
            self.assertGreaterEqual(C.TRACK_CLEAR, d["viaToTrack"] * MIL, n)
            self.assertGreaterEqual(C.SLOT_CLEAR, d["slotToTrack"] * MIL - 0.1, n)  # 12 mil ≥ 0.3 mm（11.8）
            self.assertGreaterEqual(C.EDGE_CLEAR, d["boardOutlineToTrack"] * MIL - 1e-6, n)
            self.assertAlmostEqual(C.DRC_BASE, d["trackToPad"] * MIL, delta=0.1)
            via = fab.profile(n)["common"]["design"]["via"]
            self.assertGreaterEqual(via["drill"], d["via"]["drillMin"])
            self.assertGreaterEqual(via["diameter"], d["via"]["diameterMin"])

    def test_ground_via_matches_design_via(self):
        from easyboard.design.ground import VIA_DIA, VIA_HOLE
        via = fab.load()["common"]["design"]["via"]
        self.assertAlmostEqual(VIA_HOLE / MIL, via["drill"], places=3)
        self.assertAlmostEqual(VIA_DIA / MIL, via["diameter"], places=3)

    def test_stackups_near_nominal_thickness(self):
        for n in (4, 6):
            for name, st in fab.profile(n)["stackups"].items():
                total = sum(t for _, t in st["layers"])
                self.assertLess(abs(total - st["thicknessMm"]) / st["thicknessMm"], 0.10, name)
                self.assertEqual(sum(1 for lab, _ in st["layers"] if "铜" in lab), n, name)

    def test_summary_lines(self):
        self.assertTrue(any("默认叠层" in ln for ln in fab.summary(4)))


if __name__ == "__main__":
    unittest.main()
