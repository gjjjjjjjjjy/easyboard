// 原位修改原理图（多页）：按 design/sch_pages.py 算好的动作执行，本脚本不做决定。
// 1 图页：改名（rename）或新建（create）；不删除任何图页。改名接口不生效时沿用图页实际名（nameOf 返回对应关系）。
// 2 逐个已有图页（画布接口）：clear 时删除旧的导线、矩形、文字、电源 / 地符号；删除 delete 中的器件（换页、引用丢失、重复）；
//   move 中的器件就地移动（保留器件对象与唯一 ID，PCB 关联不变；实测数据接口 update 会清空器件引用，所以用画布接口）；保存后关闭标签
//   （留着的画布副本之后被保存会覆盖数据接口写入的内容，实测会丢失整页导线与符号）。
// 3 数据接口：add 中的器件放到规划图页（added 新增 / repaged 换页 / readded 重放 / replaced 换料）。
// args: { projectId, schematicUuid, schematicName, pages: [{ name, uuid, action, from? }],
//         perPage: { [uuid]: { name, clear, move: [{ ref, id, x, y, rotation }], delete: [{ ref, id, reason }] } },
//         add: [{ ref, pageName, x, y, rotation, libraryUuid, name, action }] }
const a = __CLI__.args;
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
const listPages = async () => ((await eda.dmt_Schematic.getAllSchematicsInfo()).find((s) => s.uuid === a.schematicUuid) || {}).page || [];
const pageLog = [];
const uuidOf = {};
const nameOf = {};   // 规划图页名 → 图页实际名（本版本编辑器在 CLI 会话中改名接口返回 false，改名失败时沿用实际名）
const tryRename = async (uuid, name) => {
  let ok = false;
  try { ok = !!(await eda.dmt_Schematic.modifySchematicPageName(uuid, name)); } catch (e) { ok = false; }
  await eda.dmt_Project.waitForReady(a.projectId, 60000);
  const info = await eda.dmt_Schematic.getSchematicPageInfo(uuid);
  return { ok: ok && !!info && info.name === name, actual: (info && info.name) || name };
};
for (const p of a.pages) {
  if (p.action === 'create') {
    const before = new Set((await listPages()).map((x) => x.uuid));
    await eda.dmt_Schematic.createSchematicPage(a.schematicUuid);
    await eda.dmt_Project.waitForReady(a.projectId, 60000);
    const fresh = (await listPages()).find((x) => !before.has(x.uuid));
    if (!fresh) { pageLog.push({ name: p.name, action: 'create', ok: false }); continue; }
    const rn = await tryRename(fresh.uuid, p.name);
    uuidOf[p.name] = fresh.uuid; nameOf[p.name] = rn.actual;
    pageLog.push({ name: p.name, action: 'create', ok: true, renamed: rn.ok, actual: rn.actual, uuid: fresh.uuid });
  } else {
    let actual = p.from || p.name;
    if (p.action === 'rename') {
      const rn = await tryRename(p.uuid, p.name);
      actual = rn.actual;
      pageLog.push({ name: p.name, action: 'rename', from: p.from, ok: true, renamed: rn.ok, actual, uuid: p.uuid });
    }
    uuidOf[p.name] = p.uuid; nameOf[p.name] = actual;
  }
}
await eda.dmt_Project.waitForReady(a.projectId, 60000);
const removed = {};
const placed = [];
const lost = [];
let allClosed = true;
for (const [uuid, act] of Object.entries(a.perPage)) {
  const tab = await eda.dmt_EditorControl.openDocument(uuid);
  if (tab) { try { await eda.dmt_EditorControl.activateDocument(tab); } catch (e) { /* 激活失败时仍按 UUID 等待 */ } }
  await eda.dmt_EditorControl.waitForDocumentReady(tab || uuid, 60000);
  const r = (removed[act.name] = {});
  const del = async (cls, name, ids) => { if (ids.length) await cls.delete(ids); r[name] = ids.length; };
  if (act.clear) {
    await del(eda.sch_PrimitiveWire, 'wires', await eda.sch_PrimitiveWire.getAllPrimitiveId());
    await del(eda.sch_PrimitiveRectangle, 'rectangles', await eda.sch_PrimitiveRectangle.getAllPrimitiveId());
    await del(eda.sch_PrimitiveText, 'texts', await eda.sch_PrimitiveText.getAllPrimitiveId());
    const comps = await eda.sch_PrimitiveComponent.getAll();
    await del(eda.sch_PrimitiveComponent, 'netflags', comps.filter((c) => st(c, 'ComponentType') === 'netflag').map((c) => st(c, 'PrimitiveId')));
  }
  await del(eda.sch_PrimitiveComponent, 'parts', act.delete.map((d) => d.id));
  for (const m of act.move) {
    let ok = false; let err = null;
    try { ok = !!(await eda.sch_PrimitiveComponent.modify(m.id, { x: m.x, y: m.y, rotation: m.rotation || 0 })); } catch (e) { err = String((e && e.message) || e); }
    placed.push(ok ? { ref: m.ref, primitiveId: m.id, pageName: act.name, action: 'moved' } : { ref: m.ref, error: err || 'modify failed', action: 'move' });
  }
  await eda.sch_Document.save();
  // 回读核对（画布接口，须在关闭前）：移动过的器件都还有器件引用
  for (const c of await eda.sch_PrimitiveComponent.getAll()) {
    if (st(c, 'ComponentType') === 'part' && !(st(c, 'Component') || {}).uuid) lost.push(st(c, 'Designator'));
  }
  if (tab) { try { allClosed = !!(await eda.dmt_EditorControl.closeDocument(tab)) && allClosed; } catch (e) { allClosed = false; } }
}
for (const p of a.add) {
  const r = await eda.sch_SourcePrimitiveComponent.add({ projectId: a.projectId, schematicName: a.schematicName, pageName: nameOf[p.pageName] || p.pageName,
    libraryUuid: p.libraryUuid, name: p.name, x: p.x, y: p.y, designator: p.ref, rotation: p.rotation || 0 });
  placed.push(r.ok ? { ref: p.ref, primitiveId: r.value.primitiveId, pageName: nameOf[p.pageName] || p.pageName, action: p.action } : { ref: p.ref, error: r.error, action: p.action });
}
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId: a.projectId, timeoutMs: 60000 });
const pages = (await listPages()).map((x) => ({ name: x.name, uuid: x.uuid }));
return { pageLog, pages, uuidOf, nameOf, removed, placed, lostDevice: lost, closed: allClosed, persisted };
