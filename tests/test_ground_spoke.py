"""Ground via lands and their connecting copper must both clear real footprint obstacles."""
import unittest

from easyboard.design.ground import plan_ground_vias


def pad(num,x,y,w,h,net):
    return dict(num=num,x=x,y=y,w=w,h=h,net=net,rot=0)


class GroundSpokeTests(unittest.TestCase):
    def test_qfn_escape_cannot_clip_either_neighbour(self):
        # Native RP2040 geometry and 0.30 mm GND spoke once measured 5.9 mil to both neighbours.
        pin = pad("19",476.6,1255.3,7.9,33.5,"GND")
        left = pad("18",460.9,1255.3,7.9,33.5,"GPIO15")
        right = pad("20",492.4,1255.3,7.9,33.5,"XTAL_XIN")
        p={"U1":{"x":476.6,"y":1300,"pads":[pin,left,right]}}
        g=plan_ground_vias(p,(1200,2600),"GND")
        self.assertEqual(g["vias"],[])
        self.assertEqual(g["skipped"],["U1.19"])

    def test_hole_on_spoke_changes_escape_direction(self):
        p={"U1":{"x":220,"y":200,"pads":[pad("1",200,200,45,8,"GND")]}}
        for slot in ({"kind":"circle","c":[180,200],"r":1},
                     {"kind":"poly","pts":[(179,199),(181,199),(181,201),(179,201)]}):
            with self.subTest(slot=slot["kind"]):
                g=plan_ground_vias(p,(500,500),"GND",slots=[slot])
                self.assertEqual(len(g["vias"]),1)
                self.assertGreater(g["vias"][0]["x"],200)

    def test_same_net_copper_is_a_valid_neighbour(self):
        p={"U1":{"x":220,"y":200,"pads":[pad("1",200,200,45,8,"GND"),
              pad("2",181,212,3,4,"GND")]}}
        g=plan_ground_vias(p,(500,500),"GND")
        self.assertLess(g["vias"][0]["x"],200)
