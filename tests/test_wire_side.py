"""Run the production EDA JS against boundary and inset pin geometry."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "requires JavaScript runtime")
class WireSide(unittest.TestCase):
    def test_instance_side_controls_wire_at_boundary_and_inside_body(self):
        script = Path(__file__).resolve().parents[1] / "easyboard/eda/js/wire_nets.js"
        js = r"""
const fs=require('node:fs'),assert=require('node:assert/strict'), lines=[];
const pins=[[-15,15,'top'],[-50,-190,'bottom'],[0,0,'left'],[5,0,'right'],[0,0,'unknown']]
 .map(([x,y,side],i)=>({x,y,side,pinNumber:String(i+1),bodyBBox:{minX:-115,minY:-200,maxX:115,maxY:180}}));
const eda={sch_SourcePin:{getGeometry:async()=>({ok:true,value:pins})},
 sch_SourcePrimitiveWire:{add:async({line})=>{lines.push(line);return {ok:true}}},
 sch_SourceDocument:{waitForPersistReady:async()=>true}};
const args={components:{U1:{primitiveId:'u',pins:{1:'a',2:'b',3:'c',4:'d',5:'e'}}}};
new ((async()=>{}).constructor)('eda','__CLI__',fs.readFileSync(process.argv[1],'utf8'))(eda,{args}).then(r=>{
 assert.deepEqual(lines.map(l=>l[1]),[[-15,35],[-50,-210],[-20,0],[25,0]]);
 assert.equal(r.wires[4].error,'PIN_SIDE_UNKNOWN');
}).catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(["node", "-e", js, str(script)], check=True)
