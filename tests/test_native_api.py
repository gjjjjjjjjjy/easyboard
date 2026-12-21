"""Editor API readback and its use in EasyBoard's existing review path."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from easyboard import cli
from easyboard.design.native_checks import network_notes, pour_notes, schematic_notes
from easyboard.eda.cli import EdaError, script_source

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "需要 Node 执行编辑器脚本")
class NativeScripts(unittest.TestCase):
    def run_js(self, script, test):
        source = "const run = new ((async()=>{}).constructor)('eda','__CLI__',require('fs').readFileSync(0,'utf8'));\n"
        source += "const assert=require('node:assert/strict');\n(async()=>{\n" + test + "\n})().catch(e=>{console.error(e);process.exitCode=1;});"
        subprocess.run(["node", "-e", source], input=script_source(ROOT/"easyboard"/"eda"/"js"/(script+".js")), text=True,
                       check=True, timeout=8)

    def test_panel_publishes_once_to_registered_extension(self):
        self.run_js("sch_sim_panel", """
const sent=[];
const bus={rpcCallPublic: async topic=>{
    assert.equal(topic,'jlc-ngspice-waveform:request-netlist');
    return null;
  },publishPublic:(topic,args)=>sent.push([topic,args])};
const data={args:{protocolVersion:3,analysis:{type:'dc'},netlist:'example'}};
const eda={sys_MessageBus:bus};
assert.deepEqual(await run(eda,data),{submitted:true});
assert.deepEqual(sent,[['jlc-ngspice-waveform:netlist',data.args]]);
bus.rpcCallPublic=async()=>{throw new Error('unregistered');};
await assert.rejects(run(eda,data),/unregistered/);
assert.equal(sent.length,1);
""")

    def test_pcb_outline_uses_shape_parameters_and_curve_extents(self):
        self.run_js("pcb_pads", """
const empty = {getAll: async()=>[]};
const outline = async (...sources) => {
  const eda = {
    dmt_EditorControl: {openDocument:async()=>1, activateDocument:async()=>{}, waitForDocumentReady:async()=>true},
    pcb_PrimitiveComponent:empty, pcb_PrimitiveVia:empty, pcb_PrimitiveLine:empty,
    pcb_Layer:{getAllLayers:async()=>[]},
    pcb_PrimitivePolyline:{getAll:async()=>sources.map(path=>({
      getState_Layer:()=>11, getState_Polygon:()=>({
        getSource:()=>path, discretize:()=>[{x:2,y:-6},{x:5,y:0},{x:2,y:6}]
      })}))}
  };
  return (await run(eda,{args:{pcbUuid:'p'}})).outline;
};
const rect = await outline(['R',-1437.0079,1043.3071,2874.0157,2086.6142,0,118.1102]);
assert.equal(((rect[2]-rect[0])*.0254).toFixed(2),'73.00');
assert.equal(((rect[3]-rect[1])*.0254).toFixed(2),'53.00');
assert.deepEqual(await outline(['R',10,70,65,25,0,3]),[10,45,75,70]);
assert.deepEqual(await outline([0,0,'L',5,1,2,7],['CIRCLE',5,1,2]),[0,-1,7,7]);
assert.deepEqual(await outline([2,-6,'ARC',90,2,6]),[2,-6,5,6]);
const circle = await outline([-5,0,'CARC',180,5,0,'CARC',180,-5,0]);
assert.deepEqual(circle.map(v=>Math.round(v)),[-5,-5,5,5]);
const upper = await outline([-5,0,'CARC',-180,5,0,'L',5,-2,-5,-2]);
assert.deepEqual(upper.map(v=>Math.round(v)),[-5,-2,5,5]);
await assert.rejects(outline([3,0,'CARC',0,5,0]),/圆心角/);
assert.equal(await outline(),null);
""")

    def test_through_hole_geometry_is_read_by_pad_id_in_both_stages(self):
        for script in ("pcb_pads", "pcb_prepare"):
            with self.subTest(script=script):
                self.run_js(script, """
