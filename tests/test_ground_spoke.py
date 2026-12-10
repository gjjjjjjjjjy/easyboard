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

    def test_explicit_strap_uses_selected_width_only_on_its_own_spoke(self):
        p={"U1":{"x":476.6,"y":1300,"pads":[pad("19",476.6,1255.3,7.9,33.5,"GND"),
           pad("18",460.9,1255.3,7.9,33.5,"GPIO15"),pad("20",492.4,1255.3,7.9,33.5,"XTAL_XIN")]},
           "C1":{"x":600,"y":700,"pads":[pad("2",610,700,16,20,"GND")]}}
        g=plan_ground_vias(p,(1200,2600),"GND",strap_widths={"U1.19":5})
        self.assertEqual(g["skipped"],[])
        overrides=[v for v in g["vias"] if "widthMil" in v]
        self.assertEqual([(v["ref"],v["pin"],v["widthMil"]) for v in overrides],[("U1","19",5)])
        self.assertEqual(g["trackMil"],11.81)

    def test_strap_requires_verified_static_input_ground_and_known_process(self):
        from types import SimpleNamespace
        from easyboard.design.ground import validate_input_straps
        s=SimpleNamespace(copper_layers=4,stackup_name="JLC04161H-3313",nets={"GND":["U1.19","U1.57"]},
             pin_names={"U1":{"19":"TESTEN","57":"GND"}},routing={"groundInputStraps":{"U1.19":5}})
        self.assertEqual(validate_input_straps(s),[])
        for key,width in [("U1.57",5),("U1.18",5),("U1.19",3),("U1.19",True),("U1.19",float("nan"))]:
            s.routing["groundInputStraps"]={key:width}
            with self.subTest(key=key,width=width):
                self.assertTrue(validate_input_straps(s))
        s.stackup_name=None
        s.routing["groundInputStraps"]={"U1.19":5}
        self.assertTrue(validate_input_straps(s))

    def test_native_copper_must_reach_same_net_via_at_declared_width(self):
        from types import SimpleNamespace
        from easyboard.release import _check_ground_straps
        s=SimpleNamespace(copper_layers=4,nets={"GND":["U1.19"]},routing={"groundInputStraps":{"U1.19":5}})
        land={**pad("19",100,100,8,33.5,"GND"),"layer":1}
        l=dict(net="GND",layer=1,width=5,x0=100,y0=100,x1=100,y1=120)
        end={**l,"y0":120,"y1":136}
        p=dict(pads={"U1":{"pads":[land]}},lines=[l,end],vias=[dict(net="GND",x=100,y=136)])
        issues=[]
        self.assertEqual(_check_ground_straps(s,p,issues)["U1.19"]["lengthMil"],36)
        self.assertEqual(issues,[])
        for last in [{**end,"width":11.81},{**end,"layer":2},{**end,"y0":124}]:
            p["lines"]=[l,last];issues=[]
            self.assertEqual(_check_ground_straps(s,p,issues),{})
            self.assertTrue(issues)
