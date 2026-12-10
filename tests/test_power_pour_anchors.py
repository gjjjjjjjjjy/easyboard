import unittest

from easyboard.design.netclass import net_props
from easyboard.design.power import power_needs, plan_power_regions
from easyboard.design.pours import plan_pours
from easyboard.design.spec import DesignSpec, SpecError


class LocalPowerPourTest(unittest.TestCase):
    def raw(self,anchors):
        refs=("J1","F1","J2")
        return {"project":{"name":"local-pour"},"board":{"widthMm":40,"heightMm":30},
                "parts":[{"ref":r,"lcsc":"C1"} for r in refs],"nets":{"5V":[r+".1" for r in refs]},
                "netProps":{"5V":{"kind":"power","currentMa":1100,"pourAnchors":anchors}}}

    def test_local_trunk_leaves_distant_branch_for_routing(self):
        spec=DesignSpec.from_dict(self.raw(["J1.1","F1.1"]))
        pads={r:{"pads":[{"num":"1","net":"5V","x":x,"y":200,"w":20,"h":24}]} for r,x in (("J1",100),("F1",180),("J2",1200))}
        props=net_props(spec)
        needs=power_needs(spec,props,pads)["needs"]
        self.assertEqual(needs[0]["rule"],"E2")
        regions=plan_power_regions(needs,pads,(1600,1200))
        plan=plan_pours(props,pads,(1600,1200),"GND",regions,reference_layers=(15,16),outer_ground=False)
        self.assertEqual(plan["regions"]["5V"]["padsOutside"],["J2.1"])
        self.assertEqual([p["layer"] for p in plan["pours"] if p["net"]=="GND"],[15,16])
        pads["F1"]["pads"][0]["net"]="3V3"
        with self.assertRaisesRegex(ValueError,"F1.1"):
            power_needs(spec,props,pads)

    def test_unknown_wrong_or_duplicate_pads_and_disabled_pours_are_rejected(self):
        for pins in (["J1.1"],["J1.1","F1.2"],["J1.1","J1.1"],["J1.1",[]]):
            with self.assertRaises(SpecError):
                DesignSpec.from_dict(self.raw(pins))
        raw=self.raw(["J1.1","F1.1"])
        raw["netProps"]["5V"]["pour"]=False
        with self.assertRaises(SpecError):
            DesignSpec.from_dict(raw)
