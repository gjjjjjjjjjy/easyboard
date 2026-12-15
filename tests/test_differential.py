import copy
from importlib.util import find_spec
import unittest

from easyboard.design.differential import check_pairs, plan_pairs, plan_return_vias, route_pairs, track_segments
from easyboard.design.spec import DesignSpec, SpecError
from easyboard.design.stackup import routing_stack


def fixture(layers=4):
    stack = {4: "JLC04161H-7628", 6: "JLC06161H-3313"}[layers]
    spec = {
        "project": {"name": "differential-test"},
        "board": {"layers": layers, "stackup": stack},
        "parts": [{"ref": ref, "lcsc": "C492401"} for ref in ("H1", "H2")],
        "nets": {"P": ["H1.1", "H2.1"], "N": ["H1.2", "H2.2"]},
        "pcb": {"routing": {"differentialPairs": [
            {"name": "USB", "positive": "P", "negative": "N", "startLayer": "top", "endLayer": "bottom"}
        ]}},
    }
    pads = {ref: {"pads": [
        {"num": str(i), "net": net, "x": x, "y": y, "w": 50, "h": 50, "layer": 12, "tht": True}
        for i, net, y in ((1, "P", 450), (2, "N", 350))
    ]} for ref, x in (("H1", 150), ("H2", 1050))}
    return spec, pads


def rect(x0, y0, x1, y1):
    return [x0/10, y0/10, "L", x1/10, y0/10, x1/10, y1/10, x0/10, y1/10]


class TerminalTaps(unittest.TestCase):
    def sample(self, layers=6, polarity=0):
        raw, pads = fixture(layers)
        pin = "R8.1"
        net = ["P", "N"][polarity]
        host = f"H2.{polarity+1}"
        raw["parts"].append(dict(ref="R8",lcsc="C1"))
        raw["nets"][net].insert(1,pin)
        config = raw["pcb"]["routing"]["differentialPairs"][0]
        config.update(endLayer="top",terminalTap=dict(pin=pin,at=host,maxMm=2))
        for part in pads.values():
            for p in part["pads"]:
                p.update(layer=1,tht=False,w=24,h=24,shape='RECT',rot=0)
        land = dict(pads["H2"]["pads"][polarity],num="1",x=1110)
        pads["R8"] = {"pads":[land]}
        return raw, pads

    def test_requires_exact_membership_and_explicit_length(self):
        for tap in [None,{}, dict(at="H2.2",pin="R8.1",maxMm=2),dict(at="H2.1",pin="R8.1",maxMm=0),
                    dict(at="H2.1",pin="H2.1",maxMm=1),dict(at="H2.1",pin="R5.1",maxMm=1)]:
            raw, _ = self.sample()
            config = raw["pcb"]["routing"]["differentialPairs"][0]
            config["terminalTap"] = tap
            with self.assertRaises(SpecError):
                DesignSpec.from_dict(raw)
        raw,_ = self.sample()
        del raw["pcb"]["routing"]["differentialPairs"][0]["terminalTap"]
        with self.assertRaises(SpecError):
            DesignSpec.from_dict(raw)

    def test_path_orders_main_pads_while_terminal_tap_covers_the_spur(self):
        for polarity in (0,1):
            raw, pads = self.sample(6,polarity)
            config = raw["pcb"]["routing"]["differentialPairs"][0]
            config["path"] = [["H2.1","H2.2"],["H1.1","H1.2"]]
            spec = DesignSpec.from_dict(raw)
            pairs = plan_pairs(spec,pads,routing_stack(6,spec.stackup_name),"GND")
            self.assertEqual(pairs[0]["endpoints"],[["H2.1","H1.1"],["H2.2","H1.2"]])
            tracks,holes = route_pairs(pairs,pads,(1200,800),[],[],[])
            self.assertEqual(holes,[])
            self.assertIn("R8.1",{p for t in tracks for p in (t["from"],t["to"])})
            for bad in [[["H2.1","H2.2"],["R8.1","H1.2"]],
                        [["H2.2","H2.1"],["H1.1","H1.2"]],
                        [["H2.1","H2.2"],["H1.1","H1.2"],["R8.1","H1.2"]]]:
                config["path"] = bad
                with self.assertRaises(SpecError):
                    DesignSpec.from_dict(raw)
            config["router"] = "native"
            config["path"] = [["H2.1","H2.2"],["H1.1","H1.2"]]
            with self.assertRaises(SpecError):
                DesignSpec.from_dict(raw)

    def test_wrong_net_or_layer_never_ignored(self):
        for change in (dict(net="other"),dict(layer=2),dict(tht=True)):
            raw, pads = self.sample()
            pads["R8"]["pads"][0].update(change)
            spec = DesignSpec.from_dict(raw)
            with self.assertRaisesRegex(ValueError,"支线"):
                plan_pairs(spec,pads,routing_stack(6,spec.stackup_name),"GND")

    def layout(self,layers,polarity):
        raw,pads = self.sample(layers,polarity)
        spec=DesignSpec.from_dict(raw)
        pairs=plan_pairs(spec,pads,routing_stack(layers,spec.stackup_name),"GND")
        tracks,holes=route_pairs(pairs,pads,(1200,800),[],[],[])
        self.assertFalse(holes)
        return pairs,dict(lines=track_segments(tracks),vias=[],arcNets=[],
                  fills=[dict(layer=15,net="GND",polygon=[rect(10,10,1190,790)])])

    @unittest.skipUnless(find_spec("shapely"), "CAM 依赖")
    def test_positive_and_negative_spur_are_separate_from_skew(self):
        for layers in (4,6):
            for polarity in (0,1):
                pairs,data = self.layout(layers,polarity)
                result = check_pairs(pairs,data,"GND",1.6)
                self.assertTrue(result["ok"], result)
                pair, = result["pairs"]
                self.assertAlmostEqual(pair["terminalTap"]["lengthMm"],1.524)
                self.assertEqual(pair["skewMm"],0)
                data["lines"][-1]["x0"],data["lines"][-1]["x1"]=1110,1050
                self.assertTrue(check_pairs(pairs,data,"GND",1.6)["ok"])

    @unittest.skipUnless(find_spec("shapely"), "CAM 依赖")
    def test_two_semicircle_voids_are_not_solid_reference_copper(self):
        pairs,data = self.layout(6,0)
        # Coded as two 180° arcs. Replacing the arcs with chords collapses the hole.
        data["fills"][0]["polygon"].append([107,45,"ARC",180,109,45,"ARC",180,107,45])
        result = check_pairs(pairs,data,"GND",1.6)
        self.assertFalse(result["ok"])
        self.assertIn("支线参考地不连续",str(result["pairs"][0]["problems"]))
        data["fills"][0]["polygon"].pop()
        data["fills"][0]["fill"]=False
        self.assertFalse(check_pairs(pairs,data,"GND",1.6)["ok"])

    @unittest.skipUnless(find_spec("shapely"), "CAM 依赖")
    def test_disconnected_extra_overlong_and_missing_reference_fail(self):
        for issue in ("missing","extra","overlong","wrong-width","plane","extra-via"):
            pairs,data = self.layout(6,0)
            row=data["lines"][-1]
            if issue=="missing":
                data["lines"].pop()
            if issue=="extra":
                data["lines"].append(dict(row,x1=1120,y1=500))
            if issue=="wrong-width":
                row["width"]=2
            if issue=="overlong":
                pairs[0]["terminalTap"]["maxMm"]=1
            if issue=="plane":
                data["fills"][0]["polygon"].append(rect(1080,440,1100,460))
            if issue=="extra-via":
                data["vias"].append(dict(type=0,x=1110,y=450,net="P",d=12))
            self.assertFalse(check_pairs(pairs,data,"GND",1.6)["ok"],issue)

    @unittest.skipUnless(find_spec("shapely"), "CAM 依赖")
    def test_planner_respects_cutouts_and_maximum(self):
        raw,pads=self.sample()
        spec=DesignSpec.from_dict(raw)
        pairs=plan_pairs(spec,pads,routing_stack(6,spec.stackup_name),"GND")
        with self.assertRaisesRegex(ValueError,"支线"):
            route_pairs(pairs,pads,(1200,800),[],[],[dict(kind="circle",c=(1080,450),r=8)])
        pairs[0]["terminalTap"]["maxMm"]=1
        with self.assertRaisesRegex(ValueError,"支线"):
            route_pairs(pairs,pads,(1200,800),[],[],[])


