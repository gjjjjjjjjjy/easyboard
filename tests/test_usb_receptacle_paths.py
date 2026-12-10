"""USB-C 双面触点的实际走线路径。"""
import unittest
from importlib.util import find_spec


@unittest.skipUnless(find_spec("shapely"), "需要 cam 可选依赖")
class UsbReceptaclePaths(unittest.TestCase):
    def setUp(self):
        def land(num, net, x, y):
            return dict(num=num, net=net, layer=1, w=2, h=2, shape="RECT", rot=0, tht=False, x=x, y=y)
        pads = {"J1": {"pads": []}, "U2": {"pads": []}}
        tracks = []
        for pin, net, y in (("6","P",70), ("7","N",90)):
            for side, x in (("A",50), ("B",65)):
                pads["J1"]["pads"].append(land(side+pin, net, x, y))
            pads["U2"]["pads"].append(land(pin, net, 210, y))
            tracks.append(dict(net=net, layer=1, width=2, x0=50, y0=y, x1=210, y1=y))
        self.pcb = dict(pads=pads, lines=tracks, vias=[], copper=[1,15,16,2], fills=[], arcNets=[])

    def test_both_orientations_and_each_bridge(self):
        from easyboard.skills.easyboard.scripts.trace_span import receptacle_paths
        result = receptacle_paths(self.pcb, "J1", "U2.6", "U2.7")
        for side in ("DP", "DM"):
            self.assertAlmostEqual(result["spans"][side]["bridge"]["landEdgeToEdgeMm"], 13*.0254)
            self.assertGreater(result["spans"][side]["A"]["landEdgeToEdgeMm"], result["spans"][side]["B"]["landEdgeToEdgeMm"])
        self.assertEqual(result["orientations"]["B"], {"planarSkewMm": 0, "viaCounts": [0, 0]})

    def test_open_mirrored_pin_does_not_report_one_working_orientation_as_both(self):
        from easyboard.skills.easyboard.scripts.trace_span import receptacle_paths
        self.pcb["pads"]["J1"]["pads"][1]["net"] = ""
        with self.assertRaisesRegex(ValueError,"A6/B6"):
            receptacle_paths(self.pcb, "J1", "U2.6", "U2.7")
