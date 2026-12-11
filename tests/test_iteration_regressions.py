import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch
from easyboard.datasheet import extract_pins
from easyboard.verify.pins import datasheet_covers
from easyboard.design.spec import DesignSpec
from easyboard.sim import build_model, check

ROOT=Path(__file__).resolve().parents[1]
def script(name):
    s=importlib.util.spec_from_file_location(name,ROOT/f"easyboard/skills/easyboard/scripts/{name}.py")
    m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m

class ModifyRoutingOptions(unittest.TestCase):
    def test_modify_forwards_route_choice_during_relayout(self):
        from easyboard.cli import main

        args = ["build", str(ROOT / "examples/stm32-min/spec.json"), "--target", "modify",
                "--relayout", "--decide", "agent"]
        for extra, expected in [([], True), (["--no-route"], False)]:
            with self.subTest(extra=extra), patch("easyboard.cli.EdaCli.find"), \
                    patch("easyboard.pipeline.modify", return_value={"runDir": ".", "ok": True}) as modify, \
                    patch("easyboard.digest.digest", return_value=""):
                self.assertEqual(main(args + extra), 0)
                self.assertTrue(modify.call_args.kwargs["relayout"])
                self.assertIs(modify.call_args.kwargs["route"], expected)


class PinEvidence(unittest.TestCase):
    def test_variant_and_continued_table_do_not_mix(self):
        header=["SOP16 Pin No.","Pin name","Type","Description"]
        tables=[(3,[header,["7","XI","IN","CH340T/R/G: external"],["","NC.","NC","CH340C: open"],
                        ["8","XO","OUT","CH340T/R/G: clock"],["","OUT#","OUT","CH340C: output"]]),
                (4,[["","","","continuation"],["13","DTR#","O","control"],["15","R232","I","CH340T/R/G/C: strap"],
                    ["15","TNOW","O","CH340B: transmit"]])]
        with patch("easyboard.datasheet._tables",return_value=tables):
            r=extract_pins(Path("fixture"),"SOP16",16,"CH340C",{"7","8","13","15"})
        self.assertEqual({k:v["name"] for k,v in r["pins"].items()},{"7":"NC.","8":"OUT#","13":"DTR#","15":"R232"})
        self.assertEqual(r["pins"]["15"]["page"],4)

    def test_claimed_alternates_must_all_have_evidence(self):
        self.assertTrue(datasheet_covers("STRAP/USBDM_DN1","USBDM_DN1/STRAP"))
        self.assertFalse(datasheet_covers("STRAP/USBDM_DN1","USBDP_DN1/STRAP"))
        self.assertFalse(datasheet_covers("D-","D+"))
        self.assertFalse(datasheet_covers("FAULT","FAULT#","Active-high fault output"))
        self.assertTrue(datasheet_covers("FAULT","FAULT#","Active-low open-drain output"))

    def test_active_low_prefix_preserves_channel_and_polarity(self):
        self.assertTrue(datasheet_covers("FAULT1", "#FAULT1", "Active-low open-drain output"))
        self.assertTrue(datasheet_covers("#FAULT2", "FAULT2#"))
        self.assertFalse(datasheet_covers("FAULT1", "#FAULT2", "Active-low open-drain output"))
        self.assertFalse(datasheet_covers("FAULT1", "#FAULT1", "Active-high output"))
        self.assertFalse(datasheet_covers("FAULT1", "#FAULT1"))

    def test_native_and_request_deadlines_cover_each_job(self):
        from easyboard.pipeline import route_job_budgets
        for count in (1,2):
            window, request = route_job_budgets(4,count)
            self.assertGreater(window, 300000)
            self.assertGreater(request, window * count)

    def test_explicit_native_job_budget_matches_spec_and_cli(self):
        from easyboard.design.spec import DesignSpec,SpecError
        from easyboard.pipeline import route_job_budgets
        from pathlib import Path
        import json
        d=json.loads((Path(__file__).resolve().parents[1]/"examples/stm32-min/spec.json").read_text())
        cfg=d.setdefault("pcb",{}).setdefault("routing",{})
        cfg["engineTimeoutSeconds"]=2400
        sp=DesignSpec.from_dict(d)
        self.assertEqual(route_job_budgets(4,2,sp.routing["engineTimeoutSeconds"]),(2400000,4920000))
        for invalid in (0,-2,True,8.5,"900"):
            cfg["engineTimeoutSeconds"]=invalid
            with self.assertRaisesRegex(SpecError,"engineTimeoutSeconds"):
                DesignSpec.from_dict(d)

    def test_separate_transceiver_power_domains(self):
        s=DesignSpec.from_dict({"project":{"name":"domains"},"parts":[{"ref":"U1","lcsc":"C5342108"},{"ref":"J1","lcsc":"C492405"}],
          "nets":{"5V":["J1.1","U1.3"],"3V3":["J1.2","U1.5"],"GND":["U1.2","J1.3"]},
          "netProps":{"3V3":{"source":"J1"},"5V":{"source":"J1"}}})
        m=build_model(s,{"C5342108":{"params":{"Voltage - Supply":"4.5V~5.5V"}}})
        vals={"v(5v)":4.97,"v(3v3)":3.30}
        c={x['item']:x['ok'] for x in check(m,vals,s)}
        self.assertTrue(c["U1.5 VIO 供电"]);self.assertTrue(c["U1.3 VCC 供电"])
        vals["v(3v3)"]=2.7
        self.assertFalse(next(x for x in check(m,vals,s) if x["item"]=="U1.5 VIO 供电")["ok"])