const all=xs=>({getAll:async()=>xs});
const obj=s=>Object.fromEntries(Object.keys(s).map(k=>['getState_'+k,()=>s[k]]));
const component=obj({X:0,Y:0,Rotation:0,PrimitiveId:'test',Designator:'J1'});
const pin=id=>obj({X:0,Y:0,Rotation:0,PrimitiveId:id,PadNumber:1,Net:'GND',Layer:12,Pad:['OVAL',1.1,78.7]});
let calls=0;
const eda={
 dmt_EditorControl:{openDocument:async()=>1,activateDocument:async()=>{},waitForDocumentReady:async()=>true},
 pcb_PrimitiveComponent:{...all([component]),getAllPinsByPrimitiveId:async()=>[pin('a'),pin('b')]},
 pcb_Net:{getAllPrimitivesByNet:async net=>{
   calls++;
   assert.equal(net,'GND');
   return ['b','a'].map(id=>({pcbItemPrimitiveType:'Pad',layerId:12,globalIndex:id,
     topWidth:4.33,bottomWidth:4.33,topHeight:id==='b'?9:7.87,bottomHeight:7.87}));
 }},
 pcb_PrimitiveVia:all([]),pcb_PrimitiveLine:all([]),pcb_PrimitivePolyline:all([]),
 pcb_Layer:{getAllLayers:async()=>[]}
};
const result=await run(eda,{args:{pcbUuid:'p'}});
const {pads}=result.footprints ? result.footprints.J1 : result.pads.J1;
assert.equal(calls,1);
assert.deepEqual(pads.map(p=>[p.w,p.h].map(v=>v.toFixed(1))),[['43.3','78.7'],['43.3','90.0']]);
eda.pcb_Net.getAllPrimitivesByNet=async()=>[];
await assert.rejects(run(eda,{args:{pcbUuid:'p'}}),/缺少通孔焊盘/);
""")

    def test_default_search_groups_ids_and_waits_only_for_initialization(self):
        self.run_js("find_parts", """
let calls=0, batches=[];
const eda={sys_Timer:{setTimeoutTimer:(key,delay,fn)=>fn()},lib_Device:{
  search:async key=>{
    calls++;
    if(calls===1)throw Object.assign(Error('cold'),{code:'DOCUMENT_NOT_READY'});
    if(key==='bad')throw Error('offline');
    if(key==='empty')return [];
    return [{supplierId:'C99111111'},{supplierId:'C1'},{supplierId:'C1'}];
  },
  getByLcscIds:async ids=>{
    batches.push(ids);
    return [{otherProperty:{'Supplier Part':'C1','Manufacturer Part':'R1'},description:'test'}];
  }
}};
const args={queries:['abc',' ABC ','b','bad','empty'].map(key=>({key,limit:3}))};
const result=await run(eda,{args});
assert.deepEqual(batches,[['C1']]);
assert.equal(calls,5);
assert.equal(result.abc[0].lcsc,'C1');
assert.deepEqual(result.abc,result[' ABC ']);
assert.equal(result.empty.length,0);
assert.deepEqual(result.__errors__,{bad:'Error: offline'});
""")

    def test_native_batch_query_order_pagination_and_empty_group(self):
        self.run_js("find_parts", """
const sizes=[];
const device=n=>({attributes:{'Supplier Part':'C'+n,Package:'0402'},description:'resistor',symbol:null,
                  footprint:{displayTitle:'R0402'}});
const eda={lib_Device:{batchSearchDevices:async ({queries})=>{
  sizes.push(queries.length);
  assert(queries.every(q=>q.limit<=10));
  return queries.filter(q=>q.wd==='x0').map(q=>({wd:q.wd,total:12,
    devices:Array.from({length:Math.min(12-q.offset,q.limit)},(_,n)=>device(q.offset+n))}));
}}};
const args={nativeBatch:true,queries:Array.from({length:101},(_,i)=>({key:'x'+i,limit:11}))};
const r=await run(eda,{args});
assert.deepEqual(sizes,[100,1,1]);
assert.equal(r.x0[10].lcsc,'C10');
assert.equal(r.x0[0].libraryFootprint,'R0402');
assert.deepEqual(r.x100,[]);
eda.lib_Device.batchSearchDevices=async()=>{throw Error('result.lists')};
await assert.rejects(run(eda,{args}),/result.lists/);
""")

    def test_active_pages_and_full_export(self):
        self.run_js("schematic_check", """
