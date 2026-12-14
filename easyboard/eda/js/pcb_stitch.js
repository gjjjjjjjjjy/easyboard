// 布线后加过孔（地缝合 / 散热 / 孤岛补孔）：创建过孔 → 重新铺铜 → 读回各覆铜实际铺出的铜皮轮廓 → （可选）DRC → 保存。
// args: { net, holeMil, diameterMil, vias: [{x, y}], drc: true|false, noPourName, noPourIds: [...], clearNoPour: true|false, noPour: [[[x, y], ...], ...] }
// 铜皮轮廓 complexPolygon 单位为 10 mil，由程序换算；只读回 net 网络的覆铜。
// 去孤岛（design/stitching.py V2）：clearNoPour 先删上次放的禁止覆铜区（按记录的图元 ID noPourIds，核对图层与规则）；noPour 为要去掉的孤岛轮廓（mil），
// 在顶层各放一块「禁止覆铜」区域（规则类型 7）后再重新铺铜。
const a = __CLI__.args;
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
let created = 0, regions = 0, regionsCleared = 0;
const regionErrors = [], regionIds = [], regionReadback = [];
if (a.clearNoPour) {
  const known = new Set(a.noPourIds);
  const all = await eda.pcb_PrimitiveRegion.getAll();
  const old = all.filter((r) => known.has(st(r, 'PrimitiveId')) && st(r, 'Layer') === 1 && JSON.stringify(st(r, 'RuleType')) === '[7]').map((r) => st(r, 'PrimitiveId'));
  if (old.length) { await eda.pcb_PrimitiveRegion.delete(old); regionsCleared = old.length; }
  const pending = (await eda.pcb_PrimitiveRegion.getAll()).filter(p => known.has(st(p, 'PrimitiveId')));
  if (pending.length) throw new Error('旧孤岛区已改规则或删除失败，请核对 ' + pending.map(p => st(p, 'PrimitiveId')).join(','));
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
    const tree = await eda.pcb_Drc.check(true, false, true);
    if (!Array.isArray(tree)) throw new Error("缝合后缺少原生 DRC 分组树");
    const violations = [], groups = [];
    function visit(n) {
      if (typeof n.errorType === 'string') {
        const data = n.explanation?.errData;
        if (!data?.errorType) throw new Error("缝合后 DRC 明细缺少错误类型");
        violations.push({ type: data.errorType, rule: n.ruleName, net: n.net,
                          x: n.pos?.x * 10, y: n.pos?.y * 10, o1: n.obj1?.typeName, o2: n.obj2?.typeName,
                          object1: n.obj1?.suffix, object2: n.obj2?.suffix });
        return;
      }
      if (!Array.isArray(n.list)) throw new Error("缝合后 DRC 分组缺少明细");
      n.list.forEach(visit);
    }
    for (const group of tree) {
      const start = violations.length;
      visit(group);
      const count = violations.length - start;
      if (count === 0 && group.count > 0) throw new Error("缝合后 DRC 分组报告错误但未返回明细");
      if (count) groups.push({name: group.name, count});
    }
    drc = { violationCount: violations.length, groups, violations,
            noConnection: violations.filter(v => v.type === 'No Connection').length };
  } catch (e) { drc = { error: String((e && e.message) || e) }; }
}
const vias = (await eda.pcb_PrimitiveVia.getAll()).map((v) => ({ net: st(v, 'Net') || '', x: st(v, 'X'), y: st(v, 'Y'), d: st(v, 'Diameter') }));
const saved = await eda.pcb_Document.save();
return { created, regions, regionsCleared, regionErrors, regionIds, regionReadback, fills, drc, vias, saved };
