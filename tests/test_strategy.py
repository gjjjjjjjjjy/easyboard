"""重放真实的候选规划和原生步骤格式，比较诊断不改变工程或验收项。"""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from easyboard.cli import main
from easyboard.design.spec import DesignSpec
from easyboard.design.strategy import compare_layouts
from easyboard.iteration import handoff, save_handoff
from easyboard.review import review_context


def fixture():
    raw = {
        "project":{"name":"two-rows","board":"Original"},
        "board":{"layers":4, "stackup":"JLC04161H-7628","widthMm":34,"heightMm":22},
        "parts":[{"ref":ref,"lcsc":"C1"} for ref in ("U8","U9")],
        "nets":{"LINE_A":["U8.1","U9.1"],"LINE_B":["U8.2","U9.2"],"GND":["U8.3","U9.3"]},
        "pcb":{"placement":{"U8":{"atMm":[6,11]},"U9":{"atMm":[26,11],"rotation":180}},
               "routing":{"differentialPairs":[dict(name="LINK",positive="LINE_A",negative="LINE_B")]}}}
    fps = {ref:dict(primitiveId=ref,lcsc="C1",pads=[
        dict(num=str(pin),net="",dx=0,dy=y,w=26,h=26,rot=0,layer=1,shape="RECT",tht=False)
        for pin,y in ((1,45),(2,-45),(3,145))]) for ref in ("U8","U9")}
    return raw, fps


class StrategyTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def command(self, *args, status=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch("easyboard.cli.EdaCli.find") as find:
            self.assertEqual(main(list(map(str,args))),status,err.getvalue())
            find.assert_not_called()
        return out.getvalue()

    def test_two_adjacent_stations_guide_a_translation(self):
        from easyboard.design.strategy import _align, exploration_hint
        from easyboard.design.pcb_place import MIL
        pads = {ref:dict(x=x*MIL,y=y*MIL,pads=[
            dict(num="1",x=x*MIL,y=(y+1)*MIL),dict(num="2",x=x*MIL,y=(y-1)*MIL)])
            for ref,x,y in [("X",2,10),("K",8,6),("Z",20,8)]}
        issues = [dict(kind="corridor",pins=[[a+".1",b+".1"],[a+".2",b+".2"]])
                  for a,b in [("X","K"),("K","Z")]]
        self.assertEqual(_align("K",issues,pads),[11,9])
        self.assertIsNone(_align("K",issues[:1],pads))
        self.assertIn("--explore K",exploration_hint(issues))

    def test_same_poses_do_not_turn_a_limit_change_into_a_physical_fix(self):
        raw, fp = fixture()
        source = self.write("start.json",raw)
        path = self.write("pads.json",dict(footprints=fp,rotation="ccw"))
        variations = []
        for i in range(1,32):
            raw["pcb"]["routing"]["differentialPairs"][0]["maxSkewMm"] = 1+i/100
            variations.append(self.write(f"{i}.json",raw))
        result = self.root/"observed.json"
        self.command("plan",source,"--footprints",path,"--compare",*variations,"--out",result)
        data = json.loads(result.read_text())
        self.assertEqual((data["arrangements"],data["repeated"]),(1,31))
        self.assertTrue(all(row["conditions"] for row in data["attempts"]))
        error = data["original"]["blocked"][0]
        self.assertEqual((error["kind"],error["pins"][0]),("orientation",["U8.1","U9.1"]))
        self.command("plan",source,"--footprints",path,status=1)

    def test_opt_in_rotation_replans_without_editing_input(self):
        raw, fp = fixture()
        spec = DesignSpec.from_dict(raw)
        before = deepcopy((raw,fp))
        data = compare_layouts(spec,fp,"cw",explore=["U9"])
        self.assertEqual(before,(raw,fp))
        self.assertEqual(spec.pcb_placement["U9"]["rotation"],180)
        self.assertNotIn("toEngine",data["original"])
        trial = next(r for r in data["attempts"] if r["change"]["U9"]["rotation"]==0)
        self.assertEqual(trial["moved"],["U9"])
        self.assertEqual((trial["placement"],trial["blocked"],trial["conditions"]),([],[],[]))
        self.assertIn("toEngine",trial)

    def test_comparison_reports_unchanged_obstacle_despite_unrelated_move(self):
        raw, fp = fixture()
        raw["parts"].append(dict(ref="R1",lcsc="C1"))
        raw["pcb"]["placement"]["R1"] = {"atMm":[14,3]}
        fp["R1"] = dict(primitiveId="R1",lcsc="C1",pads=[deepcopy(fp["U9"]["pads"][0])])
        spec = DesignSpec.from_dict(deepcopy(raw))
        raw["pcb"]["placement"]["R1"]["atMm"][0]=16
        extra = self.write("unrelated.json",raw)
        data = compare_layouts(spec,fp,"ccw",candidates=[extra])
        change = data["attempts"][0]
        self.assertEqual(data["arrangements"],2)
        self.assertEqual(change["moved"],["R1"])
        self.assertAlmostEqual(change["actual"]["R1"]["atMm"][0],16,places=2)
        self.assertEqual(change["blocked"],data["original"]["blocked"])

    def test_same_placement_different_routing_and_new_overlap_stay_visible(self):
        raw, fp = fixture()
        spec = DesignSpec.from_dict(raw)
        alternative = deepcopy(raw)
        alternative["pcb"]["routing"]["differentialPairs"][0]["router"] = "native"
        engine = self.write("native.json",alternative)
        raw = deepcopy(raw)
        raw["pcb"]["placement"]["U9"].update(atMm=[6.5,11],rotation=0)
        overlap = self.write("overlap.json",raw)
        data = compare_layouts(spec,fp,"ccw",candidates=[engine,overlap])
        native, changed = data["attempts"]
        self.assertEqual(native["native"],["LINK"])
        self.assertFalse(native["repeat"])
        self.assertEqual(native["arrangement"],0)
        self.assertTrue(native["conditions"])
        self.assertIn("P6b",[r["id"] for r in changed["placement"]])
        self.assertEqual(changed["moved"],["U9"])

    def test_wrong_footprint_is_exposed_and_comparison_keeps_good_candidates(self):
        raw, fp = fixture()
        spec = DesignSpec.from_dict(raw)
        a = self.write("start.json",raw)
        b = self.write("pads.json",dict(footprints=fp,rotation="cw"))
        raw["parts"][0]["lcsc"]="C2"
        bad = self.write("bad.json",raw)
        data = compare_layouts(spec,fp,"cw",candidates=[bad,a])
        self.assertTrue(data["attempts"][0]["errors"])
        self.assertEqual(data["repeated"],1)
        self.command("plan",a,"--footprints",b,"--explore","U9","--out",a,status=2)
        self.assertEqual(json.loads(a.read_text())["parts"][0]["lcsc"],"C1")

    def test_rsi_can_replan_two_independent_pairs_without_changing_the_spec(self):
        raw, fp = fixture()
        raw["board"]["heightMm"] = 44
        for old, new in (("U8", "X2"), ("U9", "X3")):
            raw["parts"].append(dict(ref=new, lcsc="C1"))
            layout = raw["pcb"]["placement"]
            layout[new] = dict(layout[old], atMm=[layout[old]["atMm"][0], 33])
            fp[new] = dict(deepcopy(fp[old]), primitiveId=new)
        raw["nets"].update(A2=["X2.1", "X3.1"], B2=["X2.2", "X3.2"])
        raw["nets"]["GND"].extend(["X2.3", "X3.3"])
        raw["pcb"]["routing"]["differentialPairs"].append(dict(name="second", positive="A2", negative="B2"))
        source = self.write("board.json", raw)
        pads = self.write("pads.json", dict(footprints=fp, rotation="cw"))
        out = self.root/"result.json"
        args = ("plan", source, "--footprints", pads, "--explore", "U9", "X3", "--out", out)
        self.command(*args)
        independent = json.loads(out.read_text())
        self.assertNotIn("rsi", independent)
        self.assertTrue(all(r["blocked"] for r in independent["attempts"]))
        self.command(*args, "--rsi", 1)
        partial = json.loads(out.read_text())
        self.assertEqual(partial["rsi"]["trials"], 1)
        self.assertIn("仍受阻", partial["rsi"]["stop"])
        text = self.command(*args, "--rsi", 8)
        result = json.loads(out.read_text())
        self.assertIn("推进 2 轮", text)
        self.assertEqual(result["rsi"]["trials"], 2)
        stages = [result["attempts"][i] for i in result["rsi"]["steps"]]
        self.assertEqual([len(r["blocked"]) for r in stages], [1, 0])
        self.assertEqual(stages[-1]["change"], {"X3":{"rotation":0}, "U9":{"rotation":0}})
        self.assertEqual(stages[-1]["placement"], [])
        self.assertIn("toEngine", stages[-1])
        self.assertEqual(json.loads(source.read_text()), raw)
        self.assertEqual(json.loads(pads.read_text())["footprints"], fp)

    def test_rsi_preserves_alternate_model_choices_and_checks_arguments(self):
        raw, fp = fixture()
        original = self.write("start.json", raw)
        pads = self.write("pads.json", dict(footprints=fp, rotation="cw"))
        args = ("plan", original, "--footprints", pads)
        self.command(*args, "--rsi", 3, status=2)
        self.command(*args, "--explore", "U9", "--rsi", 0, status=2)
        self.command(*args, "--explore", "U9", "--rsi", 3, "--out", original, status=2)
        spec = DesignSpec.from_dict(deepcopy(raw))
        raw["pcb"]["routing"]["differentialPairs"][0]["router"] = "native"
        alternate = self.write("alternate.json", raw)
        data = compare_layouts(spec, fp, "cw", candidates=[alternate], explore=["U9"], rsi=1)
        self.assertEqual(data["attempts"][0]["native"], ["LINK"])
        self.assertTrue(data["attempts"][0]["conditions"])
        self.assertEqual(data["rsi"]["steps"], [1])
        native = compare_layouts(DesignSpec.load(alternate), fp, "cw", explore=["U9"], rsi=4)
        self.assertEqual(native["rsi"]["trials"], 0)
        self.assertIn("原生差分待量", self.command("plan", alternate, "--footprints", pads,
                                               "--explore", "U9", "--rsi", 4))

    def test_rsi_leaves_unassigned_pairs_to_design_review(self):
        raw, fp = fixture()
        for old, new in (("LINE_A", "USB_DP"), ("LINE_B", "USB_DM")):
            raw["nets"][new] = raw["nets"].pop(old)
        del raw["pcb"]["routing"]
        data = compare_layouts(DesignSpec.from_dict(raw), fp, "cw", explore=["U9"], rsi=3)
        self.assertEqual(data["attempts"], [])
        self.assertEqual(sorted(data["rsi"]["unassigned"]), ["USB_DM", "USB_DP"])

    def test_rsi_rejects_new_failures_and_repeated_geometry(self):
        from easyboard.design.strategy import _advance
        def failed(pair, kind):
            return dict(pair=pair, kind=kind, pins=[["A.1","B.1"],["A.2","B.2"]])
        original = dict(blocked=[failed("one","orientation"), failed("two","corridor")])
        def candidate(*problems):
            return dict(blocked=list(problems), placement=[], conditions=[])
        self.assertFalse(_advance(original, candidate(failed("other","corridor"))))
        self.assertFalse(_advance(original, candidate(failed("two","orientation"))))
        self.assertFalse(_advance(original, dict(candidate(), placement=[dict(id="P6b")])))
        self.assertFalse(_advance(original, dict(candidate(), conditions=["布线条件"])))
        self.assertTrue(_advance(original, candidate(failed("one","corridor"),failed("two","corridor"))))
        self.assertFalse(_advance(original, candidate(*original["blocked"])))

    def test_only_opt_in_iteration_reads_the_matching_run_failure(self):
        raw, fp = fixture()
        spec = DesignSpec.from_dict(raw)
        source = self.write("spec.json", raw)
        pads = self.write("prior/steps/22_pcb_prepare.json", dict(name="pcb_prepare",
                          output=dict(footprints=fp,rotation="cw")))
        self.write("prior/spec.json", raw)
        self.write("prior/report.json", dict(ok=False, specSha256=spec.fingerprint, steps=[
            dict(name="differential_check", ok=False, summary="参考地缺口")]))
        args = ("plan", source, "--footprints", pads, "--explore", "U9")
        self.assertNotIn("参考地缺口", self.command(*args))
        self.assertIn("参考地缺口", self.command(*args, "--rsi", 2))
        raw["project"]["name"] = "different"
        self.write("spec.json", raw)
        self.assertNotIn("参考地缺口", self.command(*args, "--rsi", 2))

    def test_repeated_signal_failure_keeps_different_measurements(self):
        p = self.root/"run"
        p.mkdir()
        si = dict(ok=False, problems=[], pairs=[dict(name="LINK", problems=["缺口 2"])])
        report = dict(ids={"pcbUuid":"target"}, ok=False, signalIntegrity=si,
                      steps=[dict(name="differential_check", ok=False, summary="LINK：缺口 2")])
        self.write("run/report.json", report)
        ctx = review_context(None, p, None, [])
        ctx["critical"] = dict(pending=["差分复量 LINK 缺口 2", "差分复量 LINK 缺口 3", "叠层待核"])
        data = handoff(ctx,complete=True)
        self.assertEqual([row["issue"] for row in data["issues"]],
                         ["LINK：缺口 2","差分复量 LINK 缺口 3","叠层待核"])
        report["steps"][0]["summary"] = "其他失败"
        self.write("run/report.json",report)
        self.assertEqual(handoff(ctx,complete=True)["total"], 5)

    def test_one_pass_lists_every_finding_without_repeating_the_header(self):
        items = [f"待核{i}" for i in range(14)]
        run = self.write("multi/report.json",dict(ids=dict(pcbUuid="B123"),ok=True,
                         critical=dict(pending=items),steps=[])).parent
        text = self.command("review",run,"--brief","--all-pages")
        self.assertEqual(text.count("PCB B123"),1)
        info = json.loads(self.command("review",run,"--brief","--json","--all-pages"))
        self.assertEqual([item["issue"] for item in info["issues"]],items)
        page2 = self.command("review",run,"--brief","--page",2)
        self.assertIn("PCB B123",page2)
        self.assertIn("待核7",page2)
        self.assertNotIn("铜线 已回读",page2)
        self.command("review",run,"--brief","--page",2,"--all-pages",status=2)

    def test_local_trials_reuse_only_identical_poses_under_same_conditions(self):
        from easyboard.design.strategy import _evaluate
        from easyboard.design.route_plan import plan_routing
        raw, fp = fixture()
        spec = DesignSpec.from_dict(raw)
        measured = []
        with patch("easyboard.design.strategy.plan_routing", wraps=plan_routing) as route:
            a = _evaluate(spec, fp, "cw", "chamfer45", 8, measured)[0]
            b = _evaluate(spec, fp, "cw", "chamfer45", 8, measured)[0]
            self.assertEqual(a,b)
            self.assertEqual(route.call_count,1)
            raw["pcb"]["placement"]["U9"]["rotation"]=0
            c = _evaluate(DesignSpec.from_dict(raw), fp, "cw", "chamfer45", 8, measured)[0]
            self.assertEqual(route.call_count,2)
            self.assertFalse(c["blocked"])

    @unittest.skipUnless(find_spec("shapely"), "端点支线测量需要 CAM 依赖")
    def test_local_tap_moves_only_the_selected_part(self):
        raw, fp = fixture()
        raw["pcb"]["placement"]["U9"]["rotation"] = 0
        raw["parts"].append(dict(ref="R8",lcsc="C1"))
        raw["pcb"]["placement"]["R8"] = dict(atMm=[27,4])
        fp["R8"] = dict(primitiveId="R8",lcsc="C1",pads=[dict(fp["U9"]["pads"][0],dy=0)])
        raw["nets"]["LINE_A"].append("R8.1")
        raw["pcb"]["routing"]["differentialPairs"][0]["terminalTap"] = dict(pin="R8.1",at="U9.1",maxMm=2)
        spec = DesignSpec.from_dict(raw)
        out = compare_layouts(spec,fp,"cw",explore=["R8"],rsi=2)
        self.assertEqual(out["original"]["blocked"][0]["kind"],"tap")
        last = out["attempts"][out["rsi"]["steps"][-1]]
        self.assertEqual(last["moved"],["R8"])
        self.assertEqual(last["blocked"],[])
        self.assertEqual(last["conditions"],[])
        self.assertEqual(spec.pcb_placement["R8"],dict(atMm=[27,4]))

    def test_reference_sites_distinguish_requested_and_observed_vias(self):
        from easyboard.review import reference_sites
        from easyboard.iteration import reference_vias
        void = dict(layer=15,centerSamples=4,viasInVoid=[
            dict(net="CC",xyMm=[2.54,5.08]), dict(net="AUX",xyMm=[2.54,5.08])])
        branch = dict(referenceVoids=[void])
        result = dict(pairs=[dict(orientations={"A":branch,"B":branch})])
        first = dict(net="CC", x=100, y=200)
        second = dict(net="AUX", x=100, y=200)
        record = dict(input=dict(vias=[],pourNet="GND",signalVias=[first]),
                      output=dict(status=dict(state="completed",partial=False),routed=dict(vias=[first,second])))
        path = "steps/28_pcb_route.json"
        self.write(path,record)
        sites = reference_sites(result, self.root)
        self.assertEqual([s["net"] for s in sites], ["AUX","CC"])
        self.assertEqual([s["inRouteRequest"] for s in sites], [False,True])
        self.assertTrue(all(s["seenAfterRouting"] for s in sites))
        lines = [dict(net="AUX",layer=layer,x0=100,y0=200,x1=102,y1=250) for layer in (1,17)]
        lines.append(dict(net="AUX",layer=2,x0=100,y0=210,x1=100,y1=190))
        linked = reference_sites(result,self.root,copper=dict(lines=lines))
        self.assertEqual([site["endpointLayers"] for site in linked], [[1,17],[]])
        self.assertIn("1 个孔在原生布线后已有",reference_vias(dict(referenceSites=sites)))
        record["output"]["status"]["partial"] = True
        self.write(path,record)
        self.assertTrue(all("seenAfterRouting" not in s for s in reference_sites(result, self.root)))
        record["output"]["status"]["partial"] = False
        del record["input"]["signalVias"]
        self.write(path,record)
        self.assertTrue(all("inRouteRequest" not in s for s in reference_sites(result, self.root)))

    def run_record(self, name, faults, action="pcb_route", *, pcb="target", partial=False):
        errors = [dict(errorType="connection",net=net,
                       obj1=dict(typeName="SMD Pad",suffix=f"({net}): {pin}"),pos=dict(x=x,y=17))
                  for net,pin,x in faults]
        success = len(errors)==0 and not partial
        report = dict(project="project",ids={"pcbUuid":pcb},ok=success,
                      pcbDrc={"byCategory":{"connection":len(errors)}},steps=[dict(name=action,ok=success)])
        run = self.write(f"{name}/report.json",report).parent
        rows = [dict(name="connection",list=errors)] if errors else []
        self.write(f"{name}/steps/12_{action}.json",dict(output=dict(
            status=dict(state="completed",partial=partial),drc=rows)))
        return run

    def test_inspection_after_local_edit_uses_same_board_readback(self):
        run = self.write("local/report.json", dict(project="p", ids={"pcbUuid":"target"}, ok=True,
            pcbDrc={"byCategory":{}},steps=[dict(name="pcb_reroute",ok=True),
                 dict(name="pcb_inspect",ok=True),dict(name="differential_check",ok=True)])).parent
        def coverage():
            return handoff(review_context(None,run,None,[]))["coverage"]
        def result(pcb,count):
            self.write("local/steps/02_pcb_inspect.json",dict(input=dict(pcbUuid=pcb),
                       output=dict(ready=True,drc=dict(errors=count))))
        result("target",0)
        self.assertEqual(coverage()["DRC"],"0")
        self.assertNotIn("布线前 DRC",coverage())
        result("target",3)
        self.assertEqual(coverage()["DRC"],"3")
        result("other",0)
        self.assertEqual(coverage()["DRC"],"检查对象待核")
        result("target",None)
        self.assertEqual(coverage()["DRC"],"未取得原生结果")
        result("target",0)
        report = json.loads((run/"report.json").read_text())
        report["steps"].append(dict(name="pcb_apply",ok=True))
        self.write("local/report.json",report)
        self.assertNotIn("DRC",coverage())

    def test_same_board_progress_is_in_handoff_and_cli(self):
        stuck = ("BUS","X1_5",200)
        first = self.run_record("01",[stuck, ("PWR","C4_1",5)],"pcb_reroute")
        self.run_record("02",[],pcb="other")
        self.write("03/report.json",dict(project="project",ids={"pcbUuid":"target"},steps=[]))
        last = self.run_record("04",[stuck])
        auto = json.loads(self.command("review",last,"--brief","--json"))
        explicit = json.loads(self.command("review",last,"--brief","--compare-routing",first,"--json"))
        self.assertEqual(auto,explicit)
        delta=auto["routeProgress"]
        self.assertEqual((delta["before"],delta["after"]),(2,1))
        self.assertEqual(delta["repeated"][0]["pads"],["X1_5"])
        self.assertEqual(delta["cleared"][0]["pads"],["C4_1"])
        out = StringIO()
        with redirect_stdout(out):
            save_handoff(last,announce=True)
        self.assertIn("X1_5",out.getvalue())
        self.assertIn(out.getvalue().strip(),(last/"handoff.md").read_text())
        clean = self.run_record("05",[])
        fresh = handoff(review_context(None,clean,None,[]))
        self.assertEqual(fresh["routeProgress"]["after"],0)
        self.assertEqual(fresh["issues"],[])

    def test_equal_totals_moved_faults_and_partial_measurement(self):
        original = self.run_record("01",[("VIN","U3_2",100),("VIN","U3_2",100)])
        moved = self.run_record("02",[("VIN","U3_2",100),("VIN","U3_2",150)])
        change = handoff(review_context(None,moved,None,[]))["routeProgress"]
        self.assertEqual(change["repeated"][0]["count"],1)
        self.assertEqual(change["added"][0]["editorPosition"],(150,17))
        self.assertEqual(change["cleared"][0]["editorPosition"],(100,17))
        partial = self.run_record("03",[],partial=True)
        self.assertNotIn("routeProgress",handoff(review_context(None,partial,None,[])))
        self.command("review",partial,"--compare-routing",original,"--brief",status=2)
        other = self.run_record("04",[],pcb="other")
        self.assertNotIn("routeProgress",handoff(review_context(None,other,None,[])))
        self.command("review",other,"--brief","--compare-routing",original,status=2)
