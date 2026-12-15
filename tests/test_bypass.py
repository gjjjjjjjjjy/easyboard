import json
from importlib.util import find_spec
from pathlib import Path
import tempfile
import unittest

from easyboard.design.bypass import inspect_decoupling, placement_intent
from easyboard.design.critical import critical_paths, inspect_copper
from easyboard.design.lint import floating_pins, lint
from easyboard.design.spec import DesignSpec, DifferentialPair, Part


def land(num, net, x, y):
    return dict(num=str(num), net=net, layer=1, shape="RECT", w=12, h=12, rot=0, x=x, y=y, tht=False)


def segment(net, x, y, a, b):
    return dict(net=net, layer=1, x0=x, y0=y, x1=a, y1=b, width=8)


@unittest.skipUnless(find_spec("shapely"), "CAM")
class BypassInspection(unittest.TestCase):
    def setUp(self):
        parts = [Part("U1","C10")] + [Part(f"C{i}", "C1525") for i in range(1,5)]
        nets = {"3V3": [p.ref+".1" for p in parts], "GND":[p.ref+".2" for p in parts]}
        self.spec = DesignSpec("test","",(30,30), parts,nets)
        self.spec.pcb_placement = {f"C{i}": {"near":"U1.1"} for i in range(1,5)}
        self.pcb = dict(copper=[1,15,16,2], pads={}, lines=[], vias=[], fills=[], arcNets=[], bodies={}, regions=[])
        for i, part in enumerate(parts):
            x = 50 + i*50
            self.pcb["pads"][part.ref] = dict(pads=[land(1,"3V3",x,50),land(2,"GND",x,100)])
            self.pcb["lines"].append(segment("GND", x,100,x,120))
            self.pcb["vias"].append(dict(net="GND", x=x, y=120, d=20, type=0))
        self.pcb["lines"].append(segment("3V3",50,50,250,50))

    def review(self, plan=None):
        return inspect_copper(self.spec,self.pcb,plan)

    def test_library_identity_and_custom_reference(self):
        from easyboard.design.bypass import capacitor_refs
        self.spec.parts.append(Part("FILTER9","C1525"))
        self.spec.parts.append(Part("C99","C21189"))
        refs = capacitor_refs(self.spec)
        self.assertIn("FILTER9",refs)
        self.assertNotIn("C99",refs)

    def test_four_capacitor_chain_is_visible_even_on_a_single_segment(self):
        audit = self.review()
        rows = audit["decoupling"]["branches"]
        self.assertEqual(rows[0]["intermediatePads"],[])
        self.assertEqual(rows[-1]["intermediatePads"],["C3.1","C2.1","C1.1"])
        self.assertTrue(any("C4.1" in msg and "共用走线" in msg for msg in audit["pending"]))
        self.assertEqual(audit["decoupling"]["groundExits"]["C4.2"]["vias"][0]["index"],4)

    def test_pour_preserves_track_chain_evidence_without_claiming_full_path(self):
        from easyboard.skills.easyboard.scripts.trace_span import measure
        self.pcb["fills"] = [dict(net="3V3",layer=1,polygon=[[0,0,"L",30,0,30,20,0,20]])]
        audit = self.review()
        row = audit["decoupling"]["branches"][-1]
        self.assertIn("铺铜",row["unmeasured"])
        self.assertNotIn("planarMm",row)
        self.assertEqual(row["trackOnly"]["intermediatePads"],["C3.1","C2.1","C1.1"])
        self.assertTrue(any("C4.1" in msg and "共用走线" in msg for msg in audit["pending"]))
        with self.assertRaisesRegex(ValueError,"铺铜"):
            measure(self.pcb,"3V3","C4.1","U1.1")
        self.pcb["lines"].pop()
        row = self.review()["decoupling"]["branches"][-1]
        self.assertIn("unmeasured",row["trackOnly"])
        self.assertNotIn("planarMm",row["trackOnly"])

    def test_trunk_with_stubs_does_not_cross_other_pads(self):
        self.pcb["lines"].pop()
        self.pcb["lines"].append(segment("3V3",50,10,250,10))
        for i in range(1,6):
            self.pcb["lines"].append(segment("3V3",i*50,10,i*50,50))
        audit = self.review()
        self.assertEqual(len(audit["decoupling"]["branches"]),4)
        self.assertTrue(all(not row["intermediatePads"] for row in audit["decoupling"]["branches"]))
        self.assertFalse(any("共用走线" in msg for msg in audit["pending"]))

    def test_unconnected_nearby_via_and_ground_pad_chain(self):
        self.pcb["lines"][4] = segment("GND",250,100,200,100)
        audit = self.review()
        leg = audit["decoupling"]["groundExits"]["C4.2"]
        self.assertEqual(leg["vias"],[])
        self.assertEqual(leg["sameTrace"],["C3.2"])
        self.assertTrue(any("C4.2" in s and "直达" in s for s in audit["pending"]))

    def test_same_run_assignment_and_return_net(self):
        self.spec.pcb_placement = {}
        self.pcb["pads"]["U1"]["pads"][1]["net"]="LOCAL"
        self.pcb["lines"][0]["net"]="LOCAL"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(placement_intent(root),{})
            (root/"pcb_plan.json").write_text(json.dumps(dict(main="U1",decapPairs={"C4":dict(vdd="1",vss="2")})))
            audit = self.review(placement_intent(root))
        self.assertTrue(any("分属不同地" in s for s in audit["pending"]))
        self.assertEqual(audit["decoupling"]["unassigned"],["C1","C2","C3"])

    def test_power_pour_or_missing_cam_is_not_a_measured_length(self):
        self.pcb["fills"] = [dict(net="3V3",layer=1,polygon=[[0,0,"L",30,0,30,20,0,20]])]
        a=self.review()
        self.assertIn("铺铜",a["decoupling"]["branches"][0]["unmeasured"])
        pending=[]
        obs=inspect_decoupling(self.spec,self.pcb,{}, {}, None,pending)
        self.assertEqual(obs["branches"],[])
        self.assertIn("CAM", pending[0])

    def test_return_link_is_measured_only_for_actual_ground_pins(self):
        self.spec.parts.append(Part("R1","C2"))
        self.spec.nets["GND"].remove("U1.2")
        self.spec.nets["GND"].append("R1.2")
        self.spec.nets["GND_LOCAL"]=["U1.2","U1.3","R1.1"]
        self.spec.net_props["GND_LOCAL"]={"kind":"signal"}
        self.spec.pin_names={"U1":{"2":"VSS","3":"PB2"}}
        self.pcb["pads"]["U1"]["pads"][1]["net"]="GND_LOCAL"
        self.pcb["pads"]["U1"]["pads"].append(land(3,"GND_LOCAL",50,180))
        self.pcb["pads"]["R1"]=dict(pads=[land(1,"GND_LOCAL",50,230),land(2,"GND",50,270)])
        self.pcb["lines"][0]=segment("GND_LOCAL",50,100,50,230)
        self.spec.pcb_placement={}
        leg,=self.review()["nets"]["GND_LOCAL"]["returnSpans"]
        self.assertEqual((leg["from"],leg["to"]),("U1.2","R1.1"))
        self.assertGreater(leg["landEdgeToEdgeMm"],2)


