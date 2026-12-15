// 只替换此 PCB 已登记的工具禁铺区域，原生区域的名称可能不持久化。
const a = __CLI__.args;
const api = eda.pcb_PrimitiveRegion;
const byId = new Map((await api.getAll()).map(r => [r.getState_PrimitiveId(), r]));
const ownsBoundary = (r, item) => r.getState_Layer() === item.layer
  && JSON.stringify(r.getState_RuleType()) === '[7]'
  && JSON.stringify(r.getState_ComplexPolygon().getSource()) === JSON.stringify(item.path);
const old = [];
for (const item of a.previous) {
  const r = byId.get(item.id);
  if (!r) continue;
  if (!ownsBoundary(r, item)) {
    throw new Error('已有禁铺区域被修改，保留并核对 ' + item.id);
  }
  old.push(item.id);
}
const created = [];
const records = [];
try {
  for (const mask of a.masks) {
    const [first, ...rest] = mask.points;
    const polygon = eda.pcb_MathPolygon.createPolygon([...first, 'L', ...rest.flat(), ...first]);
    if (!polygon) throw new Error('无效禁铺轮廓 ' + mask.name);
    const r = await api.create(mask.layer, polygon, [7], mask.name, 1, false);
    if (!r) throw new Error('无法写入禁铺区域 ' + mask.name);
    const id = r.getState_PrimitiveId();
    created.push(id);
    const actual = await api.get(id);
    if (!actual) throw new Error('找不到新建的禁铺区域 ' + mask.name);
    const matched = actual.getState_Layer() === mask.layer && JSON.stringify(actual.getState_RuleType()) === '[7]';
    if (!matched) throw new Error('禁铺规则读回不符 ' + mask.name);
    const path = actual.getState_ComplexPolygon().getSource();
    if (!Array.isArray(path)) throw new Error('禁铺边界格式无效 ' + mask.name);
    if (path.length === 0) throw new Error('禁铺边界无法读回 ' + mask.name);
    records.push({id, layer: mask.layer, name: mask.name, path});
  }
} catch (error) {
  if (created.length) await api.delete(created);
  throw error;
}
if (old.length) {
  await api.delete(old);
  if ((await api.getAll()).some(r => old.includes(r.getState_PrimitiveId())))
    throw new Error('旧工具禁铺区未能移除');
}
const fills = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
const drc = await eda.pcb_Drc.check(true, false, true);
if (!Array.isArray(drc)) throw new Error('局部禁铺后缺原生 DRC');
const saved = await eda.pcb_Document.save();
if (!saved) throw new Error('局部禁铺未保存');
const byPour = new Map(fills.map(f => [f.pourPrimitiveId, f.pourFills.length]));
const updated = a.fills.map(p => {
  if (!byPour.has(p.id)) throw new Error('重铺后缺少铜皮读回 ' + p.id);
  return { ...p, fillCount: byPour.get(p.id) };
});
return { records, saved, drc, fills: updated };
