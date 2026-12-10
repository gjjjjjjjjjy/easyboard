import unittest
import subprocess
import shutil
from pathlib import Path
from easyboard.pipeline import ground_opens_before_stitch,final_stitch_drc


def native(net):
    return {"name":net,"list":[{"net":net,"explanation":{"errData":{"errorType":"No Connection"}}}]}


class GroundCompletionTests(unittest.TestCase):
    def test_only_main_ground_opens_continue_to_the_existing_copper_completion_step(self):
        err=[{"name":"Connection Error","list":[native("GND")]}]
        self.assertTrue(ground_opens_before_stitch(err,"GND"))
        for fault in [[],None,[{"name":"Connection Error","list":[]}],
                      [{"name":"Connection Error","list":[native("GND"),native("RESET")]}],
                      [{"name":"Clearance Error","list":[native("GND")]}],
                      [{"name":"Connection Error","list":[{"name":"GND","list":[{"net":"GND"}]}]}]]:
            self.assertFalse(ground_opens_before_stitch(fault,"GND"))

    def test_only_an_actual_empty_drc_result_means_zero(self):
        self.assertEqual(final_stitch_drc({"groups":[],"violationCount":0}),{"byCategory":{}})
        self.assertEqual(final_stitch_drc({"groups":[{"name":"Connection Error","count":4}],"violationCount":4}),{"byCategory":{"Connection Error":4}})
        for bad in [{"groups":[{"name":"Connection Error","count":1}],"violationCount":2},None,{},{"groups":[],"violationCount":1},{"error":"offline","groups":[]}]:
            self.assertIn("error",final_stitch_drc(bad))

    @unittest.skipUnless(shutil.which("node"), "requires JavaScript runtime")
    def test_stitch_reads_both_ground_pad_names_in_one_native_group(self):
        js = r"""
const fs=require('node:fs'),assert=require('node:assert/strict');
const fn=new ((async()=>{}).constructor)('eda','__CLI__',fs.readFileSync(process.argv[1],'utf8'));
const terminals=['C19_2','R22_2'].map((p,i)=>({errorType:'Connection Error',ruleName:'Common',net:'GND',
 obj1:{suffix:'(GND): '+p,typeName:'SMD Pad'},pos:{x:38+i,y:110},
 explanation:{errData:{errorType:'No Connection'}}}));
const tree=[{name:'Connection Error',count:1,list:[{name:'GND',list:terminals}]}];
const eda={pcb_PrimitivePour:{getAll:async()=>[],rebuildAllCopperRegions:async()=>{}},
 pcb_PrimitivePoured:{getAll:async()=>[]},pcb_PrimitiveVia:{getAll:async()=>[]},
 pcb_Document:{save:async()=>true},pcb_Drc:{check:async()=>tree}};
(async()=>{const out=(await fn(eda,{args:{drc:true}})).drc;
 assert.deepEqual(out.groups,[{name:'Connection Error',count:2}]);
 assert.deepEqual(out.violations.map(v=>v.object1),['(GND): C19_2','(GND): R22_2']);
 assert.equal(out.violations[0].x,380);
 tree[0].list=[];assert.match((await fn(eda,{args:{drc:true}})).drc.error,/明细/);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        script=Path(__file__).resolve().parents[1]/"easyboard/eda/js/pcb_stitch.js"
        subprocess.run(["node","-e",js,str(script)],check=True)

    def test_ground_via_can_escape_between_four_blocking_pads(self):
        from easyboard.design.ground import plan_ground_vias,_spoke_box_distance
        def pad(num,x,y,net,w):
            return dict(num=num,x=x,y=y,net=net,w=w,h=w,rot=0)
        pads={"R22":{"x":145,"y":150,"pads":[pad("2",150,150,"GND",12)]},
              "X":{"x":150,"y":150,"pads":[pad(str(i),150+x,150+y,"foreign",8)
                        for i,(x,y) in enumerate(((26,0),(-26,0),(0,26),(0,-26)))]}}
        self.assertEqual(plan_ground_vias(pads,(300,300),"GND")["skipped"],["R22.2"])
        pads["X"]["pads"]=[pad(str(i),150+x,150+y,"foreign",8)
                            for i,(x,y) in enumerate(((30,0),(-30,0),(0,30),(0,-30)))]
        routed=plan_ground_vias(pads,(300,300),"GND")
        self.assertEqual(routed["skipped"],[])
        via,=routed["vias"]
        self.assertAlmostEqual(abs(via["x"]-150),abs(via["y"]-150))
        self.assertGreater(abs(via["x"]-150),0)
        self.assertEqual(_spoke_box_distance((0,0),(10,10),(3,4,6,8)),0)
        self.assertGreater(_spoke_box_distance((0,0),(10,10),(1,7,2,8)),3)
        self.assertEqual(_spoke_box_distance((4,5),(10,10),(3,4,6,8)),0)