class PairAssignments(unittest.TestCase):
    def setUp(self):
        parts = [Part("U1","C10"),Part("J1","C2")]
        nets={"purple":["J1.A6","J1.B6","U1.1"],"green":["J1.A7","J1.B7","U1.2"]}
        self.spec=DesignSpec("usb","",(30,30),parts,nets)
        self.spec.copper_layers=6

    def test_unknown_names_and_empty_assignments(self):
        geometry={"J1":{"pins":[dict(pinNumber=k,pinName=n) for k,n in
                                (("A6","DP1"),("B6","DP2"),("A7","DM1"),("B7","DM2"))]}}
        self.assertTrue(any(v["code"]=="L22" for v in floating_pins(self.spec,geometry)))
        self.assertFalse(critical_paths(self.spec)["usb"]["purple"]["declared"])
        self.assertTrue(any("green" in v["message"] for v in lint(self.spec)))

    def test_unrelated_header_and_power_connections(self):
        self.spec.nets["green"].remove("J1.B7")
        self.spec.nets["extra"]=["J1.B7","U1.4"]
        self.assertEqual(critical_paths(self.spec)["usb"],{})
        self.spec.nets.pop("extra")
        self.spec.nets["green"].append("J1.B7")
        self.spec.net_props["green"]={"kind":"power"}
        self.assertEqual(critical_paths(self.spec)["usb"],{})

    def test_both_networks_listed_with_reversed_polarity(self):
        self.spec.differential_pairs=[DifferentialPair("fs","green","purple",1)]
        self.assertEqual(len(critical_paths(self.spec)["pairConflicts"]),2)
        self.spec.differential_pairs=[DifferentialPair("fs","purple","green",1)]
        self.assertEqual(critical_paths(self.spec)["pairConflicts"],[])
