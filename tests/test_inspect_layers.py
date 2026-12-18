"""Run the editor's actual read-only JS with a small four-layer fixture."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "JavaScript runtime required")
class InspectLayers(unittest.TestCase):
    def test_enabled_inner_plane_tracks_and_outer_layer_names(self):
        js = Path(__file__).resolve().parents[1]/"easyboard/eda/js/pcb_inspect.js"
        harness = r"""
const fs = require('fs'), assert = require('node:assert/strict');
const Async = (async () => {}).constructor;
const shape = layer => ({getState_Layer:()=>layer});
const all = xs => ({getAll:async()=>xs});
const eda = {dmt_EditorControl:{openDocument:async()=>1,activateDocument:async()=>{},waitForDocumentReady:async()=>true},
  pcb_Layer:{getAllLayers:async()=>[2,1,16,15,7].map(id=>({id,name:'layer'+id,layerStatus:1,type:id===7?'SILK':id===15?'PLANE':'SIGNAL'}))},
  pcb_PrimitiveLine:all([shape(2),shape(15),shape(16),shape(16),shape(7)]), pcb_PrimitiveArc:all([shape(15)]),
  pcb_PrimitiveVia:all([]),pcb_PrimitivePour:all([]),pcb_PrimitivePoured:all([]),
  pcb_PrimitiveRegion:all([]),pcb_PrimitiveComponent:all([]),pcb_Drc:{checkDetailed:async()=>({totalCount:0,groups:[]})}};
new Async('eda','__CLI__',fs.readFileSync(process.argv[1],'utf8'))(eda,{args:{pcbUuid:'example'}}).then(r=>{
  assert.deepEqual(r.copperLayerIds,[1,15,16,2]);
  assert.deepEqual(r.planes,[{id:15,name:'layer15'}]);
  assert.deepEqual(r.pours,[]);
  assert.deepEqual(r.tracksByLayer,{L1:0,L2:1,L3:2,L4:1});
  assert.deepEqual(r.arcsByLayer,{L1:0,L2:1,L3:0,L4:0});
}).catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(["node","-e",harness,str(js)], check=True)