let active, sync=false;
const opened=[];
const ctl={openDocument:async id=>id,activateDocument:async id=>{active=id;opened.push(id);sync=false;},
           waitForDocumentReady:async()=>true};
const eda={dmt_EditorControl:ctl,dmt_Schematic:{getAllSchematicsInfo:async()=>[
  {page:[{uuid:'elsewhere'}]},{page:['a','b'].map(uuid=>({uuid,name:uuid}))}]},
  sch_Document:{waitForAllDocsConsistent:async()=>{sync=true;return {ok:true}},
    checkComponentOverlaps:async()=>{assert(sync);return {pageUuid:active,checkedCount:1,
      uncheckedComponents:active==='b'?[{primitiveId:'missing'}]:[],overlaps:[]}}},
  sch_ManufactureData:{getNetlistFile:async()=>({text:async()=>'{}'}),getPngFile:async()=>({size:3})},
  sch_Drc:{check:async()=>[]},sys_FileSystem:{saveFileToFileSystem:async()=>true}};
const args={pageUuid:'a',netlistName:'fixture'};
const r=await run(eda,{args});
assert.deepEqual(opened,['b','a']);
assert.deepEqual(r.componentChecks.map(c=>c.pageUuid),['a','b']);
assert.equal(r.componentChecks[1].uncheckedComponents.length,1);
eda.sch_Document.checkComponentOverlaps=async()=>({pageUuid:'other'});
await assert.rejects(run(eda,{args}),/活动图页/);
eda.sch_Document.waitForAllDocsConsistent=async()=>({ok:false});
await assert.rejects(run(eda,{args}),/未同步/);
""")

    def test_network_rules_class_members_and_paged_ratlines(self):
        self.run_js("pcb_networks", """
const ctl={openDocument:async id=>id,activateDocument:async()=>{},waitForDocumentReady:async()=>true};
const edge={net:'D+',startId:'J1',endId:'U1'};
const empty={getAll:async()=>[]};
const eda={dmt_EditorControl:ctl,pcb_PrimitivePour:empty,pcb_PrimitivePoured:empty,
 pcb_Document:{getRatlines:async({cursor})=>cursor?{items:[edge],total:2,hasMore:false}
             :{items:[edge],hasMore:true,nextCursor:'next'}},
 pcb_Net:{getAllNetsName:async()=>['D+'],getNetLength:async()=>0,
          getAllPrimitivesByNet:async()=>[{pcbItemPrimitiveType:'Track',layerId:15,width:8},
            {pcbItemPrimitiveType:'Inner',layerId:16,copperPath:[[1],[2]]},
            {pcbItemPrimitiveType:'Inner',layerId:16,copperPath:[[3]]}]},
 pcb_Drc:{getAllDifferentialPairs:async()=>({a:{name:'USB',positiveNet:'D+',negativeNet:'D-'}}),
          getAllEqualLengthNetGroups:async()=>[{name:'eq',nets:['D+','D-']}],
          getNetRules:async()=>[{name:'USB',type:'netClass',Track:'class',sub:[{name:'D+',Track:'override'}]},
            {name:'eq',type:'equalLengthGroup',targetNet:'D-',sub:[{name:'D+',Track:'default'}]}]}};
const args={pcbUuid:'pcb',nets:['D+','missing']};
const r=await run(eda,{args});
assert.equal(r.ratlines['D+'].count,2);
assert.equal(r.pairs[0].positiveNet,'D+');
const n=r.details[0];
assert.equal(n.rule.parent.Track,'class');
assert.equal(n.rule.member.Track,'override');
assert.equal(n.lengthMil,0);
assert.deepEqual(n.equalLengthGroups,['eq']);
assert.equal(r.groups[0].rule.targetNet,'D-');
assert.deepEqual(n.innerPlanes,[{layer:16,regions:2,contours:3}]);
assert.equal(n.tracks[0].layer,15);
assert(r.details[1].missing);
eda.pcb_Document.getRatlines=async()=>({items:[],hasMore:true,nextCursor:'x'});
await assert.rejects(run(eda,{args}),/游标重复/);
""")

    def test_camera_restored_on_failed_export(self):
        self.run_js("pcb_preview3d", """
