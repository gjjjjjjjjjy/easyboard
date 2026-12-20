"""同层铜片、跨层供电与原板变化。全部离线执行。"""
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from easyboard.design.netclass import net_props
from easyboard.design.physical_zones import inspect_zones, zone_summary
from easyboard.design.power import plan_power_regions, power_needs
from easyboard.design.pours import plan_pours
from easyboard.design.spec import DesignSpec
from easyboard.skills.easyboard.scripts.native_pours import compare, inventory, supply_notes


def copper(layer, right=30, net="5V"):
    return dict(net=net, layer=layer, polygon=[[0, 0, "L", right, 0, right, 30, 0, 30]])


class LayerPower(unittest.TestCase):
    def setUp(self):
        self.refs = ["U1", "C1"]
        self.data = dict(project={"name":"power"}, board=dict(layers=6, widthMm=20, heightMm=20),
                         parts=[dict(ref=r, lcsc="C1") for r in self.refs], nets={"5V":["U1.1", "C1.1"]},
                         netProps={"5V":dict(kind="power", currentMa=1100)})
        self.pads = {r+".1":dict(num="1", layer=2, net="5V", x=x, y=100, w=20, h=20)
                     for r,x in zip(self.refs, [100,200])}

    def plan(self):
        spec = DesignSpec.from_dict(self.data)
        pads = {r:dict(pads=[self.pads[r+".1"]]) for r in self.refs}
        props = net_props(spec)
        needs = power_needs(spec, props, pads)["needs"]
        regions = plan_power_regions(needs, pads, (800,800))
        return plan_pours(props, pads, (800,800), None, regions)

    def read(self, fills, before=()):
        spec = DesignSpec.from_dict(self.data)
        self.pending = []
        return inspect_zones(spec, dict(fills=fills, previousPours=before), self.pads, self.pending,
                             power_nets=["5V"])

    def test_bottom_smd(self):
        self.assertEqual([p["layer"] for p in self.plan()["pours"]],[2])
        for setting in [{}, {"pourAnchors":["U1.1","C1.1"]}]:
            self.data["netProps"]["5V"].update(setting)
            r = self.read([copper(2)])
            self.assertEqual(r["power"][0]["sharedLayers"],[2])
            self.assertEqual(self.pending,[])
            self.assertIn("同层同片 1/1",zone_summary(r))
            self.assertEqual(self.read([copper(1)])["power"][0]["shared"],[])

    def test_through_holes(self):
        self.pads["C1.1"]["layer"] = 12
        self.assertEqual(self.plan()["pours"][0]["layer"],2)
        self.assertEqual(self.read([copper(17)])["power"][0]["sharedLayers"],[])
        self.pads["U1.1"]["tht"] = True
        self.assertEqual(self.read([copper(17)])["power"][0]["sharedLayers"],[17])

    def test_mixed_faces_keep_route(self):
        self.pads["C1.1"].update(layer=1, x=100)
        r = self.plan()
        self.assertEqual([p["layer"] for p in r["pours"]],[1,2])
        groups=r["regions"]["5V"]["groups"]
        self.assertEqual([len(x["padsOutside"]) for x in groups],[1,1])
        z=self.read([copper(1), copper(2)])
        self.assertEqual(z["power"][0]["shared"],[])
        self.assertTrue(any("过孔" in m for m in self.pending))

    def test_different_layers_do_not_clip(self):
        pads = {"U1":dict(pads=[self.pads["U1.1"]]), "U2":dict(pads=[dict(self.pads["U1.1"],layer=1,net="P")])}
        needs = [dict(net=n,rule="E3",anchor=[(r,"1")]) for n,r in [("5V","U1"),("P","U2")]]
        a,b=plan_power_regions(needs,pads,(800,800))
        self.assertEqual(a["rect"],b["rect"])

    def test_partial_auto_coverage(self):
        r = self.read([copper(2,15)])
        self.assertEqual(r["power"][0]["outside"],["C1.1"])
        self.assertTrue(any("C1.1" in m for m in self.pending))
        self.assertEqual(r["observedPower"]["5V"]["layers"],[2])

    def test_trace_choice(self):
        self.data["netProps"]["5V"]["pour"]=False
        self.assertEqual(self.plan()["pours"],[])
        self.assertEqual(self.read([])["power"],[])
        self.assertEqual(self.pending,[])
        del self.data["netProps"]["5V"]["pour"]
        self.data["pcb"]={"power":{"pour":"off"}}
        self.assertEqual(self.read([])["power"],[])

    def test_old_copper_replaced(self):
        self.data["netProps"]["5V"]["currentMa"]=300
        r=self.read([copper(2)],[dict(net="5V",layer=16),dict(net="GND",layer=1)])
        self.assertEqual(r["observedPower"]["5V"]["removedLayers"],[16])
        self.assertTrue(any("16" in m and "5V" in m for m in self.pending))
        self.assertEqual(self.read([copper(2)],[dict(net="5V",layer=2)])["power"],[])
        self.assertEqual(self.pending,[])

    def test_fewer_regions_on_same_layer(self):
        prior = dict(net="5V", layer=2)
        pcb = dict(fills=[copper(2)], previousPours=[prior, prior], nativeNetworks={"pours":[prior]})
        pending=[]
        r = inspect_zones(DesignSpec.from_dict(self.data),pcb,self.pads,pending,power_nets=["5V"])
        self.assertEqual(r["observedPower"]["5V"]["reducedLayers"], [2])
        self.assertTrue(any("区域数减少" in p for p in pending))

    def test_bottom_relief(self):
        from importlib.util import find_spec
        if find_spec("shapely") is None:
            self.skipTest("CAM 依赖")
        fill=dict(layer=2,net="5V",polygon=[[14,0,"L",30,0,30,30,14,30]])
        spoke=dict(layer=2,net="5V",polygon=[[10,10,"L",17,10]],fill=False,lineWidth=1)
        g=self.read([fill,spoke])["power"][0]
        self.assertEqual(g["sharedLayers"],[2])
        self.assertEqual(g["byLayer"][2]["thermal"]["U1.1"],[0])
        self.assertEqual(self.read([fill,dict(spoke,layer=1)])["power"][0]["shared"],[])


