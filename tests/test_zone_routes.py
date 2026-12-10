import importlib.util
from pathlib import Path
import unittest


@unittest.skipUnless(importlib.util.find_spec("shapely"), "optional CAM dependencies")
class ZoneRoutes(unittest.TestCase):
    def test_copper_edge_via_edge_and_layer_filter(self):
        from shapely.geometry import box
        path = Path(__file__).resolve().parents[1] / "easyboard/skills/easyboard/scripts/zone_routes.py"
        spec = importlib.util.spec_from_file_location("zone_routes", path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        # Both centre lines are outside the rectangle. Only the first has copper inside it.
        line = dict(layer=2, net="CAN", x0=-4, x1=15, y0=11, y1=11, width=4)
        via = dict(type=0, net="CLK", x=11, y=3, d=3)
        data = {"copper":[1,2,15,16], "lines":[line, {**line,"y0":14,"y1":14}, {**line,"layer":1}],
                "vias":[via], "arcNets":[]}
        region = box(0, 0, 10*m.MIL_MM, 10*m.MIL_MM)
        result = m.inspect(data, region, 2, [])
        self.assertEqual([h["net"] for h in result["hits"]], ["CAN","CLK"])
        self.assertFalse(result["ok"])
        self.assertTrue(m.inspect(data, region, 2, ["CAN","CLK"])["ok"])
        data["arcNets"] = ["NRST"]
        self.assertFalse(m.inspect(data, region, 2, ["CAN","CLK"])["ok"])
        data["arcs"] = [{"net":"NRST","layer":1}]
        self.assertTrue(m.inspect(data, region, 2, ["CAN","CLK"])["ok"])
        with self.assertRaisesRegex(ValueError,"没有所选铜层"):
            m.inspect(data, region, 9, [])