class DifferentialTest(unittest.TestCase):
    def test_interleaved_inside_exit_explains_actual_order(self):
        from easyboard.design.differential import _mirror_exit_hint
        b={"endpoints":[["J1.B6","J1.A6"],["J1.B7","J1.A7"]],
           "pads":[[{"x":60,"y":10},{"x":20,"y":10}],[{"x":0,"y":10},{"x":40,"y":10}]]}
        self.assertIn("J1.B7、J1.A6、J1.A7、J1.B6",_mirror_exit_hint(b))
        for col in b.values():
            for side in col: side.reverse()
        self.assertEqual(_mirror_exit_hint(b),"")

    def test_failed_pair_explains_approach_from_package_side(self):
        from easyboard.design.differential import _perimeter_approach
        def p(x,y):
            return {"x":x, "y":y}
        a,b = p(10,20),p(25,20)
        ra,rb = p(70,55),p(80,55)
        pair={"endpoints":[["R4.2","U1.47"],["R5.2","U1.46"]],"pads":[[ra,a],[rb,b]]}
        parts={"U1":{"pads":[a,b,p(40,20),p(10,60),p(25,40)]}}
        hint = _perimeter_approach(pair,parts)
        self.assertIn("U1.47、U1.46",hint)
        self.assertIn("垂直投影 0.89 mm",hint)
        for point in (*parts["U1"]["pads"],ra,rb):
            point["x"],point["y"] = -point["y"],point["x"]
        self.assertEqual(_perimeter_approach(pair,parts),hint)
        ra["x"] = rb["x"] = 0
        self.assertEqual(_perimeter_approach(pair,parts),"")
        ra["x"] = rb["x"] = -55
        parts["U1"]["pads"].append(p(0,40))
        self.assertEqual(_perimeter_approach(pair,parts),"")

    def geometry(self, count):
        raw, pads = fixture(count)
        spec = DesignSpec.from_dict(raw)
        pairs = plan_pairs(spec, pads, routing_stack(count, spec.stackup_name), "GND")
        board = (1200, 800)
        tracks, vias = route_pairs(pairs, pads, board, [], [], [])
        shape = rect(12, 12, 1188, 788)
        geometry = {"lines": track_segments(tracks), "vias": [{**v, "type": 0} for v in vias], "arcNets": [],
                    "fills": [{"layer": ly, "net": "GND", "polygon": [shape]} for ly in pairs[0]["references"].values()]}
        returns = plan_return_vias(pairs, geometry, "GND", pads, board, [])
        self.assertEqual(len(returns), 2)
        geometry["vias"].extend({**v, "net": "GND", "type": 0, "d": 23.62} for v in returns)
        return pairs, geometry

    def test_receptacle_bridges_preserve_both_actual_orientations(self):
        from importlib.util import find_spec
        if find_spec("shapely") is None:
            self.skipTest("需要 cam 可选依赖")
        from easyboard.design.differential import check_board
        for layers in (4, 6):
            raw, _ = fixture(layers)
            raw["parts"] = [{"ref":r,"lcsc":"C1"} for r in ("J1","R1","R2")]
            paths = [["J1.A6","J1.A7"],["J1.B6","J1.B7"],["R1.1","R2.1"]]
            raw["nets"] = {"P":[r[0] for r in paths],"N":[r[1] for r in paths],"GND":[]}
            raw["pcb"]["routing"]["differentialPairs"]=[dict(name="UP",positive="P",negative="N",path=paths)]
            def pad(num,x,y,net,w,h,rot):
                return dict(num=num,x=x,y=y,w=w,h=h,rot=rot,net=net,tht=False,layer=1,shape="RECT")
            pads={"J1":{"pads":[pad(num,600,y,n,10,45,90) for y,num,n in (
                (370,"B7","N"),(390,"A6","P"),(410,"A7","N"),(430,"B6","P"))]},
                  "R1":{"pads":[pad("1",320,430,"P",10,20,0)]},"R2":{"pads":[pad("1",320,370,"N",10,20,0)]}}
            spec=DesignSpec.from_dict(raw)
            stack=routing_stack(layers,spec.stackup_name)
            pairs=plan_pairs(spec,pads,stack,"GND")
            tracks,vias=route_pairs(pairs,pads,(1100,800),[],[],[])
            self.assertTrue(all(t["lengthMil"]*.0254<3.5 for t in tracks[:2]))
            geom={"pads":pads,"lines":track_segments(tracks),"vias":vias,"arcNets":[],"copper":stack["copper"],
                  "physicalStackup":{"layers":[]},"fills":[{"layer":ly,"net":"GND","polygon":[rect(0,0,1100,800)]}
                  for ly in stack["groundPlanes"]]}
            result=check_board(spec,geom)
            self.assertTrue(result["ok"],result)
            both=result["pairs"][0]["usbReceptacle"]["orientations"]
            self.assertEqual(set(both),{"A","B"})
            self.assertLess(both["A"]["planarSkewMm"],1)
            self.assertEqual(both["B"]["viaCounts"],[0,0])
            # 主链中心线等长也不能代替翻转插向的实际焊盘边缘间测量。
            strict=copy.deepcopy(raw)
            strict["pcb"]["routing"]["differentialPairs"][0]["maxSkewMm"]=.05
            fail=check_board(DesignSpec.from_dict(strict),geom)
            self.assertFalse(fail["ok"])
            self.assertIn("A 面",str(fail["pairs"][0]["problems"]))
            extra=copy.deepcopy(geom)
            extra["lines"].append({"net":"P","layer":1,"width":pairs[0]["widthMil"],
                                   "x0":850,"y0":650,"x1":900,"y1":650})
            rejected=check_board(spec,extra)
            self.assertFalse(rejected["ok"])
            self.assertIn("两个插向之外",str(rejected["pairs"][0]["problems"]))
            extra=copy.deepcopy(geom)
            extra["fills"]=[]
            rejected=check_board(spec,extra)
            self.assertFalse(rejected["ok"])
            self.assertTrue(all(x["referenceMisses"]>0 for x in rejected["pairs"][0]["orientations"].values()))
            # 接插件两边都有异网焊盘时保留真正的障碍，不能画穿去完成短接。
            blocked=copy.deepcopy(pads)
            blocked["SH1"]={"pads":[pad("1",x,390,"GND",20,140,0) for x in (558,642)]}
            with self.assertRaisesRegex(ValueError,"同极短接"):
                route_pairs(pairs,blocked,(1100,800),[],[],[])
            bottom={**pairs[0],"terminalLayers":("bottom",None)}
            with self.assertRaisesRegex(ValueError,"指定起始层"):
                route_pairs([bottom],pads,(1100,800),[],[],[])


    def test_small_common_offset_lands_inside_terminal_copper(self):
        raw,pads=fixture()
        raw["pcb"]["routing"]["differentialPairs"][0].update(startLayer="top",endLayer="top")
        for r in ("H1","H2"):
            for i,p in enumerate(pads[r]["pads"]):
                p.update(shape="RECT",w=24,h=24,rot=0,tht=False,layer=1,
                         y=400+(1,-1)[i]*30+(4.2 if r=="H2" else 0))
        spec=DesignSpec.from_dict(raw)
        pairs=plan_pairs(spec,pads,routing_stack(4,spec.stackup_name),"GND")
        lines,_=route_pairs(pairs,pads,(1200,800),[],[],[])
        for line in lines:
            self.assertEqual(line["points"][0][1],line["points"][-1][1])
            self.assertGreater(line["lengthMil"],900.0)
        # 足印形状不明时不以外框内切圆推定可用铜面。
        for pad in pads["H2"]["pads"]:pad["shape"]="CUSTOM"
        pairs=plan_pairs(spec,pads,routing_stack(4,spec.stackup_name),"GND")
        try:
            lines,_=route_pairs(pairs,pads,(1200,800),[],[],[])
        except ValueError as error:
            self.assertIn("扇出", str(error))
        else:
            for i,line in enumerate(lines):
                self.assertAlmostEqual(line["points"][-1][1],pads["H2"]["pads"][i]["y"])

    def test_inline_esd_path_checks_every_physical_pad_and_the_entire_channel(self):
        raw,pads=fixture()
        pair=raw["pcb"]["routing"]["differentialPairs"][0]
        pair.update(endLayer="top",path=[["H1.1","H1.2"],["U2.6","U2.4"],["H2.1","H2.2"]])
        raw["parts"].append({"ref":"U2","lcsc":"C1"})
        for net,pin in (("P","6"),("N","4")):raw["nets"][net].append("U2."+pin)
        for ref in ("H1","H2"):
            for i,p in enumerate(pads[ref]["pads"]):
                p.update(y=400+(1,-1)[i]*9.5,h=8,w=15,tht=False,layer=1)
        pads["U2"]={"pads":[dict(pads["H1"]["pads"][i],x=610,num=n) for i,n in enumerate(("6","4"))]}
        spec=DesignSpec.from_dict(raw)
        pairs=plan_pairs(spec,pads,routing_stack(4,spec.stackup_name),"GND")
        tracks,vias=route_pairs(pairs,pads,(1200,800),[],[],[])
        geom={"lines":track_segments(tracks),"vias":vias,"arcNets":[],
              "fills":[{"layer":layer,"net":"GND","polygon":[rect(0,0,1200,800)]} for layer in (15,16)]}
        result=check_pairs(pairs,geom,"GND",1.6)
        self.assertTrue(result["ok"],result)
        self.assertEqual(result["pairs"][0]["lengthsMm"],[22.86,22.86])
        # 连续线段可横穿焊盘。整段线偏离任意必经焊盘时，即使 USB 端到端等长也应报告。
        pads["U2"]["pads"][0]["y"]+=30
        self.assertIn("中间焊盘",str(check_pairs(pairs,geom,"GND",1.6)["pairs"][0]["problems"]))
        for path in ([["H1.1","H1.2"],["H2.1","H2.2"]],
                     [["H1.1","H1.2"],["U2.4","U2.6"],["H2.1","H2.2"]],
                     [["H1.1","H1.2"],["U2.6","U2.4"],["U2.6","U2.4"],["H2.1","H2.2"]]):
            pair["path"]=path
            with self.assertRaisesRegex(SpecError,"path"):
                DesignSpec.from_dict(raw)

    def test_ultra_engine_does_not_put_open_vias_in_large_passive_lands(self):
        from easyboard.design.route_plan import plan_routing
        raw,pads=fixture()
        raw["pcb"]["routing"]["differentialPairs"]=[]
        raw["nets"]["GND"]=["H1.3","H2.3"]
        for part in pads.values():
            part.update(x=part["pads"][0]["x"],y=400)
            part["pads"].append(dict(part["pads"][0],num="3",net="GND",y=160))
        pads["H1"]["pads"][0].update(tht=False,layer=1,w=150,h=73.4)
        spec=DesignSpec.from_dict(raw)
        rules=plan_routing(spec,pads,(1200,800),"chamfer45")["engine"]["config"]["rules"]
        self.assertEqual(rules["viaInPadMin"],75)
        self.assertGreater(rules["viaPadGap"],0)

    def test_native_pairs_are_routed_by_the_editor_with_actual_stack_parameters(self):
        from easyboard.design.route_plan import plan_routing
        for layers,width,gap in ((4,11,8),(6,6.7,12)):
            raw,pads=fixture(layers)
            raw["pcb"]["routing"]["differentialPairs"]=[{"name":"DATA","positive":"P","negative":"N","router":"native"}]
            raw["nets"]["GND"]=["H1.3","H2.3"]
            for part in pads.values():
                part.update(x=part["pads"][0]["x"],y=400)
                part["pads"].append(dict(part["pads"][0],num="3",net="GND",y=160))
            spec=DesignSpec.from_dict(raw)
            plan=plan_routing(spec,pads,(1200,800),"chamfer45")
            job=plan["engine"]
            self.assertEqual(job["nativePairs"],[{"name":"DATA","positive":"P","negative":"N"}])
            rule=job["config"]["pairClasses"][0]
            self.assertEqual((rule["pairs"],rule["width"],rule["gap"],rule["layers"]),(["P"],width,gap,[1,2]))
            self.assertTrue(set(job["config"]["skipNets"]).isdisjoint({"P","N"}))
            self.assertFalse(any(t["net"] in {"P","N"} for t in plan["direct"]["tracks"]))
            with self.assertRaisesRegex(ValueError,"极速引擎"):
                plan_routing(spec,pads,(1200,800),"free45")
            raw["pcb"]["routing"]["differentialPairs"][0]["router"]="automaticGuess"
            with self.assertRaisesRegex(SpecError,"router"):
                DesignSpec.from_dict(raw)

    def test_all_blocked_channels_are_reported_from_one_placement(self):
        raw,pads=fixture()
        spec=DesignSpec.from_dict(raw)
        pairs=plan_pairs(spec,pads,routing_stack(4,spec.stackup_name),"GND")
        first=dict(pairs[0],name="CHAN1")
        second=dict(pairs[0],name="CHAN2")
        pads["block"]={"pads":[dict(pads["H1"]["pads"][0],num="1",net="VCC",x=550,y=400,w=200,h=800)]}
        from easyboard.design.differential import PairRoutingError
        with self.assertRaises(PairRoutingError) as raised:
            route_pairs([first,second],pads,(1200,800),[],[],[])
        self.assertIn("CHAN1",str(raised.exception))
        self.assertIn("CHAN2",str(raised.exception))

    def test_quarter_turn_between_perpendicular_pad_rows(self):
        for layers in (4,6):
            raw,pads=fixture(layers)
            raw["pcb"]["routing"]["differentialPairs"][0]["endLayer"]="top"
            for i,(start,end) in enumerate(zip(pads["H1"]["pads"],pads["H2"]["pads"])):
                start.update(x=200,y=200+(10,-10)[i],w=10,h=10,tht=False,layer=1)
                end.update(x=900+(-10,10)[i],y=650,w=10,h=10,tht=False,layer=1)
            spec=DesignSpec.from_dict(raw)
            pairs=plan_pairs(spec,pads,routing_stack(layers,spec.stackup_name),"GND")
            tracks,vias=route_pairs(pairs,pads,(1200,800),[],[],[])
            geometry={"lines":track_segments(tracks),"vias":vias,"arcNets":[],
                      "fills":[{"layer":layer,"net":"GND","polygon":[rect(0,0,1200,800)]}
                               for layer in pairs[0]["references"].values()]}
            result=check_pairs(pairs,geometry,"GND",1.6)
            self.assertTrue(result["ok"],result)
            self.assertEqual(vias,[])
            self.assertGreater(result["pairs"][0]["skewMm"],0.7)
            self.assertLess(result["pairs"][0]["skewMm"],0.8)
            pads["barrier"]={"pads":[dict(pads["H1"]["pads"][0],num="1",net="3V3",x=500,y=400,w=60,h=800)]}
            with self.assertRaisesRegex(ValueError,"3V3.*barrier"):
                route_pairs(pairs,pads,(1200,800),[],[],[])

    def test_paired_termination_follows_actual_mcu_pad_order(self):
        from easyboard.design.pcb_place import plan_pcb, pads_from_plan, check_pcb, MIL
        def fp(ref, rows):
            return {"primitiveId":ref,"pads":[dict(num=str(i),net=net,dx=x,dy=y,w=w,h=h,rot=0,tht=False)
                                              for i,net,x,y,w,h in rows]}
        fps={
            "U1":fp("U1",[(1,"P",90,8,33,8),(2,"N",90,-8,33,8),(3,"3V3",90,24,33,8),
                            (4,"GND",90,-24,33,8),(5,"GND",-90,60,33,8),(6,"3V3",-90,-60,33,8),
                            (7,"GND",0,0,75,75)]),
            "R7":fp("R7",[(1,"AP",-22,0,19,20),(2,"P",22,0,19,20)]),
            "R8":fp("R8",[(1,"AN",-22,0,19,20),(2,"N",22,0,19,20)]),
            "U2":fp("U2",[(1,"AP",-37,-45,24,32),(2,"GND",0,-45,24,32),(3,"AN",37,-45,24,32),
                            (4,"AN_IN",37,45,24,32),(5,"3V3",0,45,24,32),(6,"AP_IN",-37,45,24,32)]),
            "C1":fp("C1",[(1,"3V3",-20,0,16,18),(2,"GND",20,0,16,18)])}
        nets={}
        for ref,data in fps.items():
            for pad in data["pads"]:
                nets.setdefault(pad["net"],[]).append(f"{ref}.{pad['num']}")
        raw={"project":{"name":"series-pair"},"board":{"layers":4,"stackup":"JLC04161H-3313",
             "widthMm":36,"heightMm":30},"parts":[{"ref":r,"lcsc":"C1"} for r in fps],"nets":nets,
             "pcb":{"placement":{"C1":{"near":"U1.3"}},"routing":{"differentialPairs":[
             {"name":"Port","positive":"AP","negative":"AN"},{"name":"MCU","positive":"P","negative":"N"}]}}}
        spec=DesignSpec.from_dict(raw)
        for rotation in (0,90,180,270):
            spec.pcb_placement["U1"]={"rotation":rotation}
            plan=plan_pcb(spec,fps,tuple(a*MIL for a in spec.board_mm),"cw")
            pads=pads_from_plan(fps,plan)
            outcome=check_pcb(pads,plan["boardMil"],spec,plan)
            self.assertTrue(outcome["ok"],outcome)
            pair=plan_pairs(spec,pads,routing_stack(4,spec.stackup_name),"GND")[1]
            tracks,vias=route_pairs([pair],pads,plan["boardMil"],[],[],[])
            self.assertEqual({t["net"] for t in tracks},{"P","N"})
            self.assertEqual(vias,[])
            self.assertGreater(len(plan["entryKeep"]),1)

    def test_selected_stack_changes_geometry_and_both_validate_with_a_return_pair(self):
        for layers, width, gap in ((4, 11, 8), (6, 6.7, 12)):
            with self.subTest(layers=layers):
                pairs, geometry = self.geometry(layers)
                outcome = check_pairs(pairs, geometry, "GND", 1.6)
                self.assertTrue(outcome["ok"], outcome)
                pair = outcome["pairs"][0]
                self.assertEqual(pair["widthsMil"], [width])
                self.assertEqual(pair["gapRangeMil"], [gap, gap])
                self.assertEqual(pair["skewMm"], 0)
                self.assertEqual(pair["viaCounts"], [1, 1])
                self.assertEqual(len(pair["transitions"][0]["groundDistanceMm"]), 2)

    def test_reports_the_actual_pour_net_and_location_on_the_signal_layer(self):
        pairs, geom = self.geometry(4)
        geom["fills"].append({"net":"5V_PORT","layer":1,"polygon":[rect(150,100,500,700)]})
        result=check_pairs(pairs,geom,"GND",1.6)["pairs"][0]
        row,=result["coplanarPours"]
        self.assertEqual((row["layer"],row["pourNet"]),(1,"5V_PORT"))
        self.assertGreater(row["samples"],0)
        x,y=row["sampleXyMm"]
        self.assertTrue(150*.0254<=x<=500*.0254 and 100*.0254<=y<=700*.0254)
        self.assertIn("5V_PORT@L1",str(result["problems"]))
        self.assertNotIn("worstGapAt",result)
        pairs[0]["gapMil"]=20
        result=check_pairs(pairs,geom,"GND",1.6)["pairs"][0]
        self.assertEqual(result["worstGapAt"]["gapMil"],8.0)
        self.assertIn(result["worstGapAt"]["net"],("P","N"))

    def test_brief_deduplicates_identical_apertures_on_shared_usb_routes(self):
        from easyboard.iteration import reference_vias
        hole = dict(layer=15,centerSamples=0,viasInVoid=[dict(net="AUX",xyMm=[10.,11.])])
        branch = dict(referenceVoids=[hole])
        usb = dict(orientations={"A":branch,"B":branch})
        hint = reference_vias(dict(pairs=[usb,branch]))
        self.assertEqual(hint.count("AUX@"),1)
        self.assertIn("线边",hint)
        hole["centerSamples"] = 5
        self.assertIn("含中心",reference_vias(dict(pairs=[usb])))
        self.assertEqual(reference_vias(dict(pairs=[{}])),"")

    def test_ground_cut_only_associates_vias_inside_the_same_aperture(self):
        pairs,data = self.geometry(4)
        data["fills"][0]["polygon"].append(rect(370,200,500,600))
        data["vias"].append(dict(net="SENSE",x=360,y=401,d=12,type=0))
        def rows():
            pair, = check_pairs(pairs,data,"GND",1.6)["pairs"]
            self.assertGreater(pair["referenceMisses"],0)
            self.assertEqual(sum(v["samples"] for v in pair["referenceVoids"]),pair["referenceMisses"])
            return pair["referenceVoids"]
        self.assertTrue(all(v["viasInVoid"]==[] for v in rows()))
        data["vias"].append(dict(net="AUX",x=410,y=400,d=12,type=0))
        for v in rows():
            self.assertEqual([h["net"] for h in v["viasInVoid"]],["AUX"])
            self.assertGreater(v["centerSamples"],0)

    def test_plane_cut_missing_return_and_skew_are_visible(self):
        pairs, baseline = self.geometry(4)
        broken = copy.deepcopy(baseline)
        broken["fills"][0]["polygon"].append(rect(370, 200, 500, 600))
        self.assertGreater(check_pairs(pairs, broken, "GND", 1.6)["pairs"][0]["referenceMisses"], 0)

        broken = copy.deepcopy(baseline)
        broken["vias"] = [v for v in broken["vias"] if v["net"] != "GND"]
        self.assertIn("对称地孔", " ".join(check_pairs(pairs, broken, "GND", 1.6)["pairs"][0]["problems"]))

        broken = copy.deepcopy(baseline)
        line = next(t for t in broken["lines"] if t["net"] == "P" and t["layer"] == 1 and t["x1"] - t["x0"] > 200)
        broken["lines"].remove(line)
        x,y = (line["x0"]+line["x1"])/2, line["y0"]+130
        broken["lines"].extend([{**line, "x1":x, "y1":y}, {**line, "x0":x, "y0":y}])
        self.assertIn("长度差", " ".join(check_pairs(pairs, broken, "GND", 1.6)["pairs"][0]["problems"]))

    def test_merged_plated_pad_antipad_differs_from_a_plane_cut(self):
        pairs, geometry = self.geometry(6)
        geometry["fills"][0]["polygon"].append(rect(113, 313, 187, 487))
        self.assertTrue(check_pairs(pairs, geometry, "GND", 1.6)["ok"])
        geometry["fills"][0]["polygon"][-1] = rect(113, 313, 250, 487)
        result = check_pairs(pairs, geometry, "GND", 1.6)
        self.assertFalse(result["ok"])
        self.assertGreater(result["pairs"][0]["referenceMisses"], 0)

    def test_offset_and_obstacle_preserve_coupling_and_skew_on_both_stacks(self):
        for count in (4,6):
            for offset in (0,200,-150):
                with self.subTest(count=count,offset=offset):
                    raw,pads=fixture(count)
                    raw["pcb"]["routing"]["differentialPairs"][0]["endLayer"]="top"
                    for q in pads["H2"]["pads"]: q["y"]+=offset
                    pads["U3"]={"pads":[{"num":"1","net":"OUT","x":600,"y":400+offset/2,
                                         "w":40,"h":60,"tht":False,"layer":1}]}
                    spec=DesignSpec.from_dict(raw)
                    pairs=plan_pairs(spec,pads,routing_stack(count,spec.stackup_name),"GND")
                    tracks,vias=route_pairs(pairs,pads,(1200,850),[],[],[])
                    self.assertEqual(len(tracks),2)
                    self.assertEqual(vias,[])
                    geometry={"lines":track_segments(tracks),"vias":vias,"arcNets":[],
                              "fills":[{"layer":ly,"net":"GND","polygon":[rect(0,0,1200,850)]} for ly in pairs[0]["references"].values()]}
                    result=check_pairs(pairs,geometry,"GND",1.6)
                    self.assertTrue(result["ok"],result)
                    self.assertLess(result["pairs"][0]["skewMm"],0.01)

    def test_six_pin_esd_launch_clears_middle_power_pad(self):
        for count in (4,6):
            raw,pads=fixture(count)
            raw["pcb"]["routing"]["differentialPairs"][0]["endLayer"]="top"
            for index,ref in enumerate(("H1","H2")):
                x=150+900*index
                for pad,y in zip(pads[ref]["pads"],(437.4,362.6)):
                    pad.update(y=y,w=51,h=24)
                pads[ref]["pads"].append({"num":"3","x":x,"y":400,"w":51,"h":24,
                                         "net":"VBUS","layer":1,"tht":False})
            spec=DesignSpec.from_dict(raw)
            pairs=plan_pairs(spec,pads,routing_stack(count,spec.stackup_name),"GND")
            tracks,vias=route_pairs(pairs,pads,(1200,800),[],[],[])
            for tr in tracks:
                pts=tr["points"]
                self.assertGreater(pts[1][0]-pts[0][0],32.5)
                self.assertEqual(pts[1][1],pts[0][1])
                self.assertGreater(pts[-1][0]-pts[-2][0],32.5)
            geometry={"lines":track_segments(tracks),"vias":vias,"arcNets":[],
                      "fills":[{"layer":ly,"net":"GND","polygon":[rect(0,0,1200,800)]}
                               for ly in pairs[0]["references"].values()]}
            outcome=check_pairs(pairs,geometry,"GND",1.6)
            self.assertTrue(outcome["ok"],outcome)

    def test_overlong_uncoupled_esd_fanout_is_flagged(self):
        raw,pads=fixture(4)
        raw["pcb"]["routing"]["differentialPairs"][0]["endLayer"]="top"
        for ref,x in (("H1",150),("H2",1050)):
            pads[ref]["pads"].append({"num":"3","x":x,"y":400,"w":65,"h":20,
                                     "net":"VBUS","layer":1,"tht":False})
        spec=DesignSpec.from_dict(raw)
        pairs=plan_pairs(spec,pads,routing_stack(4,spec.stackup_name),"GND")
        tracks,vias=route_pairs(pairs,pads,(1200,800),[],[],[])
        geometry={"lines":track_segments(tracks),"vias":vias,"arcNets":[],
                  "fills":[{"layer":ly,"net":"GND","polygon":[rect(0,0,1200,800)]}
                           for ly in pairs[0]["references"].values()]}
        outcome=check_pairs(pairs,geometry,"GND",1.6)
        self.assertFalse(outcome["ok"])
        self.assertIn("线距"," ".join(outcome["pairs"][0]["problems"]))

    def test_four_layer_3313_matches_both_physical_outer_sections(self):
        from easyboard.fab import profile
        from easyboard.design.stackup import USB2_OUTER_GEOMETRY
        four,six="JLC04161H-3313","JLC06161H-3313"
        c4,c6=profile(4),profile(6)
        a,b=c4["stackups"][four]["layers"],c6["stackups"][six]["layers"]
        self.assertEqual(a[:3],b[:3])
        self.assertEqual(a[-3:],[[x.replace("L5","L3").replace("L6","L4"),y] for x,y in b[-3:]])
        self.assertEqual(c4["dielectric"],c6["dielectric"])
        self.assertEqual(USB2_OUTER_GEOMETRY[four],USB2_OUTER_GEOMETRY[six])
        raw,pads=fixture(4);raw["board"]["stackup"]=four
        raw["pcb"]["routing"]["differentialPairs"][0]["endLayer"]="top"
        for p,y in zip(pads["H2"]["pads"],(407.9,392.1)):
            p.update(y=y,w=33.5,h=7.9,layer=1,tht=False)
        for num,y in (("3",423.7),("4",376.3)):
            pads["H2"]["pads"].append(dict(num=num,net="3V3",x=1050,y=y,w=33.5,h=7.9,layer=1,tht=False))
        spec=DesignSpec.from_dict(raw)
        pairs=plan_pairs(spec,pads,routing_stack(4,four),"GND")
        tracks,vias=route_pairs(pairs,pads,(1200,800),[],[],[])
        geom={"lines":track_segments(tracks),"vias":vias,"arcNets":[],
              "fills":[{"layer":ly,"net":"GND","polygon":[rect(0,0,1200,800)]} for ly in (15,16)]}
        result=check_pairs(pairs,geom,"GND",1.6)
        self.assertTrue(result["ok"],result)

    def test_lateral_shift_larger_than_forward_room_has_no_square_turn(self):
        import math
        raw,pads=fixture(4)
        raw["pcb"]["routing"]["differentialPairs"][0]["endLayer"]="top"
        for ref,x,y in (("H1",150,200),("H2",400,700)):
            for i,pad in enumerate(pads[ref]["pads"]):
                pad.update(x=x,y=y+(1,-1)[i]*9.5,w=12,h=7,layer=1,tht=False)
        spec=DesignSpec.from_dict(raw)
        pairs=plan_pairs(spec,pads,routing_stack(4,spec.stackup_name),"GND")
        tracks,vias=route_pairs(pairs,pads,(1000,950),[],[],[])
        for track in tracks:
            pts=track["points"]
            for a,b,c in zip(pts,pts[1:],pts[2:]):
                u=(b[0]-a[0],b[1]-a[1]);v=(c[0]-b[0],c[1]-b[1])
                self.assertGreaterEqual(sum(x*y for x,y in zip(u,v))/(math.hypot(*u)*math.hypot(*v)),math.cos(math.radians(45.05)))
        result=check_pairs(pairs,{"lines":track_segments(tracks),"vias":vias,"arcNets":[],
                 "fills":[{"layer":ly,"net":"GND","polygon":[rect(0,0,1000,950)]} for ly in (15,16)]},"GND",1.6)
        self.assertTrue(result["ok"],result)

    def test_small_longitudinal_margin_with_two_45_degree_turns(self):
        raw,pads=fixture(4);raw["board"]["stackup"]="JLC04161H-3313"
        raw["pcb"]["routing"]["differentialPairs"][0]["endLayer"]="top"
        for i,pad in enumerate(pads["H1"]["pads"]):
            pad.update(x=150,y=400+(1,-1)[i]*9.35,w=8,h=6)
        for i,pad in enumerate(pads["H2"]["pads"]):
            pad.update(x=464,y=700+(1,-1)[i]*9.35,w=8,h=6)
        spec=DesignSpec.from_dict(raw)
        pairs=plan_pairs(spec,pads,routing_stack(4,spec.stackup_name),"GND")
        tracks,vias=route_pairs(pairs,pads,(1000,950),[],[],[])
        geom={"lines":track_segments(tracks),"vias":vias,"arcNets":[],
              "fills":[{"layer":ly,"net":"GND","polygon":[rect(0,0,1000,950)]} for ly in (15,16)]}
        result=check_pairs(pairs,geom,"GND",1.6)
        self.assertTrue(result["ok"],result)
        self.assertLess(result["pairs"][0]["skewMm"],0.01)

    def test_pair_rejects_a_missing_or_wrong_production_stackup(self):
        raw, _ = fixture(4)
        raw["board"].pop("stackup")
        with self.assertRaisesRegex(SpecError, "board.stackup"):
            DesignSpec.from_dict(raw)
        raw["board"]["stackup"] = "JLC06161H-3313"
        with self.assertRaisesRegex(SpecError, "不适用于 4 层板"):
            DesignSpec.from_dict(raw)
