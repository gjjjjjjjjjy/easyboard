import unittest
from easyboard.design.assembly import body_boxes, evaluate, extremes, transform
from easyboard.design.pcb_place import MIL, check_pcb, plan_pcb, pads_from_plan
from easyboard.design.spec import DesignSpec, Part, SpecError


def component(x,y=200):
    return dict(x=x,y=y,rotation=0,pads=[dict(num="1", x=x,y=y,w=10,h=10,net="GND",tht=False)])


def profile():
    return body_boxes(dict(comps={"J4":"header","J5":"header"},layers={"J4":1,"J5":1},
        footprints={"header":{"silk":[{"path":[-50,10,"L",50,10],"width":4},
                                      {"path":[-50,-10,"L",50,-10],"width":4}],
                               "shapes":[[-40,-15,"L",40,-15,40,15,-40,15,-40,-15]]}}))


class Body(unittest.TestCase):
    def test_partial_ink_width_and_gap_counted_once(self):
        body = profile()
        self.assertEqual(body["J4"]["ink"], [-52,-12,52,12])
        pads={"J4":component(100),"J5":component(204+.5*MIL)}
        self.assertEqual(evaluate(pads,body,"ccw")["clearance"],[])
        pads["J5"]=component(204+.4*MIL)
        result=evaluate(pads,body,"ccw")
        self.assertAlmostEqual(result["clearance"][0]["deficitMm"],.1)
        self.assertEqual(result["overlaps"],[])

    def test_embedded_sources_scoped_to_current_pcb_and_library(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from easyboard.design.assembly import saved_bodies
        import json
        rows=[("DOCHEAD",dict(docType="FOOTPRINT",uuid="fp")),
              ("POLY",dict(layerId=3,path=[-15,0,"L",15,0],width=4)),
              ("FILL",dict(layerId=48,path=[[-10,10,"L",10,10,10,-10,-10,-10,-10,10]])),
              ("DOCHEAD",dict(docType="PCB",uuid="board")),
              ("POLY",dict(layerId=3,path=[-600,0,"L",600,0],width=4))]
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"board.epcb2"
            p.write_text("".join(json.dumps(dict(type=t))+"||"+json.dumps(d)+"|\n" for t,d in rows))
            ref={"J1":dict(layer=1,footprint={"uuid":"fp"})}
            body=saved_bodies(p,ref,"board")["J1"]
            self.assertEqual(body["ink"],[-17,-2,17,2])
            self.assertEqual(body["bounds"],[-10,-10,10,10])
            with self.assertRaises(SpecError):
                saved_bodies(p,ref,"different")
            ref["J1"]["footprint"]["uuid"]="wrong"
            with self.assertRaises(SpecError):
                saved_bodies(p,ref,"board")

    def test_maximal_empty_region_between_envelopes(self):
        from easyboard.design.layout_quality import largest_space
        self.assertEqual(largest_space([[40,-5,60,101]],(100,100))["percent"],40)
        self.assertEqual(largest_space([[0,0,30,40],[60,0,100,40]],(100,100))["percent"],60)
        self.assertEqual(largest_space([[0,0,100,100]],(100,100))["percent"],0)

    def test_sound_ports_and_battery_access_depend_on_enclosure(self):
        from easyboard.design.pcb_place import edge_kind
        from easyboard.design.critical import critical_paths
        fp = {"pads":[{"tht":True},{"tht":True}]}
        for ref in ("BZ1","SPK1","BT1"):
            self.assertIsNone(edge_kind(ref,fp))
            self.assertEqual(edge_kind(ref,fp,{"edge":"left"}),"hint")
        spec=DesignSpec("ports","",(40,30),[Part("BZ1","C1"),Part("BT1","C2")],{"GND":["BZ1.1","BT1.1"]})
        issues=critical_paths(spec)["unclassified"]
        self.assertTrue(any("声孔" in s for s in issues))
        self.assertTrue(any("取放" in s for s in issues))

    def test_geometry_search_and_grouping(self):
        from easyboard.design.assembly import conflict_groups
        from easyboard.design.pcb_place import Board, CLEAR
        board=Board(300,300)
        board.rects["U1"]=(50,50,210,210)
        x,y=board.nearest_site("C1",(-15,-15,15,15),140,160)
        self.assertEqual(x,140)
        self.assertGreaterEqual(y-15,210+CLEAR)
        with self.assertRaises(SpecError):
            board.nearest_site("C1",(-100,-100,100,100),140,150)
        groups=conflict_groups([dict(a="A",b="B",deficitMm=.1),
                                dict(a="C",b="B",deficitMm=.6),dict(a="D",b="E",deficitMm=.2)])
        self.assertEqual(groups[0]["refs"],["A","B","C"])
        self.assertEqual(groups[0]["worst"]["a"],"C")
        self.assertEqual(len(groups),2)

    def test_rotation_mirror_and_arc(self):
        self.assertEqual(transform(dict(layer=2,bounds=[0,0,40,10]),0,"ccw"),(-40,0,0,10))
        self.assertAlmostEqual(transform(dict(layer=1,bounds=[0,0,40,10]),90,"cw")[1],-40)
        self.assertAlmostEqual(max(y for x,y in extremes([1,0,"ARC",180,-1,0])),1)
        self.assertEqual(list(extremes(["R",1,3,5,2,0,0.5])),[(1,1),(6,3)])
        with self.assertRaisesRegex(ValueError, "旋转矩形"):
            list(extremes(["R",1,3,5,2,90,0]))
        self.assertEqual(list(extremes(["R",1,3,5,2,0,0])),[(1,1),(6,3)])
        self.assertEqual(list(extremes(["CIRCLE",2,3,4])),[(-2,-1),(6,7)])

    def test_native_body_overlap_detected_despite_pad_gap(self):
        pads={"J4":component(100),"J5":component(160)}
        spec=DesignSpec("test","",(30,20),[Part(k,"C1") for k in pads],{"GND":["J4.1","J5.1"]})
        self.assertTrue(check_pcb(pads,(800,700),spec,None)["ok"])
        bodies=profile()
        plan=dict(bodies=bodies, rotationDirection="ccw", placements=[], main="J4")
        result=check_pcb(pads,(800,700),spec,plan)
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["assembly"]["overlaps"]),1)
        bodies["J5"]["layer"]=2
        self.assertTrue(check_pcb(pads,(800,700),spec,plan)["ok"])
        del bodies["J5"]["bounds"]
        self.assertEqual(evaluate(pads,bodies,"ccw")["missing"],["J5"])

    def test_roles_and_automatic_envelopes(self):
        data={"project":{"name":"role"},"board":{"widthMm":36,"heightMm":30},
              "parts":[dict(ref=r,lcsc="C2") for r in ("U1","U2","D1","J4","J5")],
              "nets":{"VCC":[r+".1" for r in ("U1","U2","D1","J4","J5")],
                      "GND":[r+".2" for r in ("U1","U2","D1","J4","J5")]},
              "pcb":{"placement":{"J4":{"role":"center"},"J5":{"role":"interior"},"D1":{"role":"edge","rotation":90}}}}
        spec=DesignSpec.from_dict(data)
        fps={r.ref:dict(primitiveId=r.ref,body=profile()["J4"],pads=[
            dict(num=str(i),dx=x,dy=0,w=10,h=10,rot=0,net=n,tht=False) for i,x,n in
            [(1,-15,"VCC"),(2,15,"GND")]]) for r in spec.parts}
        plan=plan_pcb(spec,fps,(36*MIL,30*MIL),"ccw")
        pos={r["ref"]:r for r in plan["placements"]}
        self.assertEqual(plan["main"],"J4")
        self.assertIn("edge",pos["D1"])
        self.assertEqual(pos["D1"]["rotation"],90)
        self.assertNotIn("edge",pos["J5"])
        result=check_pcb(pads_from_plan(fps,plan),tuple(plan["boardMil"]),spec,plan)
        self.assertEqual(result["assembly"]["clearance"],[])
        data["pcb"]["placement"]["U2"]={"near":"U1"}
        with self.assertRaisesRegex(SpecError,"脚号"):
            DesignSpec.from_dict(data)
        data["pcb"]["placement"]["U2"]={"role":"center"}
        with self.assertRaises(SpecError):
            DesignSpec.from_dict(data)