class NativeInventory(unittest.TestCase):
    def test_supply_review_includes_track_only_custom_and_unfilled(self):
        board = dict(NET={'["NET","A"]': dict(netType="PWR")},
                     PAD_NET={i: dict(padNet="A") for i in range(4)},
                     LINE={"x": dict(netName="A", width=5.1), "y": dict(netName="VIO", width=8)},
                     ARC={"z": dict(netName="VIO", width=14)})
        counts = {("A", 2): Counter(objects=1), ("VIO", 15): Counter(plane=1),
                  ("VIO", 1): Counter(filled=1)}
        notes = list(supply_notes(board, counts, ["VIO"]))
        self.assertIn("A  4 焊盘  1 段  5.1 mil  未见区域实铺", notes)
        self.assertIn("VIO  0 焊盘  2 段  8–14 mil  实铺 ID 1/15", notes)
        self.assertEqual(len(list(supply_notes(board, {}, []))), 2)
        with self.assertRaisesRegex(ValueError, "VOUT"):
            list(supply_notes(board, counts, ["VOUT"]))

    def test_missing_power_class_is_visible(self):
        board = dict(NET={}, PAD_NET={}, LINE={}, ARC={})
        self.assertIn("--power", next(supply_notes(board, {}, [])))

    def test_incremental_delete_records_and_delimiters_in_key(self):
        def row(kind, key, body):
            return json.dumps(dict(type=kind, id=key)) + "|" * 2 + body
        records = [row("DOCHEAD", "p", '{"docType":"PCB","uuid":"a"}|'),
                   row("POUR", "keep", '{"netName":"VDD","layerId":1}|'),
                   row("POUR", "old", '{"netName":"VOUT","layerId":2}|'),
                   row("RULE_SELECTOR", "a" + "|" * 2 + "b", ""),
                   row("POUR", "old", "")]
        with TemporaryDirectory() as d:
            f = Path(d) / "change.epcb2"
            f.write_text("\r\n".join(records), encoding="utf-8")
            self.assertEqual(dict(inventory(f)), {("VDD", 1): Counter(objects=1)})
            f.write_text("\n".join(records)[:-1])
            with self.assertRaisesRegex(ValueError, "第 5 行"):
                inventory(f)

    def test_read_pair(self):
        def doc(uid):
            def entry(kind,key,body):
                return json.dumps(dict(type=kind,id=key))+"|"*2+json.dumps(body)+"|"
            return "\n".join([entry("DOCHEAD","",dict(docType="PCB",uuid=uid)),
                entry("POUR","x",dict(netName="p",layerId=2)),
                entry("POURED",json.dumps(["POURED","x"]),dict(pourFill=[dict(fill=True,path=[[1,2,3]])]))])
        with TemporaryDirectory() as d:
            f=Path(d)/"p.epro2"
            with ZipFile(f,"w") as a:
                a.writestr("p.epru",doc("a")+"\n"+doc("b"))
            with self.assertRaisesRegex(ValueError,"PCB UUID"):
                inventory(f)
            b=Path(d)/"b.epcb2"
            b.write_text(doc("c").replace('"fill": true','"fill": false').removesuffix("|"))
            self.assertEqual(list(compare(inventory(f,"a"),inventory(b))),["p  ID 2  1/1 → 0/1"])

    def test_plane_fills_are_separate_from_positive_pours(self):
        def board(kind, used):
            rows = [
                ("DOCHEAD", dict(docType="PCB", uuid="a")),
                ("LAYER", dict(layerId=15, layerType=kind, use=used)),
                ("LAYER_FILL", dict(fill=[dict(netName="GND", layerId=15, path=[[1, 2, 3]])]*2))]
            return "\n".join(json.dumps(dict(type=t, id="k")) + "|"*2 + json.dumps(b) + "|" for t, b in rows)
        with TemporaryDirectory() as d:
            f = Path(d)/"test.epcb2"
            f.write_text(board("PLANE", True))
            original = inventory(f)
            self.assertEqual(original["GND", 15], {"plane": 2})
            for kind, used in [("SIGNAL", True), ("PLANE", False)]:
                f.write_text(board(kind, used))
                self.assertEqual(list(compare(original, inventory(f))), ["GND  ID 15  负片 2 片 → 0/0"])
