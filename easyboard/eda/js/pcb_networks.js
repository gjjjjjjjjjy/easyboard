// 按指定 PCB 读取飞线、同层铺铜和网络规则。图元在编辑器内聚合，避免整板数据占用模型上下文。
const {pcbUuid,nets} = __CLI__.args;
const editor = eda.dmt_EditorControl;
const tab = await editor.openDocument(pcbUuid);
if (!tab) throw new Error('网络复核无法打开 PCB ' + pcbUuid);
await editor.activateDocument(tab);
if (!await editor.waitForDocumentReady(tab,60000)) throw new Error('网络复核 PCB 未就绪');
const counts = new Map(), seen = new Set();
let cursor, total=0;
while (true) {
  const page = await eda.pcb_Document.getRatlines({limit:200,cursor});
  if (!(Array.isArray(page.items) && typeof page.hasMore==='boolean')) throw new Error('飞线返回格式异常');
  for (const {net,startId,endId,start,end,length} of page.items) {
    if (!counts.has(net)) counts.set(net,{count:0,examples:[]});
    const entry = counts.get(net);
    entry.count++;
    if (entry.count<=3) entry.examples.push({startId,endId,start,end,length});
    total++;
  }
  if (!page.hasMore) {
    if (page.total!==undefined && total!==page.total) throw new Error('飞线分页数量不一致');
    break;
  }
  cursor = page.nextCursor;
  if (!cursor) throw new Error('飞线分页游标缺失');
  if (seen.has(cursor)) throw new Error('飞线分页游标重复');
  seen.add(cursor);
}
const pours = new Map();
for (const p of await eda.pcb_PrimitivePour.getAll()) {
  const id = p.getState_PrimitiveId();
  pours.set(id,{id,layer:p.getState_Layer(),net:p.getState_Net(),actualPriority:p.getState_PourPriority(),fillCount:0});
}
for (const fill of await eda.pcb_PrimitivePoured.getAll()) {
  const p = pours.get(fill.getState_PourPrimitiveId());
  if (!p) throw new Error('实铺铜皮缺少对应的覆铜边框');
  p.fillCount += fill.getState_PourFills().length;
}
const pairs = Object.values(await eda.pcb_Drc.getAllDifferentialPairs())
  .map(({name,positiveNet,negativeNet})=>({name,positiveNet,negativeNet}));
const groups = (await eda.pcb_Drc.getAllEqualLengthNetGroups()).map(({name,nets})=>({name,nets}));
const rules = new Map(), lengthRules = new Map();
for (const row of await eda.pcb_Drc.getNetRules()) {
  if (row.type==='netClass') {
    const {sub,...parent}=row;
    for (const member of sub) rules.set(member.name,{member,parent});
  } else if (row.type==='equalLengthGroup') {
    // 同一个网络可以同时属于网络类和等长组。单独保留组约束。
    const {sub,...group}=row;
    lengthRules.set(group.name,group);
    for (const member of sub) {
      if (!rules.has(member.name)) rules.set(member.name,{member});
    }
  } else if (row.type==='net') rules.set(row.name,{member:row});
  else throw new Error('未知网络规则类型 ' + row.type);
}
for (const group of groups) {
  if (lengthRules.has(group.name)) group.rule=lengthRules.get(group.name);
}
const known = new Set(await eda.pcb_Net.getAllNetsName());
const details=[];
for (const name of new Set(nets)) {
  if (!known.has(name)) {
    details.push({name,missing:true});
    continue;
  }
  const lengthMil = await eda.pcb_Net.getNetLength(name);
  if (!Number.isFinite(lengthMil)) throw new Error(name+' 缺少网络长度');
  const primitives = await eda.pcb_Net.getAllPrimitivesByNet(name);
  const types = new Map(), layers = new Map(), planes = new Map();
  for (const item of primitives) {
    const type = item.pcbItemPrimitiveType;
    if (!type) throw new Error(name+' 网络图元缺少类型');
    types.set(type,(types.get(type) ?? 0)+1);
    if (type==='Inner') {
      const layer=item.layerId;
      if (!planes.has(layer)) planes.set(layer,{layer,regions:0,contours:0});
      const plane=planes.get(layer);
      plane.regions++;
      plane.contours+=item.copperPath.length;
    }
    if (type==='Track') {
      const id = item.layerId;
      if (!(Number.isInteger(id) && Number.isFinite(item.width))) throw new Error(name+' 线段缺少层或宽度');
      if (!layers.has(id)) layers.set(id,new Set());
      layers.get(id).add(item.width);
    }
  }
  const tracks = Array.from(layers,([layer,widths])=>({layer,widthsMil:[...widths].sort((a,b)=>a-b)}));
  const innerPlanes=[...planes.values()].sort((a,b)=>a.layer-b.layer);
  details.push({name,lengthMil,innerPlanes,primitives:Object.fromEntries(types),tracks,rule:rules.get(name),
                equalLengthGroups:groups.filter(g=>g.nets.includes(name)).map(g=>g.name)});
}
return {ratlineCount:total,ratlines:Object.fromEntries(counts),pours:[...pours.values()],pairs,groups,details};
