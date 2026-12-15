// 写入排布结果：逐个器件设置坐标与旋转，按排布得到的尺寸画板框，再读回焊盘绝对坐标，运行 PCB DRC 并保存。
// args: { placements: [{ primitiveId, ref, x, y, rotation }], boardMil?: [w, h]（给出时画板框） }
// 焊盘尺寸：矩形 / 椭圆等为 [形状, 宽, 高]；多边形焊盘为 [形状, 点列]（板坐标，已含旋转），取外接框且旋转记 0
const padWH = (s, rot) => {
  if (Array.isArray(s) && Array.isArray(s[1])) {
    const n = s[1].filter((v) => typeof v === 'number'); const xs = n.filter((_, i) => i % 2 === 0); const ys = n.filter((_, i) => i % 2 === 1);
    return { w: +(Math.max(...xs) - Math.min(...xs)).toFixed(3), h: +(Math.max(...ys) - Math.min(...ys)).toFixed(3), rot: 0, poly: true };
  }
  return { w: s[1], h: s[2], rot: rot || 0 };
};
const a = __CLI__.args;
const arr = (v) => (Array.isArray(v) ? v : typeof v === 'string' && v ? JSON.parse(v) : null); // 焊盘形状等字段可能是数组或 JSON 字符串
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
const applied = [];
for (const p of a.placements) {
  try {
    await eda.pcb_PrimitiveComponent.modify(p.primitiveId, { x: p.x, y: p.y, rotation: p.rotation });
    applied.push({ ref: p.ref, ok: true });
  } catch (e) {
    applied.push({ ref: p.ref, ok: false, error: String((e && e.message) || e) });
  }
}
let outline = null;
if (a.boardMil) {
  const [w, h] = a.boardMil;
  const poly = eda.pcb_MathPolygon.createPolygon([0, 0, 'L', w, 0, w, h, 0, h, 0, 0]);
  const pl = await eda.pcb_PrimitivePolyline.create('', 11, poly, 10, false); // 11 = BOARD_OUTLINE
  outline = pl && pl.getState_PrimitiveId();
}
const pads = {};
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const ref = st(c, 'Designator');
  const list = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(st(c, 'PrimitiveId'));
  if (!Array.isArray(list)) throw new Error(`PCB 器件 ${ref} 未返回焊盘列表`);
  pads[ref] = {
    footprintName: st(c, 'Footprint')?.name,
    x: st(c, 'X'), y: st(c, 'Y'), rotation: st(c, 'Rotation'),
    pads: list.map((q) => { const s = (arr(st(q, 'Pad')) || []);
      return { num: String(st(q, 'PadNumber')), x: st(q, 'X'), y: st(q, 'Y'), shape: s[0], ...padWH(s, st(q, 'Rotation')), net: st(q, 'Net') || '', layer: st(q, 'Layer'), tht: st(q, 'Layer') === 12 }; }),
  };
}
// DRC 接口出错或返回异常时仍先保存排布结果，再报错
let drc, drcError = null;
try { drc = await eda.pcb_Drc.check(true, false, true); } catch (e) { drcError = String((e && e.message) || e); }
if (!drcError && !Array.isArray(drc)) drcError = 'PCB 排布后的 DRC 未返回检查结果';
const saved = await eda.pcb_Document.save();
if (drcError) throw new Error(`${drcError}（排布结果已保存：${saved}）`);
return { applied, outline, pads, drc, saved };
