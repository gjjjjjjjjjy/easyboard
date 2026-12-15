"""配对去耦支路按实际封装出线，主干、入口与显式规格保持原规则。"""
import unittest

from easyboard.design.direct_route import plan_direct
from easyboard.design.netclass import net_props, pcb_net_props
from easyboard.design.route_plan import decoupling_widths
from easyboard.design.spec import DesignSpec, Part


class DenseBypass(unittest.TestCase):
    def setUp(self):
        rail = "VDD_SENSOR"
        self.spec = DesignSpec("node", "", (35, 24),
            [Part("U9", "C10"), Part("FILTER2", "C1525")],
            {rail: ["U9.8", "FILTER2.2"], "GND": ["U9.7", "FILTER2.1"]},
            copper_layers=4, stackup_name="JLC04161H-3313",
            net_props={rail: {"kind": "power", "currentMa": 500}})
        self.plan = {"main": "U9", "decapPairs": {"FILTER2": {"vdd": "8", "vss": "7"}}}
        lands = [dict(x=300+19.6*i, y=400, w=11.8, h=59.1, rot=0,
                      num=str(i+8), net=rail if i == 0 else "GND" if i == -1 else "")
                 for i in range(-4, 4)]
        self.pads = {"U9": dict(x=300, y=550, pads=lands), "FILTER2":dict(x=322, y=300, pads=[
            dict(x=344, y=300, w=20, h=22, rot=0, num="1", net="GND"),
            dict(x=300, y=300, w=20, h=22, rot=0, num="2", net=rail)])}

    def widths(self):
        props = pcb_net_props(self.spec, self.pads, net_props(self.spec))
        return decoupling_widths(self.spec, self.pads, props, self.plan)

    def routes(self, **kw):
        props = pcb_net_props(self.spec, self.pads, net_props(self.spec))
        return plan_direct(self.pads, (1200, 900), props, "GND", bypass_widths=self.widths(), **kw)

    def test_same_pin_pair_controls_routing_and_inspection(self):
        route, = self.routes()["tracks"]
        self.assertEqual(route["width"], 11.3)
        self.assertGreaterEqual(19.6 - (11.8 + route["width"])/2, 8)
        self.plan = {}
        self.assertEqual(self.routes()["tracks"], [])
        self.spec.pcb_placement = {"FILTER2": {"near":"U9.8"}}
        self.assertEqual(self.routes()["tracks"], [route])
        self.spec.pcb_placement = {"FILTER2": {"near":"U9.7"}}
        self.assertEqual(self.widths(), {})

    def test_preserve_trunk_long_traces_and_explicit_width(self):
        self.assertEqual(self.routes(trunk=[("U9","8"),("FILTER2","2")])["tracks"], [])
        for pad in self.pads["FILTER2"]["pads"]:
            pad["y"] = 110
        self.assertEqual(self.routes()["tracks"], [])
        self.spec.net_props["VDD_SENSOR"]["widthMil"] = 18
        self.assertEqual(self.widths(), {})

    def test_thermal_floor_and_fabrication_context(self):
        for current in (0, 1800):
            self.spec.net_props["VDD_SENSOR"]["currentMa"] = current
            self.assertEqual(self.widths(), {})
        self.spec.net_props["VDD_SENSOR"]["currentMa"] = 500
        self.spec.stackup_name = None
        self.assertEqual(self.widths(), {})

    def test_reject_wrong_surface_and_through_hole(self):
        cap = self.pads["FILTER2"]["pads"][1]
        cap.update(layer=2)
        self.assertEqual(self.widths(), {})
        cap.update(layer=1, tht=True)
        self.assertEqual(self.widths(), {})
