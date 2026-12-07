// 丝印位号：把每个器件的位号（Designator 属性图元）移到规划位置，居中对齐，字高 / 线宽按工艺（见 design/silk.py），然后读回、保存。
// args: { items: [{ ref, x, y, rotation, fontSize, lineWidth, visible }] }（编辑器坐标，mil）
const a = __CLI__.args;
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
const byRef = {};
for (const c of await eda.pcb_PrimitiveComponent.getAll()) byRef[st(c, 'Designator')] = st(c, 'PrimitiveId');
const done = [], missing = [], errors = [];
let sample = null;   // 修改前第一个位号的原始状态（核对字号单位与默认样式）
for (const it of a.items || []) {
  const id = byRef[it.ref];
  if (!id) { missing.push(it.ref); continue; }
  const attrs = await eda.pcb_PrimitiveAttribute.getAll(id);
  const d = (attrs || []).find((x) => String(st(x, 'Key') || '').toLowerCase() === 'designator');
  if (!d) { missing.push(it.ref); continue; }
  if (!sample) {
    sample = { ref: it.ref, x: st(d, 'X'), y: st(d, 'Y'), fontSize: st(d, 'FontSize'), lineWidth: st(d, 'LineWidth'), rotation: st(d, 'Rotation'),
               alignMode: st(d, 'AlignMode'), layer: st(d, 'Layer'), valueVisible: st(d, 'ValueVisible'), keyVisible: st(d, 'KeyVisible') };
  }
  try {
    const r = await eda.pcb_PrimitiveAttribute.modify(st(d, 'PrimitiveId'), {
      x: it.x, y: it.y, rotation: it.rotation || 0, fontSize: it.fontSize, lineWidth: it.lineWidth, alignMode: 5,
      valueVisible: !!it.visible, keyVisible: false });
    if (!r) { errors.push(`${it.ref}: 修改未返回结果`); continue; }
    done.push({ ref: it.ref, x: st(r, 'X'), y: st(r, 'Y'), rotation: st(r, 'Rotation'), fontSize: st(r, 'FontSize'),
                lineWidth: st(r, 'LineWidth'), visible: st(r, 'ValueVisible') });
  } catch (e) { errors.push(`${it.ref}: ${String((e && e.message) || e)}`); }
}
const saved = await eda.pcb_Document.save();
return { done, missing, errors, sample, saved };
