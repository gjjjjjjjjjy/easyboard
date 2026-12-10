// 布线后加过孔（地缝合 / 散热 / 孤岛补孔）：创建过孔 → 重新铺铜 → 读回各覆铜实际铺出的铜皮轮廓 → （可选）DRC → 保存。
// args: { net, holeMil, diameterMil, vias: [{x, y}], drc: true|false, noPourName, noPourIds: [...], clearNoPour: true|false, noPour: [[[x, y], ...], ...] }
// 铜皮轮廓 complexPolygon 单位为 10 mil，由程序换算；只读回 net 网络的覆铜。
// 去孤岛（design/stitching.py V2）：clearNoPour 先删上次放的禁止覆铜区（按记录的图元 ID noPourIds，或名称 noPourName）；noPour 为要去掉的孤岛轮廓（mil），
// 在顶层各放一块「禁止覆铜」区域（规则类型 7）后再重新铺铜。
const a = __CLI__.args;
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
let created = 0, regions = 0, regionsCleared = 0;
const regionErrors = [], regionIds = [], regionReadback = [];
const known = new Set(a.noPourIds || []);
if (a.clearNoPour) {
  const all = await eda.pcb_PrimitiveRegion.getAll();
  const old = all.filter((r) => known.has(st(r, 'PrimitiveId')) || (a.noPourName && st(r, 'RegionName') === a.noPourName)).map((r) => st(r, 'PrimitiveId'));
  if (old.length) { await eda.pcb_PrimitiveRegion.delete(old); regionsCleared = old.length; }
}
for (const ring of a.noPour || []) {
  try {
    const src = [ring[0][0], ring[0][1], 'L'];
    for (const [x, y] of ring.slice(1)) src.push(x, y);
    src.push(ring[0][0], ring[0][1]);
    const poly = eda.pcb_MathPolygon.createPolygon(src);
    const r = poly && await eda.pcb_PrimitiveRegion.create(1, poly, [7], a.noPourName, 1, false);
    if (r) {
      regions += 1;
      regionIds.push(st(r, 'PrimitiveId'));
      regionReadback.push({ id: st(r, 'PrimitiveId'), name: st(r, 'RegionName'), layer: st(r, 'Layer'), ruleType: st(r, 'RuleType') });
    } else regionErrors.push('创建失败');
  } catch (e) { regionErrors.push(String((e && e.message) || e)); }
}
for (const v of a.vias || []) {
  if (await eda.pcb_PrimitiveVia.create(a.net, v.x, v.y, a.holeMil, a.diameterMil)) created += 1;
}
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
const pours = {};
for (const p of await eda.pcb_PrimitivePour.getAll()) pours[st(p, 'PrimitiveId')] = { net: st(p, 'Net'), layer: st(p, 'Layer') };
const fills = [];
for (const q of await eda.pcb_PrimitivePoured.getAll()) {
  const owner = pours[st(q, 'PourPrimitiveId')] || {};
  if (owner.net !== a.net) continue;
  for (const f of st(q, 'PourFills') || []) fills.push({ layer: owner.layer, polygon: (f.path && f.path.complexPolygon) || [] });
}
let drc = null;
if (a.drc) {
  try {
    const r = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
    if (!Array.isArray(r.groups)) throw new Error("缝合后缺少原生 DRC 分组");
    if (!Array.isArray(r.violations)) throw new Error("缝合后缺少原生 DRC 明细");
    drc = { violationCount: r.violations.length, groups: r.groups.filter((g) => g.count).map((g) => ({ name: g.name, count: g.count })),
            noConnection: r.violations.filter((v) => v.errorType === 'No Connection').length,
            violations: r.violations.slice(0, 20).map((v) => ({ type: v.errorType, rule: v.ruleName, x: v.position && v.position.x, y: v.position && v.position.y, o1: v.obj1Type, o2: v.obj2Type })) };
  } catch (e) { drc = { error: String((e && e.message) || e) }; }
}
const vias = (await eda.pcb_PrimitiveVia.getAll()).map((v) => ({ net: st(v, 'Net') || '', x: st(v, 'X'), y: st(v, 'Y'), d: st(v, 'Diameter') }));
const saved = await eda.pcb_Document.save();
return { created, regions, regionsCleared, regionErrors, regionIds, regionReadback, fills, drc, vias, saved };
