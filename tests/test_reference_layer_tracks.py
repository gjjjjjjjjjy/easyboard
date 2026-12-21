"""Run the editor routing script against the native-shaped plane and trace readback."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "JavaScript runtime required")
class PlaneReadback(unittest.TestCase):
    def test_only_own_net_can_use_reference_layer_and_fill_must_exist(self):
        script = Path(__file__).resolve().parents[1] / "easyboard/eda/js/pcb_route.js"
        js = r"""
const assert = require('node:assert/strict');
const run = new ((async()=>{}).constructor)('eda','__CLI__',require('fs').readFileSync(process.argv[1], 'utf8'));
const shape = (layer, net) => ({getState_Net:()=>net,getState_Layer:()=>layer,getState_PrimitiveId:()=>String(layer),
                              getState_PourPriority:()=>0});
const all = (items) => ({getAll:async()=>items});
async function trial(lineNet, arcNet, filled, messages) {
  const plane = [1,15,16,2].map(l=>shape(l,'VSS'));
  const eda = {pcb_PrimitivePour:{...all(plane),rebuildAllCopperRegions:async()=>plane.map(p=>({
    pourPrimitiveId:p.getState_PrimitiveId(),pourFills:filled?[1]:[]}))},
    pcb_Document:{startAutoRouting:async()=>({jobId:1}),getAutoJobStatus:async()=>({state:'completed'}),save:async()=>true},
    sys_Timer:{setTimeoutTimer:(_name,_n,f)=>f()},pcb_Drc:{check:async()=>[]},pcb_PrimitiveVia:all([]),
    pcb_PrimitiveLine:all([shape(15,lineNet)]),pcb_PrimitiveArc:all([shape(16,arcNet)])};
  let engine = {kind:'regular'};
  if (messages) {
    eda.pcb_Drc.getAllDifferentialPairs = async()=>[{name:'A',positiveNet:'P',negativeNet:'N'}];
    eda.pcb_Document.getAutoJobLog = async id=>{
      assert.equal(id,1);
      return {logs:messages.map(message=>({message}))};
    };
    engine = {kind:'ultra',nativePairs:[{name:'A',positive:'P',negative:'N'}],config:{pairClasses:[]}};
  }
  return run(eda,{args:{layerStack:{copper:[1,15,16,2],signal:[1,2],groundPlanes:[15,16]},
    createGround:false,engine,pourNet:'VSS'}});
}
(async()=>{
  const result = await trial('VSS','VSS',true);
  assert.equal(result.saved,true);
  assert.equal(result.steps.some(s=>s.name.startsWith("nativePairResult:")),false);
  const job = await trial('VSS','VSS',true,['unrelated private content',
    '   0.5 PAIR FAIL A .8/.9 > .C1/.C2 same part 0ms',
    '   0.6 pairs done, edges 11 failed 11 pair states 0']);
  assert.equal(job.status.state,'completed');
  assert.deepEqual(job.steps.find(s=>s.name==='nativePairResult:main').value,
    {jobId:1,counts:{edges:11,failed:11,states:0},samePart:['A']});
  assert.equal(JSON.stringify(job).includes('unrelated private content'),false);
  assert.deepEqual(result.fills.map(f=>[f.layer,f.fillCount]),[[1,1],[15,1],[16,1],[2,1]]);
  await assert.rejects(trial('OTHER_GND','VSS',true),/参考地层.*15/);
  await assert.rejects(trial('VSS','DATA',true),/参考地层.*16/);
  await assert.rejects(trial('VSS','VSS',false),/参考地未铺出铜皮/);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
        subprocess.run(["node","-e",js,str(script)], check=True)


class PairLogTest(unittest.TestCase):
    def test_completed_without_pair_paths(self):
        from easyboard.design.native_checks import native_pair_notes
        job = dict(jobId=21, samePart=["A"], counts=dict(edges=11, failed=11, states=0))
        step = dict(name="nativePairResult:main", ok=True, value=job)
        notes = list(native_pair_notes([step]))
        self.assertIn("11/11", notes[0])
        self.assertIn("同一器件 A", notes[1])
        job["samePart"] = []
        job["counts"] = dict(edges=1, failed=0, states=1)
        self.assertEqual(list(native_pair_notes([step])), [])
        del job["counts"]
        self.assertIn("缺配对计数", next(native_pair_notes([step])))


class RetainedGroundContact(unittest.TestCase):
    def test_rotated_package_exposes_original_ground_fanout(self):
        from easyboard.design.ground import retained_pad_contacts
        pad={"x":1289.5,"y":1210.7,"num":"32","net":"CAN_RX","layer":1,"tht":False,"shape":"RECT"}
        line={"id":"old","net":"GND","layer":1,"x0":1289.5,"y0":1210.7,"x1":1289.5,"y1":1259.94}
        pads={"U1":{"pads":[pad]}}
        self.assertEqual(retained_pad_contacts(pads,[line],"GND")[0]["pad"],"U1.32")
        self.assertEqual(retained_pad_contacts(pads,[dict(line,layer=2)],"GND"),[])
        pad.update(net="GND",num="8")
        self.assertEqual(retained_pad_contacts(pads,[line],"GND"),[])
