"""实际覆铜、差分局部禁铺和密脚地回流。"""
import json
from importlib.util import find_spec
from pathlib import Path
import shutil
import subprocess
import unittest

from easyboard.design.ground import dense_spoke_widths, plan_ground_vias
from easyboard.design.physical_zones import inspect_zones, routed_keepouts, zone_summary, validate_windows
from easyboard.design.spec import DesignSpec
from easyboard.design.route_plan import plan_offline, load_footprints
from easyboard.design.stackup import COPPER_LAYERS

ROOT = Path(__file__).resolve().parents[1]


class OuterCopper(unittest.TestCase):
    def test_presence_and_power_groups_are_independent(self):
        raw = dict(project=dict(name="surfaces"), board=dict(layers=6, widthMm=20,heightMm=20),
                   parts=[dict(ref=x,lcsc="C1") for x in ("J1","J2")],
                   nets={"5V":["J1.1","J2.1"],"GND":["J1.2","J2.2"]}, netProps={"5V":{"pour":True}})
        spec = DesignSpec.from_dict(raw)
        pads = {p:dict(net=n,x=120,y=110) for n,ends in spec.nets.items() for p in ends}
        ground = [dict(layer=i,net="GND",polygon=[[0,0,"L",20,0,20,20,0,20]]) for i in (1,15,18,2)]
        for fills, labels in [(ground,("顶有","底有")), (ground[1:-1],("顶未读到","底未读到"))]:
            z = inspect_zones(spec,dict(fills=fills),pads,[],power_nets=["5V"])
            for label in labels:
                self.assertIn(label,zone_summary(z))
            self.assertEqual(z["observedPower"]["5V"]["layers"],[])
            self.assertEqual(z["power"][0]["shared"],[])

    def test_native_class_uses_explicit_width_steps(self):
        data = json.loads((ROOT/"examples/stm32-min/spec.json").read_text())
        data["board"].update(layers=6, stackup="JLC06161H-3313")
        fp,dr=load_footprints(ROOT/"tests/fixtures/stm32-min.footprints.json")
        plan=plan_offline(DesignSpec.from_dict(data),fp,dr)
        for c in plan["routing"]["engine"]["config"]["classes"]:
            self.assertGreaterEqual(min(c["widths"])*.0254,.102)
            self.assertEqual(min(c["widths"]),c["neck"])
            self.assertEqual(max(c["widths"]),c["width"])

    def test_tight_host_preserves_full_clearance(self):
        lands = [dict(x=300+19.6*i, y=300,w=11.8,h=59.1,num=str(i),net="GND" if i==0 else "IO")
                 for i in range(-4,4)]
        pads = {"U5":dict(x=300,y=500,pads=lands)}
        widths = dense_spoke_widths(pads,"GND",floor_mil=10)
        self.assertEqual(widths,{"U5.0":11.3})
        via, = plan_ground_vias(pads,(800,800),"GND",strap_widths=widths)["vias"]
        self.assertGreaterEqual(19.6-11.8/2-via["widthMil"]/2,8)
        self.assertEqual(dense_spoke_widths(pads,"GND",floor_mil=11.6),{})

    def test_inner_contact_escapes_card_hull_without_crossing_slot(self):
        pads={"J1":dict(x=505,y=400,pads=[
            dict(num="P",x=420,y=400,w=65,h=32,net="GND"),
            dict(num="M1",x=290,y=530,w=70,h=50,net="SH"),
            dict(num="M2",x=790,y=270,w=70,h=50,net="SH")])}
        res = plan_ground_vias(pads,(1100,850),"GND",connectors={"J1"})
        via,=res["vias"]
        self.assertLess(via["x"],255)
        self.assertEqual(via["y"],400)
        blocked=plan_ground_vias(pads,(1100,850),"GND",connectors={"J1"},
                                  slots=[dict(kind="circle",c=(340,400),r=10)])
        # The slot closes the left escape. A vertical exit remains available.
        remaining, = blocked["vias"]
        self.assertEqual(remaining["x"],420)
        self.assertGreater(abs(remaining["y"]-400),155)

    @unittest.skipUnless(find_spec("shapely"), "CAM 依赖")
    def test_pairs_clear_only_local_layers_follow_actual_route(self):
        from shapely.geometry import Polygon, Point
        pair = dict(name="bus",positive="DP",negative="DM")
        lines=[dict(layer=1,net=n,x0=50,y0=y,x1=150,y1=y,width=6.7) for n,y in (("DP",100),("DM",119))]
        route=dict(lines=lines,arcs=[],vias=[])
        area,=routed_keepouts([pair],[],route,{},(0,0,500,500),COPPER_LAYERS[6])
        self.assertEqual(area["layer"],1)
        poly=Polygon(area["points"])
        self.assertTrue(poly.covers(Point(100,100-16-3.35)))
        self.assertFalse(poly.covers(Point(200,200)))
        lines.append(dict(layer=2,net="DM",x0=150,y0=119,x1=210,y1=179,width=6.7))
        both=routed_keepouts([pair],[],route,{},(0,0,500,500),COPPER_LAYERS[6])
        self.assertEqual([m["layer"] for m in both],[1,2])

    @unittest.skipUnless(find_spec("shapely"), "CAM 依赖")
    def test_windows_only_write_explicit_outer_clearance(self):
        win=dict(name="clock",layer=1,pins=["Y2.1"],marginMm=.254,purpose="noPour",reason="case")
        pads={"Y2":dict(pads=[dict(x=110,y=110,w=40,h=20,num="1")])}
        def draw():
            return routed_keepouts([],[win],{},pads,(0,0,400,500),COPPER_LAYERS[6])
        self.assertEqual(draw(),[])
        win.update(write=True,layer=6)
        row, = draw()
        self.assertEqual(row["layer"],2)
        self.assertLess(min(x for x,y in row["points"]),80)
        for field in (dict(layer=2),dict(write="on"),dict(purpose="quiet")):
            self.assertTrue(validate_windows([{**win,**field}],{"Y2.1"},6))

    @unittest.skipUnless(shutil.which("node"), "需 Node 运行原生脚本模拟测试")
    def test_update_replaces_only_the_previous_owned_geometry(self):
        source=(ROOT/"easyboard/eda/js/pcb_local_zones.js").read_text()
        code="""const assert = require("node:assert/strict");
const run = new (async()=>{}).constructor("eda","__CLI__",SOURCE);
const regions=new Map();
const create=async (layer,path,types,name)=>{
  const id=name;
  const x={getState_Layer:()=>layer,getState_RuleType:()=>types,getState_PrimitiveId:()=>id,
    getState_ComplexPolygon:()=>({getSource:()=>path})};
  regions.set(id,x);
  return x;
};
const eda={pcb_PrimitiveRegion:{create,get:async id=>regions.get(id),getAll:async()=>[...regions.values()],
  delete:async ids=>ids.forEach(id=>regions.delete(id))},pcb_MathPolygon:{createPolygon:p=>p},
  pcb_PrimitivePour:{rebuildAllCopperRegions:async()=>[]},pcb_Drc:{check:async()=>[]},
  pcb_Document:{save:async()=>true}};
(async()=>{
  await create(1,[0,0,'L',1,0,1,1],[7],'customer');
  const masks=[{name:'auto',layer:1,points:[[1,1],[2,1],[2,2]]}];
  const {records}=await run(eda,{args:{previous:[],masks,fills:[]}});
  const changed=[{...records[0],path:[1,1]}];
  await assert.rejects(run(eda,{args:{previous:changed,masks:[],fills:[]}}));
  assert.equal(regions.size,2);
  await run(eda,{args:{previous:records,masks:[],fills:[]}});
  assert.deepEqual([...regions.keys()],['customer']);
})().catch(e=>{console.error(e);process.exitCode=1});
""".replace("SOURCE",json.dumps(source))
        subprocess.run(["node","-e",code],check=True)

    def test_clock_compares_real_loads_without_relying_on_reference_numbers(self):
        from easyboard.design.lint import lint
        raw=dict(project=dict(name="clock"),board=dict(layers=6,widthMm=30,heightMm=20),
                 parts=[dict(ref=x,lcsc="C2") for x in ("U3","Y2","C60","C7","C3")],
                 nets={"OSC_A":["U3.4","Y2.1","C60.1"],"OSC_B":["U3.5","Y2.2","C7.1"],
                       "GND":["U3.6","C3.1","C60.2","C7.2"],"3V3":["C3.2","U3.7"]})
        pins=["U3.4","U3.5","Y2.1","Y2.2","C3.1","C3.2","C7.1","C7.2"]
        win=dict(name="xtal",layer=1,pins=pins,marginMm=.2,purpose="quiet",reason="timing")
        raw["pcb"]={"routing":{"reviewWindows":[win]}}
        def findings():
            return [it for it in lint(DesignSpec.from_dict(raw)) if it["code"]=="L24" and "Y2" in it["message"]]
        item,=findings()
        self.assertEqual("warn",item["level"])
        self.assertIn("C60.1",item["message"])
        self.assertIn("C3.1",item["message"])
        pins[4:6]=["C60.1","C60.2"]
        self.assertEqual(findings(),[])
        win.update(purpose="noPour",write=True,pins=pins[2:])
        self.assertEqual(findings(),[])
        win["pins"].remove("C7.1")
        self.assertIn("C7.1",findings()[0]["message"])

    def test_unequal_parallel_power_trunks_split_across_free_gap(self):
        from easyboard.design.power import plan_power_regions, GAP
        needs=[dict(rule="E3",net=n,anchor=[(r,"1") for r in refs])
               for n,refs in [('P',("J1","F1")),('Q',("J2","F2"))]]
        pads={r:dict(pads=[dict(num="1",w=20,h=20,x=x,y=y)]) for r,x,y in
              [('J1',120,180),('F1',420,180),('J2',350,230),('F2',390,230)]}
        for order in (needs, needs[::-1]):
            a,b=sorted(plan_power_regions(order,pads,(800,500)),key=lambda r:r["net"])
            for row in (a,b):
                for axis in (0,1):
                    self.assertLessEqual(row["rect"][axis],row["core"][axis])
                    self.assertGreaterEqual(row["rect"][axis+2],row["core"][axis+2])
            self.assertGreaterEqual(b["rect"][1]-a["rect"][3],GAP)

    def test_modify_exposes_ignored_fixed_coordinates(self):
        from easyboard.design.critical import placement_changes
        raw=dict(project=dict(name="movement"),board=dict(layers=6,widthMm=40,heightMm=30),
                 parts=[dict(ref=x,lcsc="C2") for x in ("U3","C3")],
                 nets={"P":["U3.1","C3.1"],"GND":["U3.2","C3.2"]},
                 pcb=dict(placement={"C3":dict(atMm=[7.61,10.16], rotation=270), "U3":dict(edge="left")}))
        spec=DesignSpec.from_dict(raw)
        pcb=dict(outline=[-100,200,1300,1300],pads={"C3":dict(x=199.6,y=600,rotation=-90)})
        self.assertEqual(placement_changes(spec,pcb),{})
        pcb["pads"]["C3"]["x"] += 40
        item = placement_changes(spec,pcb)["C3"]
        self.assertEqual(item["observedMil"],[339.6,400])
        self.assertEqual(item["expectedMil"],[299.6,400])
        pcb["pads"]["C3"].update(x=199.6,rotation=90)
        self.assertEqual(placement_changes(spec,pcb)["C3"]["observedDeg"],90)
        pcb["pads"].clear()
        self.assertEqual(placement_changes(spec,pcb), {"C3":{"missing":True}})

    def test_failed_reroute_and_working_spec_show_where_modify_retains_layout(self):
        from tempfile import TemporaryDirectory
        from easyboard.iteration import handoff
        from easyboard.review import review_context
        raw=dict(project=dict(name="sample",board="Board1"),board=dict(layers=6,widthMm=30,heightMm=20),
                 parts=[dict(ref=x,lcsc="C2") for x in ("U1","C2")],
                 nets={"VCC":["U1.1","C2.1"],"GND":["U1.2","C2.2"]},
                 pcb=dict(placement={"C2":dict(atMm=[2.54,2.54])}))
        pcb=dict(outline=[20,30,1220,830],
                 pads={"C2":dict(x=125,y=130,rotation=0,pads=[dict(num="2",net="GND")]),
                       "U1":dict(pads=[dict(num="2",net="AUX")])})
        with TemporaryDirectory() as folder:
            run=Path(folder)/"run"
            (run/"steps").mkdir(parents=True)
            spec=run/"spec.json"
            spec.write_text(json.dumps(raw))
            (run/"report.json").write_text(json.dumps(dict(project="sample",steps=[],ok=False,
                ids=dict(boardName="Board1",pcbUuid="b"),specSha256=DesignSpec.load(spec).fingerprint)))
            (run/"steps/07_pcb_pads.json").write_text(json.dumps(dict(ok=True,output=pcb)))
            def issues(path):
                return [it["issue"] for it in handoff(review_context(path,run,None,[]))["issues"]
                        if it["key"]=="modify"]
            hint,=issues(None)
            for term in ("C2", "U1.2", "--relayout"):
                self.assertIn(term,hint)
            draft=Path(folder)/"next.json"
            raw["pcb"]["placement"]["C2"]["atMm"][1]=3.81
            draft.write_text(json.dumps(raw))
            self.assertEqual(issues(draft),[hint])
            raw["project"]["board"]="Board2"
            draft.write_text(json.dumps(raw))
            self.assertEqual(issues(draft),[])

    def test_fixed_position_requires_two_finite_numbers(self):
        from easyboard.design.spec import SpecError
        raw=dict(project=dict(name="xy"),board=dict(widthMm=30,heightMm=20),
                 parts=[dict(ref=x,lcsc="C2") for x in ("U3","C3")],
                 nets={"VCC":["U3.1","C3.1"],"GND":["U3.2","C3.2"]})
        for xy in (None, [1], [1,2,3], [0,True], ["1",0], [1,float("nan")]):
            raw["pcb"]=dict(placement={"C3":dict(atMm=xy)})
            with self.assertRaisesRegex(SpecError,"C3.atMm"):
                DesignSpec.from_dict(raw)

    @unittest.skipUnless(find_spec("shapely"), "CAM 依赖")
    def test_real_round_hole_and_relief_spoke_are_measured_separately(self):
        w=dict(name="X",layer=1,marginMm=0,pins=["X1.1"],purpose="noPour",reason="case")
        data=dict(project=dict(name="scope"),board=dict(widthMm=20,heightMm=20),
                  parts=[dict(ref=x,lcsc="C2") for x in ("U3","X1")],
                  nets={"OSC":["U3.1","X1.1"]},pcb=dict(routing=dict(reviewWindows=[w])))
        spec=DesignSpec.from_dict(data)
        pads={"X1.1":dict(x=100,y=100,w=20,h=20,net="OSC")}
        ring=[10,6,"ARC",180,10,14,"ARC",180,10,6]
        island=dict(net="GND",layer=1,polygon=[[0,0,"L",20,0,20,20,0,20,0,0],ring],fill=True)
        stroke=dict(net="GND",layer=1,polygon=[[5,10,"L",15,10]],fill=False,lineWidth=1)
        mask=dict(layer=1,rules=[7],id="X",path=[80,80,"L",120,80,120,120,80,120])
        pcb=dict(fills=[island],copper=[1,2],regions=[mask])
        def measure():
            return inspect_zones(spec,pcb,pads,[])["windows"][0]
        self.assertFalse(measure()["needsReview"])
        pcb["fills"].append(stroke)
        self.assertAlmostEqual(measure()["pourMm2"],200*.0254**2)
        self.assertTrue(measure()["needsReview"])
        del stroke["lineWidth"]
        self.assertIsNone(measure()["pourMm2"])

    @unittest.skipUnless(find_spec("shapely"), "CAM 依赖")
    def test_power_spokes_need_real_same_net_contact(self):
        raw=dict(project=dict(name="thermal"),board=dict(layers=6,widthMm=20,heightMm=20),
                 parts=[dict(ref=x,lcsc="C2") for x in ("U3","C3")],
                 nets={"P":["U3.1","C3.1"]},netProps={"P":{"pour":True}})
        spec=DesignSpec.from_dict(raw)
        pads={p:dict(x=x,y=100,net="P",layer=1) for p,x in [("U3.1",50),("C3.1",150)]}
        spoke=dict(layer=1,net="P",polygon=[[5,10,"L",10,10]],fill=False,lineWidth=1)
        fill=dict(layer=1,net="P",polygon=[[8,0,"L",20,0,20,20,8,20]],fill=True)
        pcb=dict(fills=[spoke,fill])
        def check():
            return inspect_zones(spec,pcb,pads,[])["power"][0]
        self.assertEqual(check()["topPieces"]["U3.1"],[])
        self.assertEqual(check()["thermalPieces"]["U3.1"],[0])
        self.assertEqual(check()["shared"],[0])
        for values in [dict(layer=2),dict(net="GND"),dict(polygon=[[5,10,"L",7.4,10]])]:
            pcb["fills"]=[{**spoke,**values},fill]
            self.assertEqual(check()["shared"],[])