const original={position:{x:0,y:0,z:5},target:{x:0,y:0,z:0},up:{x:0,y:1,z:0},scale:1};
let pose=original;
const eda={sys_Timer:{setTimeoutTimer:(key,delay,fn)=>fn()},
 dmt_EditorControl:{openDocument:async id=>id,activateDocument:async()=>{},waitForDocumentReady:async()=>true,
   openPcb3DPreview:async id=>id+'3d',getCurrentRenderedAreaImage:async id=>{
     assert.equal(id,'board3d');assert(pose.position.z<0);return undefined;}},
 pcb_3DPreview:{getCamera:async()=>({message:pose}),setCamera:async p=>{pose=p;},
                getEngineInfo:async()=>({fps:30,ptNum:100})}};
await assert.rejects(run(eda,{args:{view:'bottom',pcbUuid:'board',imagePath:'test.png'}}),/PNG/);
assert.deepEqual(pose,original);
""")


class ReadbackTests(unittest.TestCase):
    def test_relative_order_in_each_layer_and_missing_copper(self):
        plan = [dict(id=k, layer=layer, net=n, priority=i) for k,layer,n,i in
                [('a',1,'V',0),('b',1,'G',1),('c',2,'G',0)]]
        actual = [dict(p,actualPriority=p["priority"]+4,fillCount=1) for p in reversed(plan)]
        self.assertEqual(pour_notes(plan,actual),[])
        actual[2]["actualPriority"]=7
        self.assertIn("覆铜优先级",pour_notes(plan,actual)[0])
        actual[1]["fillCount"]=0
        actual[0]["net"]="wrong"
        notes=pour_notes(plan,actual)
        self.assertEqual(len(notes),3)
        self.assertTrue(any('ID c 未读回' in item for item in pour_notes(plan,actual[1:])))

    def test_pair_assignment_and_count_disagreement(self):
        pair=SimpleNamespace(name='USB',positive='dp',negative='dn')
        metrics={key:dict(actual=n,layers=[1],viaCount=0) for key,n in [('dp','$1'),('dn','$2')]}
        obs=dict(pours=[],ratlines={},pairs=[dict(name='usb',positiveNet='$2',negativeNet='$1')],
                 details=[dict(name='$1',primitives={'Via':1},tracks=[dict(layer=1)],rule={},
                               lengthMil=100,equalLengthGroups=['A'])])
        issues=network_notes(obs,[],[pair],metrics)
        self.assertTrue(any('差分分配冲突' in i for i in issues))
        self.assertTrue(any('过孔' in i for i in issues))
        self.assertEqual(metrics['dp']['nativeTotalMm'],2.54)

    def test_suspect_and_unmeasured_are_distinct(self):
        notes=schematic_notes([dict(name='P2',overlaps=[dict(componentA=dict(designator='R1',primitiveId='a'),
                componentB=dict(primitiveId='b'))],uncheckedComponents=[dict(primitiveId='c')])])
        self.assertIn('R1、b',notes[0])
        self.assertIn('未取得包围盒 c',notes[1])

    def test_drc_error_is_not_a_success(self):
        with patch.object(cli,'_project_session') as sess, redirect_stdout(io.StringIO()) as output:
            sess.return_value.__enter__.return_value.invoke.side_effect=[
                dict(boards=[dict(name='B',pcbUuid='p')]), dict(ready=True,drc=dict(error='failed')),
                dict(ratlineCount=0,details=[]), dict(pads={}, lines=[], vias=[])]
            self.assertEqual(cli.main(['inspect','--project','P','--board','B','--json']),1)
            self.assertEqual(json.loads(output.getvalue())['drc']['error'],'failed')

    def test_png_size_mismatch_no_output(self):
        with tempfile.TemporaryDirectory() as d, patch.object(cli,'_project_session') as sess:
            dest=Path(d)/'preview.png'
            sess.return_value.__enter__.return_value.invoke.side_effect=[
                dict(boards=[dict(name='B',pcbUuid='p')]), dict(size=15)]
            args=SimpleNamespace(project='P',board='B',view='top',out=dest)
            with self.assertRaises(EdaError):
                cli.cmd_preview3d(args)
            self.assertEqual(list(Path(d).iterdir()),[])
