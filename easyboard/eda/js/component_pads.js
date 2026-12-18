// 焊盘尺寸：矩形 / 椭圆等为 [形状, 宽, 高]；多边形焊盘为 [形状, 点列]（板坐标，已含旋转），取外接框且旋转记 0
const padWH = (s, rot) => {
  if (Array.isArray(s) && Array.isArray(s[1])) {
    const n = s[1].filter((v) => typeof v === 'number'); const xs = n.filter((_, i) => i % 2 === 0); const ys = n.filter((_, i) => i % 2 === 1);
    return { w: +(Math.max(...xs) - Math.min(...xs)).toFixed(3), h: +(Math.max(...ys) - Math.min(...ys)).toFixed(3), rot: 0, poly: true };
  }
  return { w: s[1], h: s[2], rot };
};
// 有网络的通孔使用按网读取的原始铜盘尺寸（10 mil），避免混用 Pad 元组中的毫米和 mil。
const through = new Map();
async function readShape(p) {
  const raw = p.getState_Pad();
  const shape = typeof raw === 'string' ? JSON.parse(raw) : raw;
  if (!Array.isArray(shape)) throw new Error('焊盘缺少外形 ' + p.getState_PrimitiveId());
  const net = st(p, 'Net');
  if (st(p, 'Layer') !== 12) return shape;
  if (Array.isArray(shape[1])) return shape;
  const id = st(p, 'PrimitiveId');
  if (!net) {
    const entered = p.getState_Hole();
    const hole = typeof entered === 'string' ? JSON.parse(entered) : entered;
    if (hole && shape[1] < hole[1]) throw new Error('无网络通孔焊盘宽度小于孔径，请核对封装 ' + id);
    return shape;
  }
  if (!through.has(net)) {
    const items = await eda.pcb_Net.getAllPrimitivesByNet(net);
    through.set(net, new Map(items.filter(t => t.pcbItemPrimitiveType === 'Pad' && t.layerId === 12)
                                   .map(t => [t.globalIndex, t])));
  }
  const item = through.get(net).get(id);
  if (!item) throw new Error('网络 ' + net + ' 缺少通孔焊盘 ' + id);
  const w = Math.max(item.topWidth, item.bottomWidth) * 10;
  const h = Math.max(item.topHeight, item.bottomHeight) * 10;
  if (!(Number.isFinite(w) && w > 0 && Number.isFinite(h) && h > 0)) throw new Error('通孔焊盘缺少铜盘外形 ' + id);
  return [shape[0], w, h];
}
const readPads = async (id, ref) => {
  const pads = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id);
  if (!Array.isArray(pads)) throw new Error(`PCB 器件 ${ref} 未返回焊盘列表`);
  const data = [];
  for (const p of pads) {
    const shape = await readShape(p);
    data.push({ num: String(st(p, 'PadNumber')), x: st(p, 'X'), y: st(p, 'Y'),
             shape: shape[0], ...padWH(shape, st(p, 'Rotation')), net: st(p, 'Net') ?? '', layer: st(p, 'Layer'), tht: st(p, 'Layer') === 12 });
  }
  return data;
};
