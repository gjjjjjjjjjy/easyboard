// 只读：打开 PCB，读回各器件焊盘绝对坐标、板框范围、已有过孔与走线（mil）。args: { pcbUuid }
// Session.invoke 共用 component_pads.js 读取焊盘。
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
const tab = await eda.dmt_EditorControl.openDocument(__CLI__.args.pcbUuid);
if (tab) { try { await eda.dmt_EditorControl.activateDocument(tab); } catch (e) { /* 激活失败时仍按 UUID 等待 */ } } // 懒加载标签页须激活后才加载
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tab || __CLI__.args.pcbUuid, 20000))) {
  throw new Error('PCB 文档未能加载（状态 ' + (await eda.dmt_EditorControl.getDocumentReadyState(__CLI__.args.pcbUuid)) +
    '）。常见原因：该 PCB 正在另一个编辑器窗口中打开，同一文档不能在两个窗口同时加载；请在其他窗口关闭该 PCB 标签页后重试');
}
const pads = {};
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const ref = st(c, 'Designator');
  if (__CLI__.args.inventory && Object.hasOwn(pads, ref)) throw new Error("PCB 重复位号 " + ref);
  pads[ref] = { lcsc: st(c, 'SupplierId'), x: st(c, 'X'), y: st(c, 'Y'), rotation: st(c, 'Rotation'),
    locked: st(c, 'PrimitiveLock'), layer: st(c, 'Layer'),
    footprintName: st(c, 'Footprint')?.name,
    pads: await readPads(st(c, 'PrimitiveId'), ref) };
}
// CARC 的有向圆心角用度表示。只取扫过的轴向极值，保留原轮廓供机械核对。
const arcBounds = (points, angle, x, y) => {
  const a=points.at(-1);
  if (!a) throw new Error('板框圆弧缺少起点');
  const sweep=angle*Math.PI/180, full=2*Math.PI;
  const dx=x-a.x, dy=y-a.y;
  if (!(Math.abs(sweep)>0 && Math.abs(sweep)<full && Math.hypot(dx,dy)>0))
    throw new Error('板框圆弧端点或圆心角无效');
  const t=0.5/Math.tan(sweep/2);
  const cx=(a.x+x)/2-dy*t, cy=(a.y+y)/2+dx*t;
  const r=Math.hypot(a.x-cx,a.y-cy), start=Math.atan2(a.y-cy,a.x-cx);
  for (const [u,v] of [[1,0],[0,1],[-1,0],[0,-1]]) {
    const delta=(Math.sign(sweep)*(Math.atan2(v,u)-start)+full)%full;
    if (delta<Math.abs(sweep)) points.push({x:cx+u*r,y:cy+v*r});
  }
  points.push({x,y});
};
const outlinePoints = polygon => {
  const src = polygon.getSource();
  if (src[0] === 'R' && src[5] === 0) {
    const [, x, y, w, h] = src;
    return [{x, y}, {x: x + w, y: y - h}];
  }
  if (src[0] === 'CIRCLE') {
    const [, x, y, r] = src;
    return [{x: x - r, y: y - r}, {x: x + r, y: y + r}];
  }
  if (src.some(v => typeof v === 'string' && !['L','CARC'].includes(v))) {
    return polygon.discretize({step: 1});
  }
  const points=[];
  for (let i=0;i<src.length;) {
    if (src[i]==='L') {i++; continue;}
    if (src[i]==='CARC') {
      arcBounds(points,src[i+1],src[i+2],src[i+3]);
      i+=4;
    } else {
      points.push({x:src[i],y:src[i+1]});
      i+=2;
    }
  }
  return points;
};
const contours=[];
let box = null;
for (const pl of await eda.pcb_PrimitivePolyline.getAll()) {
  if (st(pl, 'Layer') !== 11) continue;
  const polygon=st(pl, 'Polygon');
  contours.push(polygon.getSource());
  const points = outlinePoints(polygon);
  if (!points.length) throw new Error('板框没有可用轮廓点');
  for (const {x, y} of points) {
    if (![x, y].every(Number.isFinite)) throw new Error('板框含无效坐标');
    if (box === null) box = [x, y, x, y];
    else box = [Math.min(box[0], x), Math.min(box[1], y), Math.max(box[2], x), Math.max(box[3], y)];
  }
}
const vias = (await eda.pcb_PrimitiveVia.getAll()).map((v) => ({ net: st(v, 'Net') || '', x: st(v, 'X'), y: st(v, 'Y'), d: st(v, 'Diameter'), type: st(v, 'ViaType') }));
// getAllLayers 返回图层枚举。与 pcb_stackup 保持相同的物理顺序，底层 ID 为 2。
const order = (id) => id === 2 ? Number.POSITIVE_INFINITY : id;
const copper = (await eda.pcb_Layer.getAllLayers())
  .filter((l) => l.layerStatus === 1 && ['SIGNAL', 'PLANE'].includes(l.type))
  .map((l) => l.id).sort((a, b) => order(a) - order(b));
const lines = (await eda.pcb_PrimitiveLine.getAll()).filter((l) => copper.includes(st(l, 'Layer'))).map((l) => ({
  id: st(l, 'PrimitiveId'), net: st(l, 'Net') || '', layer: st(l, 'Layer'), x0: st(l, 'StartX'), y0: st(l, 'StartY'), x1: st(l, 'EndX'), y1: st(l, 'EndY'), width: st(l, 'LineWidth') }));
const result = { pads, outline: box, vias, lines, copper };
if (__CLI__.args.inventory) {
  const pours = await eda.pcb_PrimitivePour.getAll();
  result.outlinePaths = contours;
  result.previousPours = pours.map(p => ({
    id: st(p, 'PrimitiveId'), net: st(p, 'Net'), layer: st(p, 'Layer')
  }));
  result.graphics = pours.length
    + (await eda.pcb_PrimitiveArc.getAll()).length + (await eda.pcb_PrimitiveFill.getAll()).length
    + (await eda.pcb_PrimitiveLine.getAll()).length;
}
if (__CLI__.args.readArcLayers) {
  result.arcs = (await eda.pcb_PrimitiveArc.getAll()).map(a => ({ net: st(a, 'Net'), layer: st(a, 'Layer') }));
}
if (__CLI__.args.signalIntegrity) {
  result.physicalStackup = await eda.pcb_Layer.getStackup();
}
if ([__CLI__.args.signalIntegrity, __CLI__.args.critical].includes(true)) {
  result.regions = (await eda.pcb_PrimitiveRegion.getAll()).map(r => ({
    id: st(r, 'PrimitiveId'), layer: st(r, 'Layer'), name: st(r, 'RegionName'),
    rules: st(r, 'RuleType'), path: r.getState_ComplexPolygon().getSource()
  }));
  const owners = new Map((await eda.pcb_PrimitivePour.getAll()).map(p =>
    [st(p, 'PrimitiveId'), { net: st(p, 'Net'), layer: st(p, 'Layer') }]));
  result.fills = [];
  for (const pour of await eda.pcb_PrimitivePoured.getAll()) {
    const owner = owners.get(st(pour, 'PourPrimitiveId'));
    if (!owner) throw new Error('覆铜读回缺少所属图层和网络');
    for (const fill of st(pour, 'PourFills')) {
      result.fills.push({ ...owner, polygon: fill.path.complexPolygon, fill: fill.fill, lineWidth: fill.lineWidth });
    }
  }
  result.arcNets = [...new Set((await eda.pcb_PrimitiveArc.getAll()).map(a => st(a, 'Net')))];
}
return result;
