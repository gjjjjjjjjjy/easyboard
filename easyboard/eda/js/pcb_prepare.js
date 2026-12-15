// PCB 准备：打开 PCB → 从原理图导入 → 所有器件转到 0°（板框在排布后按实际尺寸画） 并读取焊盘相对器件原点的偏移（mil）。
// 另外把一个器件转到 90° 再读回，判断编辑器的旋转方向，排布程序不必假设。
// args: { pcbUuid, schematicUuid? }（已完成 pcb_import 的原位修改只读焊盘）
// 焊盘尺寸：矩形 / 椭圆等为 [形状, 宽, 高]；多边形焊盘为 [形状, 点列]（板坐标，已含旋转），取外接框且旋转记 0
const padWH = (s, rot) => {
  if (Array.isArray(s) && Array.isArray(s[1])) {
    const n = s[1].filter((v) => typeof v === 'number'); const xs = n.filter((_, i) => i % 2 === 0); const ys = n.filter((_, i) => i % 2 === 1);
    return { w: +(Math.max(...xs) - Math.min(...xs)).toFixed(3), h: +(Math.max(...ys) - Math.min(...ys)).toFixed(3), rot: 0, poly: true };
  }
  return { w: s[1], h: s[2], rot: rot || 0 };
};
const a = __CLI__.args;
const log = [];
const arr = (v) => (Array.isArray(v) ? v : typeof v === 'string' && v ? JSON.parse(v) : null); // 焊盘形状等字段可能是数组或 JSON 字符串
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
const tab = await eda.dmt_EditorControl.openDocument(a.pcbUuid);
if (tab) { try { await eda.dmt_EditorControl.activateDocument(tab); } catch (e) { /* 激活失败时仍按 UUID 等待 */ } } // 懒加载标签页须激活后才加载
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tab ?? a.pcbUuid, 60000);
if (!ready) throw new Error(`PCB ${a.pcbUuid} 未加载完成，停止导入原理图。常见原因：该 PCB 正在另一个编辑器窗口中打开；请在其他窗口关闭该 PCB 标签页后重试`);
log.push(['ready', ready]);
if (a.schematicUuid) {
  const imported = await eda.pcb_Document.importChanges(a.schematicUuid, true);
  if (!imported) throw new Error('原理图变更未导入 PCB');
  log.push(['importChanges', imported]);
}

const readPads = async (id, ref) => {
  const pads = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id);
  if (!Array.isArray(pads)) throw new Error(`PCB 器件 ${ref} 未返回焊盘列表`);
  return pads.map((p) => {
    const shape = (arr(st(p, 'Pad')) || []);
    return { num: String(st(p, 'PadNumber')), x: st(p, 'X'), y: st(p, 'Y'),
             shape: shape[0], ...padWH(shape, st(p, 'Rotation')), net: st(p, 'Net') || '', layer: st(p, 'Layer'), tht: st(p, 'Layer') === 12 };
  });
};

const footprints = {};
let probe;
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const id = st(c, 'PrimitiveId');
  const ref = st(c, 'Designator');
  const cx = st(c, 'X'), cy = st(c, 'Y');
  if (st(c, 'Rotation') !== 0) await eda.pcb_PrimitiveComponent.modify(id, { rotation: 0 });
  const pads = (await readPads(id, ref)).map((p) => ({ ...p, dx: +(p.x - cx).toFixed(3), dy: +(p.y - cy).toFixed(3) }));
  footprints[ref] = { primitiveId: id, lcsc: st(c, 'SupplierId'), footprint: st(c, 'Footprint'), layer: st(c, 'Layer'), pads };
  if (!probe && pads.length >= 2 && pads.some((p) => Math.abs(p.dx) + Math.abs(p.dy) > 1)) probe = { ref, id, cx, cy };
}

// 旋转方向：转 90° 后，偏移 (dx, dy) 变为 (-dy, dx) 为逆时针，变为 (dy, -dx) 为顺时针
let rotation = 'unknown';
if (probe) {
  const before = footprints[probe.ref].pads.find((p) => Math.abs(p.dx) + Math.abs(p.dy) > 1);
  await eda.pcb_PrimitiveComponent.modify(probe.id, { rotation: 90 });
  const after = (await readPads(probe.id, probe.ref)).find((p) => p.num === before.num);
  const dx = after.x - probe.cx, dy = after.y - probe.cy;
  if (Math.abs(dx + before.dy) < 1 && Math.abs(dy - before.dx) < 1) rotation = 'ccw';
  else if (Math.abs(dx - before.dy) < 1 && Math.abs(dy + before.dx) < 1) rotation = 'cw';
  await eda.pcb_PrimitiveComponent.modify(probe.id, { rotation: 0 });
  log.push(['rotationProbe', probe.ref, before.num, [before.dx, before.dy], [+dx.toFixed(2), +dy.toFixed(2)], rotation]);
}
return { footprints, rotation, log };
