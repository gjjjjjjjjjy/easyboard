// 原位重新排布前清理 PCB：删除走线、圆弧、过孔、覆铜、泪滴（顶 / 底层带网络的实心填充）、去孤岛的禁止覆铜区和板框，清理范围内包含人工绘制的对象；器件保留（对象与位号不变）。
// 泪滴不删会随每次重排累加，且带着上次网表的本地网络名（如 $1N1142），同一网络也报间距（2026-12-07 实测）。
// args: { pcbUuid, noPourName, noPourIds }
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
const tab = await eda.dmt_EditorControl.openDocument(__CLI__.args.pcbUuid);
if (tab) { try { await eda.dmt_EditorControl.activateDocument(tab); } catch (e) { /* 激活失败时仍按 UUID 等待 */ } }
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tab || __CLI__.args.pcbUuid, 20000))) {
  throw new Error('PCB 文档未能加载（状态 ' + (await eda.dmt_EditorControl.getDocumentReadyState(__CLI__.args.pcbUuid)) +
    '）。常见原因：该 PCB 正在另一个编辑器窗口中打开；请在其他窗口关闭该 PCB 标签页后重试');
}
const removed = {};
const del = async (name, cls, filter) => {
  const ids = (await cls.getAll()).filter(filter || (() => true)).map((p) => st(p, 'PrimitiveId'));
  if (ids.length) await cls.delete(ids);
  removed[name] = ids.length;
};
await del('pours', eda.pcb_PrimitivePour);
await del('lines', eda.pcb_PrimitiveLine);
await del('arcs', eda.pcb_PrimitiveArc);
await del('vias', eda.pcb_PrimitiveVia);
await del('teardrops', eda.pcb_PrimitiveFill, (p) => [1, 2].includes(st(p, 'Layer')) && !!st(p, 'Net'));
await del('boardOutline', eda.pcb_PrimitivePolyline, (p) => st(p, 'Layer') === 11);
// 去孤岛的禁止覆铜区：按同板创建记录和实际规则识别，用户自己画的区域不动
const known = new Set(__CLI__.args.noPourIds);
await del('noPourRegions', eda.pcb_PrimitiveRegion,
  (p) => known.has(st(p, 'PrimitiveId')) && st(p, 'Layer') === 1 && JSON.stringify(st(p, 'RuleType')) === '[7]');
const pending = (await eda.pcb_PrimitiveRegion.getAll()).filter(p => known.has(st(p, 'PrimitiveId')));
if (pending.length) throw new Error('旧孤岛区已改规则或删除失败，请核对 ' + pending.map(p => st(p, 'PrimitiveId')).join(','));
return { removed, components: (await eda.pcb_PrimitiveComponent.getAll()).length };