@unittest.skipUnless(importlib.util.find_spec("shapely"),"optional geometry dependencies")
class CopperEvidence(unittest.TestCase):
    def test_native_run_direct_trace_length_rejects_disconnected_layers(self):
        import tempfile
        from pathlib import Path
        import json
        m=script("trace_span")
        with tempfile.TemporaryDirectory() as temp:
            steps=Path(temp)/"steps";steps.mkdir()
            pads={"U1":{"pads":[{"num":str(i),"net":"wire","x":x,"y":0,"rot":0,"w":10,"h":10,"layer":1,"tht":False} for i,x in [(1,0),(2,100)]]}}
            fp={"U1":{"pads":[{"num":str(i),"shape":"RECT"} for i in [1,2]]}}
            lines=[{"net":"wire","x0":0,"y0":0,"x1":100,"y1":0,"width":5,"layer":1}]
            rows=[("pcb_prepare",{"footprints":fp}),("pcb_apply",{"pads":pads}),("pcb_stackup",{"copper":[1,15,16,2]}),
                  ("pcb_route",{"fills":[],"routed":{"arcs":[],"vias":[],"lines":lines}})]
            for i,(name,output) in enumerate(rows):
                (steps/f"{i}_{name}.json").write_text(json.dumps({"output":output}))
            data=m.run_readback(temp)
            self.assertAlmostEqual(m.measure(data,"wire","U1.1","U1.2")["landEdgeToEdgeMm"],90*.0254,places=4)
            data["lines"][0]["layer"]=2
            with self.assertRaisesRegex(ValueError,"中心线无法连通"):
                m.measure(data,"wire","U1.1","U1.2")

    def test_through_route_separates_inline_land_from_a_remote_protection_stub(self):
        m=script("trace_span")
        positions={"A":(0,0),"B":(200,0),"INLINE":(75,0),"ESD":(120,55),"OPEN":(120,100)}
        pads={r:{"pads":[dict(num="1",shape="RECT",x=x,y=y,w=10,h=10,rot=0,layer=1,tht=False,net="D")]}
              for r,(x,y) in positions.items()}
        def track(x0,y0,x1,y1):return dict(net="D",layer=1,width=8,x0=x0,y0=y0,x1=x1,y1=y1)
        geom={"copper":[1,15,16,2],"pads":pads,"lines":[track(0,0,200,0),track(120,0,120,55)],
              "vias":[],"fills":[],"arcNets":[]}
        out=m.measure(geom,"D","A.1","B.1")
        self.assertEqual(out["padBranchMm"],{"ESD.1":round(50*.0254,4),"INLINE.1":0})
        self.assertEqual(out["unreachedPads"],["OPEN.1"])
        self.assertAlmostEqual(out["landEdgeToEdgeMm"],180*.0254,4)

    def test_common_supply_pad_exits_keep_local_width_and_layer(self):
        m=script("trace_span")
        pad=dict(num="2",x=100,y=100,w=20,h=10,rot=0,shape="RECT",net="VIN",tht=False,layer=1)
        def line(ly,x,y,X,Y,w):return dict(net="VIN",layer=ly,x0=x,y0=y,x1=X,y1=Y,width=w)
        data={"pads":{"U2":{"pads":[pad]}},"lines":[line(1,100,100,125,100,5),
              line(1,125,100,300,100,48),line(2,100,100,130,100,20)],
              "vias":[],"fills":[{"net":"VIN","layer":2}],"arcNets":[]}
        rows=m.pad_exits(data,"VIN",["U2.2"])
        self.assertEqual(rows["sameNetFillLayers"],[2])
        exits=rows["pads"][0]["trackExits"]
        self.assertEqual([(q["widthMil"],q["layer"]) for q in exits],[(5,1)])
        self.assertAlmostEqual(exits[0]["firstSegmentMm"],15*.0254)

    def test_mirrored_contacts_include_full_branch_and_layer_change(self):
        m=script("trace_span")
        def pad(n,x,y):return {"num":n,"x":x,"y":y,"rot":0,"w":2,"h":2,"net":"D","layer":1,"shape":"RECT","tht":False}
        def line(ly,x,y,X,Y):return dict(net="D",layer=ly,x0=x,y0=y,x1=X,y1=Y,width=5)
        s={"pads":{"J":{"pads":[pad("A",0,0),pad("B",10,10)]},"U":{"pads":[dict(pad("1",40,0),layer=2)]}},
           "lines":[line(1,0,0,20,0),line(1,10,10,10,0),line(2,20,0,40,0)],"vias":[{"x":20,"y":0,"type":0,"net":"D"}],
           "copper":[1,15,16,2],"fills":[],"arcNets":[]}
        r=m.measure(s,"D","J.A","U.1")
        self.assertAlmostEqual(r["landEdgeToEdgeMm"],38*.0254,4)
        self.assertAlmostEqual(r["otherCenterlinesMm"],9*.0254,4)
        self.assertEqual(r["throughViasOnPath"],1)
        self.assertEqual(r["unreachedPads"],[])
        s["lines"] += [line(1,2,0,3,5),line(1,3,5,10,0)]
        with self.assertRaisesRegex(ValueError,"多条"):m.measure(s,"D","J.A","U.1")

    @unittest.skipUnless(importlib.util.find_spec("gerbonara"),"optional CAM dependencies")
    def test_same_net_etch_gap_after_virtual_cut(self):
        from shapely.geometry import box
        m=script("return_path")
        gap=.003
        img={"GTL":box(0,0,1,1).union(box(1+gap,0,2,1))}
        r=m.island_spacing(img,[],("GTL",.5,.5),("GTL",1.5,.5),"GTL",[0,0,2,1])
        self.assertAlmostEqual(r["clearanceMm"],gap)
        self.assertFalse(m.island_spacing(img,[],("GTL",.5,.5),("GTL",1.5,.5),"GTL",[0,0,.5,.5])["measured"])

