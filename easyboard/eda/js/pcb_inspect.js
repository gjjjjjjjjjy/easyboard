// 只读：打开指定 PCB，统计器件、走线（按层）、过孔（按网络）、覆铜与实际铺出的铜皮块数、区域（禁止区）列表，并做一次 DRC。args: { pcbUuid }
const a = __CLI__.args;
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
const tab = await eda.dmt_EditorControl.openDocument(a.pcbUuid);
if (tab) { try { await eda.dmt_EditorControl.activateDocument(tab); } catch (e) { /* 激活失败时仍按 UUID 等待 */ } }
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tab || a.pcbUuid, 20000))) {
  return { ready: false, state: await eda.dmt_EditorControl.getDocumentReadyState(a.pcbUuid),
           hint: '该 PCB 可能正在另一个编辑器窗口中打开，请先关闭那个标签页' };
}
const count = (arr, key) => arr.reduce((m, x) => { const k = key(x); m[k] = (m[k] || 0) + 1; return m; }, {});
// 与 design/stackup.py 的物理次序一致：顶层 1、内层从 15 起、底层 2。
const enabled = (await eda.pcb_Layer.getAllLayers())
  .filter(l => l.layerStatus === 1 && ['SIGNAL','PLANE'].includes(l.type));
const planes = enabled.filter(l => l.type === 'PLANE').map(l => ({id:l.id, name:l.name}));
const ids = enabled.map(l => l.id);
if (![1,2].every(id => ids.includes(id))) throw new Error('启用的铜层中缺少顶层或底层');
const copperLayerIds = [1, ...ids.filter(id => id !== 1 && id !== 2).sort((a,b) => a-b), 2];
const names = new Map(copperLayerIds.map((id,i) => [id, `L${i+1}`]));
const lines = await eda.pcb_PrimitiveLine.getAll();
const arcs = await eda.pcb_PrimitiveArc.getAll();
const byLayer = items => Object.fromEntries(copperLayerIds.map(id => [names.get(id), items.filter(o => st(o,'Layer') === id).length]));
const vias = await eda.pcb_PrimitiveVia.getAll();
const pourOf = {};
for (const p of await eda.pcb_PrimitivePour.getAll()) pourOf[st(p, 'PrimitiveId')] = `${st(p, 'Net')}/${names.get(st(p, 'Layer'))}`;
const fills = {};
for (const q of await eda.pcb_PrimitivePoured.getAll()) {
  const key = pourOf[q.getState_PourPrimitiveId()];
  if (!key) throw new Error('覆铜缺少所属边框');
  fills[key] = (fills[key] ?? 0) + q.getState_PourFills().length;
}
// 区域（禁止区 / 约束区）：列出 ID、名称、层、规则类型，便于核对本程序放的「去孤岛禁止覆铜区」
const regions = (await eda.pcb_PrimitiveRegion.getAll()).map((r) => ({ id: st(r, 'PrimitiveId'), name: st(r, 'RegionName'), layer: st(r, 'Layer'), ruleType: st(r, 'RuleType') }));
let drc;
try {
  const r = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
  if (!(Number.isInteger(r.totalCount) && r.totalCount>=0 && Array.isArray(r.groups)))
    throw new Error('原生 DRC 未返回错误数或分组');
  drc = { errors: r.totalCount, groups: r.groups.filter((g) => g.count).map((g) => `${g.name}:${g.count}`) };
} catch (e) { drc = { error: String((e && e.message) || e) }; }
return { ready: true, components: (await eda.pcb_PrimitiveComponent.getAll()).length,
         copperLayerIds, planes, tracksByLayer: byLayer(lines), arcsByLayer: byLayer(arcs),
         viasByNet: count(vias, (v) => st(v, 'Net') || '无网络'), pours: Object.keys(pourOf).map((k) => pourOf[k]), pourFills: fills, regions, drc };
