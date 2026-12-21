import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from easyboard.design.critical import critical_paths, inspect_copper, priorities
from easyboard.design.pcb_place import plan_pcb, MIL, pads_from_plan
from easyboard.design.spec import DesignSpec, Part
from easyboard.eda.cli import no_pour_ids, remember_no_pour
from easyboard.review import record_findings, review_history


class Physical(unittest.TestCase):
    def setUp(self):
        self.spec = DesignSpec("test", "", (36, 32), [Part(r, "C1") for r in ["U1","X1","C1","C2"]],
            {"HF1":["U1.1","C1.1","X1.1"], "HF2":["U1.2","C2.1","X1.2"],
             "GND":["C1.2","C2.2","U1.3"], "VCC":["U1.4"]})
        self.spec.net_props["VCC"] = {"kind":"power", "currentMa":1200}
        def fp(r, offsets):
            return {"primitiveId": r, "pads": [dict(num=str(i), dx=x, dy=y, rot=0, layer=1,
                    net=self.spec.pins_by_ref()[r][str(i)], w=18, h=18, tht=r=="X1",shape="RECT")
                    for i,(x,y) in enumerate(offsets, 1)]}
        self.fps = {"U1":fp("U1", [(90,20),(90,-20),(-90,20),(-90,-20)]),
                    "X1":fp("X1",[(-50,0),(50,0)]),
                    "C1":fp("C1",[(-18,0),(18,0)]),"C2":fp("C2",[(-18,0),(18,0)])}

    def placed(self):
        plan=plan_pcb(self.spec,self.fps,(36*MIL,32*MIL),"cw")
        return {p["ref"]: p for p in plan["placements"]}, pads_from_plan(self.fps,plan)

    def test_feedback_group_precedes_other_passives_even_for_tht(self):
        positions, _ = self.placed()
        for ref in ("X1","C1","C2"):
            self.assertIn("P10", positions[ref]["rule"])
        self.assertLess(abs(positions["X1"]["x"]-positions["U1"]["x"]), 8*MIL)
        self.assertEqual(priorities(self.spec), {"HF1":"crystal","HF2":"crystal","VCC":"power"})

    def test_expert_override_preserved_and_measured(self):
        self.spec.pcb_placement = {"X1":{"atMm":[28,12],"rotation":270}}
        positions,pads = self.placed()
        self.assertAlmostEqual(positions["X1"]["x"]/MIL,28,places=2)
        self.assertEqual(positions["X1"]["rotation"],270)
        trace = dict(net="VCC",layer=1,x0=0,x1=36*MIL,y0=16*MIL,y1=16*MIL,width=6)
        data=dict(pads=pads, lines=[trace], vias=[], arcNets=["HF1","HF2"], copper=[1,2], fills=[])
        audit=inspect_copper(self.spec,data)
        self.assertIn((1,"VCC"), audit["clockWindows"][0]["projectedTracks"])
        self.assertEqual(len(audit["nets"]["VCC"]["narrowSegments"]),1)
        self.assertTrue(audit["pending"])

    def test_detour_reaches_review_even_without_right_angles(self):
        _, pads = self.placed()
        path = [(0,0), (40,0), (50,10), (60,10), (70,0), (100,0)]
        lines = [dict(net="DDR_D0", layer=1, x0=x, y0=y, x1=u, y1=v, width=7)
                 for (x,y),(u,v) in zip(path, path[1:])]
        result = inspect_copper(self.spec, dict(pads=pads, lines=lines, vias=[], arcNets=[], copper=[1,2], fills=[]))
        self.assertFalse(result["traceReview"]["rightAngles"])
        self.assertTrue(any("同轴凸起待核 1" in msg for msg in result["pending"]))

    def test_active_clock_is_not_a_crystal_pair(self):
        self.spec.nets["HF2"].remove("X1.2")
        self.spec.nets["VCC"].append("X1.2")
        self.spec.pin_names={"U1":{"1":"USB_DP","2":"USB_DM"}}
        paths=critical_paths(self.spec)
        self.assertEqual(paths["clocks"],[])
        self.assertTrue(paths["unclassified"])
        self.assertEqual(set(paths["usb"]),{"HF1","HF2"})


class Iterations(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        for run in ["01","02","03"]:
            (self.root/run/"steps").mkdir(parents=True)

    def test_old_regions_scoped_and_cache_failures_surface(self):
        for run, pcb in [("01","a"),("02","b"),("03","a")]:
            d=self.root/run
            (d/"report.json").write_text(json.dumps({"ids":{"pcbUuid":pcb}}))
            entry=dict(id=run, name="EasyBoard 孤岛禁铺", layer=1, ruleType=[7])
            rows=[entry,dict(entry,id="other",name="保护区"),dict(entry,id="rule",ruleType=[2])]
            (d/"steps/28_pcb_stitch.json").write_text(json.dumps({"output":{"noPourReadback":rows}}))
        self.assertEqual(no_pour_ids("a",self.root),["01","03"])
        self.assertEqual(no_pour_ids("b",self.root),["02"])
        remember_no_pour("a",[],self.root)
        self.assertEqual(no_pour_ids("a",self.root),[])
        with patch.object(Path, "write_text", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                remember_no_pour("a",["more"],self.root)

    def test_new_run_reopens_resolved_hypotheses(self):
        def stage(n):
            run=self.root/n
            return dict(pcbUuid="board",run=str(run),findings=review_history(run,"board"))
        record_findings(stage("01"),[("boot","首次编程数据脚")],[])
        self.assertEqual(stage("02")["findings"]["boot"]["state"],"待修复")
        record_findings(stage("02"),[],[("boot","手册串行编程表和本版网表逐端相符")])
        self.assertEqual(stage("02")["findings"]["boot"]["state"],"本版已复测")
        self.assertEqual(stage("03")["findings"]["boot"]["state"],"改版待复测")
        self.assertEqual(review_history(self.root/"03","another"),{})
        with self.assertRaises(ValueError):
            record_findings(stage("03"),[],[("missing","")])
