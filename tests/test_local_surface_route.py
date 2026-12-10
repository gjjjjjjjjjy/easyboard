"""Short analogue feedback nets on the component layer, using actual obstacle clearance."""
import unittest
from easyboard.design import direct_route as d


def part(ref, x, y, w, h, net):
    return {ref:{"x":x,"y":y,"pads":[{"num":"1","x":x,"y":y,"w":w,"h":h,"rot":0,"net":net}]}}


class LocalSurfaceTests(unittest.TestCase):
    def test_short_loop_escapes_foreign_copper_on_the_same_surface(self):
        pads={**part("U1",100,150,20,20,"BIAS"),**part("R5",300,150,20,20,"BIAS"),
              **part("C3",200,150,40,70,"GND")}
        p=d.plan_direct(pads,(500,420),{"BIAS":{"widthMil":8,"topOnly":True}},"GND")
        self.assertIn("BIAS",p["completeNets"])
        self.assertEqual(p["vias"],[])
        obs=d.Obstacles(pads,(500,420),[],"GND")
        for track in p["tracks"]:
            pts=track["points"]
            self.assertEqual(track["layer"],1)
            self.assertIsNone(obs.clear("BIAS",pts,track["width"]))
            self.assertLessEqual(d._length(pts),d.MAX_ANGLED)
            self.assertTrue(all(not d._turn_exceeds_45(*points) for points in zip(pts,pts[1:],pts[2:])))
        ordinary=d.plan_direct(pads,(500,420),{"BIAS":{"widthMil":8}},"GND")
        self.assertEqual(ordinary["completeNets"],[])

    def test_long_detour_is_left_unrouted(self):
        pads={**part("U1",100,250,20,20,"BIAS"),**part("R5",310,250,20,20,"BIAS"),
              **part("C3",205,250,60,340,"GND")}
        p=d.plan_direct(pads,(500,500),{"BIAS":{"widthMil":8,"topOnly":True}},"GND")
        self.assertEqual(p["tracks"],[])
        self.assertEqual(len(p["left"]),1)