class MachiningClearanceTest(unittest.TestCase):
    def test_world_coordinates_and_complete_circular_margin(self):
        import math
        from easyboard.design.clearance import SLOT_CLEAR
        from easyboard.design.slots import routing_exclusions
        slots = [{"kind":"circle","c": [995.12,2521.7075], "r":12.795},
                 {"kind":"poly","pts":[[0,1],[2,1],[2,4],[0,4]]}]
        circle, rect = routing_exclusions(slots, (-200,100))
        cx, cy = 795.12, 2621.7075
        for p,q in zip(circle, circle[1:] + circle[:1]):
            d = abs((q[0]-p[0])*(p[1]-cy)-(p[0]-cx)*(q[1]-p[1]))/math.dist(p,q)
            self.assertAlmostEqual(d,12.795+SLOT_CLEAR)
        self.assertEqual(rect[0],[-200-SLOT_CLEAR,101-SLOT_CLEAR])
        self.assertEqual(rect[2],[-198+SLOT_CLEAR,104+SLOT_CLEAR])

class IndependentTrialInputsTest(unittest.TestCase):
    def test_changing_trial_project_preserves_explicit_board_and_description(self):
        from easyboard.design.spec import DesignSpec
        from tempfile import TemporaryDirectory
        import json
        source = Path(__file__).resolve().parents[1]/"examples/stm32-min/spec.json"
        data=json.loads(source.read_text());data["project"]["board"]="Board1_4"
        with TemporaryDirectory() as td:
            path=Path(td)/"spec.json";path.write_text(json.dumps(data))
            trial=DesignSpec.load(path,project_name="independent-trial")
            self.assertEqual(trial.name,"independent-trial")
            self.assertEqual(trial.board_name,"Board1_4")
            self.assertEqual(trial.description,data["project"]["description"])
            self.assertEqual(json.loads(path.read_text()),data)

    def test_effective_build_input_survives_edit_and_contains_cli_overrides(self):
        from easyboard.design.spec import DesignSpec, spec_fingerprint
        from tempfile import TemporaryDirectory
        import json
        data=json.loads((Path(__file__).resolve().parents[1]/"examples/stm32-min/spec.json").read_text())
        with TemporaryDirectory() as td:
            f=Path(td)/"trial.json"
            f.write_text(json.dumps(data))
            spec=DesignSpec.load(f,project_name="trial-b",power_pour="off")
            f.write_text("{}")
        recorded=json.loads(spec.input_json)
        self.assertEqual(recorded["project"]["name"],"trial-b")
        self.assertEqual(recorded["pcb"]["power"]["pour"],"off")
        self.assertEqual(spec_fingerprint(recorded),spec.fingerprint)
        self.assertNotEqual(spec_fingerprint(data),spec.fingerprint)

    def test_placement_only_does_not_run_the_router(self):
        from easyboard.cli import main
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import json
        root=Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as td, patch("easyboard.design.route_plan.plan_offline", side_effect=AssertionError("unexpected routing")):
            out=Path(td)/"placement.json"
            result=main(["plan",str(root/"examples/stm32-min/spec.json"),"--footprints",
                         str(root/"tests/fixtures/stm32-min.footprints.json"),"--stage","placement","--out",str(out)])
            self.assertEqual(result,0)
            data=json.loads(out.read_text());self.assertTrue(data["ok"]);self.assertEqual(data["stage"],"placement")
            self.assertNotIn("routing",data)
