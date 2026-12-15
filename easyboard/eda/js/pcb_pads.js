// 只读：打开 PCB，读回各器件焊盘绝对坐标、板框范围、已有过孔与走线（mil）。args: { pcbUuid }
// 焊盘尺寸：矩形 / 椭圆等为 [形状, 宽, 高]；多边形焊盘为 [形状, 点列]（板坐标，已含旋转），取外接框且旋转记 0
const padWH = (s, rot) => {
  if (Array.isArray(s) && Array.isArray(s[1])) {
    const n = s[1].filter((v) => typeof v === 'number'); const xs = n.filter((_, i) => i % 2 === 0); const ys = n.filter((_, i) => i % 2 === 1);
    return { w: +(Math.max(...xs) - Math.min(...xs)).toFixed(3), h: +(Math.max(...ys) - Math.min(...ys)).toFixed(3), rot: 0, poly: true };
  }
  return { w: s[1], h: s[2], rot: rot || 0 };
};
const arr = (v) => (Array.isArray(v) ? v : typeof v === 'string' && v ? JSON.parse(v) : null);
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
  const list = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(st(c, 'PrimitiveId'));
  pads[ref] = { lcsc: st(c, 'SupplierId'), x: st(c, 'X'), y: st(c, 'Y'), rotation: st(c, 'Rotation'),
    footprintName: st(c, 'Footprint')?.name,
    pads: list.map((q) => { const s = arr(st(q, 'Pad')) || [];
      return { num: String(st(q, 'PadNumber')), x: st(q, 'X'), y: st(q, 'Y'), shape: s[0], ...padWH(s, st(q, 'Rotation')), net: st(q, 'Net') || '', layer: st(q, 'Layer'), tht: st(q, 'Layer') === 12 }; }) };
}
// R 是左上角、宽高、旋转、圆角。仅直线点列本身就是坐标对，曲线由原生 API 解析。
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
  if (src.some(v => typeof v === 'string' && v !== 'L')) {
    return polygon.discretize({step: 1});
  }
  const xy = src.filter(v => v !== 'L');
  if (xy.length % 2) throw new Error('板框直线坐标不成对');
  return Array.from({length: xy.length / 2}, (_, i) => ({x: xy[2*i], y: xy[2*i+1]}));
};
let box = null;
for (const pl of await eda.pcb_PrimitivePolyline.getAll()) {
  if (st(pl, 'Layer') !== 11) continue;
  const points = outlinePoints(st(pl, 'Polygon'));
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
