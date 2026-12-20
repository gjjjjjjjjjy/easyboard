import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from easyboard.design.critical import critical_paths, priorities
from easyboard.design.netclass import net_props
from easyboard.design.physical_zones import inspect_zones
from easyboard.design.power import power_needs, plan_power_regions
from easyboard.design.pours import plan_pours
from easyboard.design.spec import DesignSpec, SpecError
from easyboard.iteration import handoff, render_handoff
from easyboard.review import review_context, record_findings


class Zones(unittest.TestCase):
    def setUp(self):
        refs = ("J1","F1","J2","F2")
        self.groups = [["J1.1","F1.1"],["J2.1","F2.1"]]
        self.raw={"project":{"name":"zone"},"board":{"widthMm":40,"heightMm":30},
            "parts":[dict(ref=r,lcsc="C1") for r in refs],"nets":{"5V":[r+".1" for r in refs]},
            "netProps":{"5V":{"kind":"power","currentMa":1100,"pourGroups":self.groups}}}
        self.pads={r+".1":dict(num="1",net="5V",x=x,y=200,w=20,h=24) for r,x in zip(refs,[100,180,1050,1150])}
        self.raw["pcb"]={"routing":{"reviewWindows":[dict(name="isolate",layer=1,marginMm=.1,
                        purpose="noPour",pins=["J2.1"],reason="封装净空")]}}
        self.pcb=dict(copper=[1,2],fills=[dict(net="5V",layer=1,polygon=[[0,0,"L",30,0,30,30,0,30]])],
            regions=[dict(layer=1,rules=[7],path=[1000,160,"L",1100,160,1100,240,1000,240],name="隔离",id="region")])

    def test_separate_regions_and_readback(self):
        spec=DesignSpec.from_dict(self.raw)
        props=net_props(spec)
        pads={k.split(".")[0]:{"pads":[v]} for k,v in self.pads.items()}
        needs=power_needs(spec,props,pads)["needs"]
        regs=plan_power_regions(needs,pads,(1600,1200))
        plan=plan_pours(props,pads,(1600,1200),"GND",regs)
        self.assertEqual(len(plan["regions"]["5V"]["groups"]),2)
        pending=[]
        obs=inspect_zones(spec,self.pcb,self.pads,pending)
        self.assertEqual([q["shared"] for q in obs["power"]],[[0],[]])
        self.assertTrue(any("J2.1" in note for note in pending))
        window=obs["windows"][0]
        self.assertTrue(window["maskCovered"])
        self.assertEqual(window["pourMm2"],0)
        self.pcb["regions"][0]["name"]="EasyBoard 孤岛禁铺"
        self.pcb["fills"][0]["polygon"]=[[0,0,"L",130,0,130,30,0,30]]
        window=inspect_zones(spec,self.pcb,self.pads,[])["windows"][0]
        self.assertFalse(window["maskCovered"])
        self.assertGreater(window["pourMm2"],0)

    def test_invalid_windows_or_groups_exposed(self):
        self.raw["pcb"]["routing"]["reviewWindows"][0]["layer"]=3
        with self.assertRaises(SpecError):
            DesignSpec.from_dict(self.raw)
        del self.raw["pcb"]
        for value in ([],[["X1.3","J1.1"]],[self.groups[0],self.groups[0][::-1]]):
            self.raw["netProps"]["5V"]["pourGroups"]=value
            with self.assertRaises(SpecError):
                DesignSpec.from_dict(self.raw)

    def test_fast_lane_hint_from_pin(self):
        self.raw["nets"]["A"]=["J1.2","J2.2"]
        self.raw["pinNames"]={"J1":{"2":"MIPI_D0_P"}}
        spec=DesignSpec.from_dict(self.raw)
        self.assertIn("A",critical_paths(spec)["fast"])
        self.assertEqual(priorities(spec)["A"],"highSpeed")
        self.assertEqual(spec.differential_pairs,[])


class Iteration(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def run_case(self,n,step,ok,board="target"):
        p=self.root/n
        p.mkdir()
        data=dict(ids=dict(pcbUuid=board),steps=[dict(name=step,ok=ok,summary=n)],ok=ok)
        (p/"report.json").write_text(json.dumps(data))
        return review_context(None,p,None,[])

    def test_retest_includes_previous_evidence_until_remeasured(self):
        first = self.run_case("01", "pcb_route", True)
        first["findings"] = record_findings(first, [("input", "入口到稳压器压降")], [])
        record_findings(first, [], [("input", "满载 80 mV，见电源记录")])
        self.assertEqual(handoff(first)["total"], 0)
        other = self.run_case("02", "pcb_route", True, "other")
        self.assertEqual(handoff(other)["total"], 0)
        again = self.run_case("03", "pcb_route", True)
        brief = handoff(again)
        self.assertEqual(brief["reviewed"], 0)
        self.assertEqual(brief["issues"][0]["kind"], "改版待复测")
        self.assertIn("上次依据 满载 80 mV", render_handoff(brief))
        again["findings"] = record_findings(again, [("input", "换料后超标")], [])
        self.assertNotIn("previousEvidence", handoff(again)["issues"][0])
        record_findings(again, [], [("input", "新器件满载 75 mV")])
        self.assertEqual(handoff(again)["total"], 0)

    def test_long_failure_list_is_resumable_across_sessions(self):
        old=self.run_case("01","check_pcb",False)
        record_findings(old,[("ISP","首次编程")],[])
        self.run_case("02","pcb_route",False,"other")
        again=self.run_case("03","check_pcb",False)
        steps=self.root/"03"/"steps"
        steps.mkdir()
        (steps/"03_check_pcb.json").write_text(json.dumps(dict(output=dict(rules=[
            dict(id="P6b",ok=False,detail=[str(i) for i in range(8)])]))))
        brief=handoff(again)
        self.assertEqual((brief["total"],brief["pages"]),(9,2))
        self.assertIn("换方法",render_handoff(brief))
        self.assertIn("ISP",render_handoff(brief))
        self.assertIn("7",render_handoff(handoff(again,2)))
        from easyboard.iteration import save_handoff
        save_handoff(again["run"])
        self.assertIn("第 2/2 页",(self.root/"03"/"handoff.md").read_text())
        self.assertEqual(handoff(self.run_case("04","check_pcb",True))["total"],1)
        with self.assertRaises(ValueError):
            handoff(again,0)
