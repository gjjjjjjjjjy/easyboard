// 原位修改原理图（多页）：按 design/sch_pages.py 算好的动作执行，本脚本不做决定。
// 1 图页：改名（rename）或新建（create）；不删除任何图页。改名接口不生效时沿用图页实际名（nameOf 返回对应关系）。
// 2 逐个已有图页（画布接口）：clear 时删除旧导线、矩形、文字和电源 / 地符号，按图元 ID 清理旧器件。
//   move 中的器件就地移动（保留器件对象与唯一 ID，PCB 关联不变；实测数据接口 update 会清空器件引用，所以用画布接口）；保存后关闭标签
//   关闭画布并等待落盘后交给源数据接口，避免画布保存覆盖之后的源数据写入。
// 3 数据接口：add 中的器件放到规划图页（added 新增 / repaged 换页 / readded 重放 / replaced 换料）。
// args: { projectId, schematicUuid, schematicName, pages: [{ name, uuid, action, from? }],
//         perPage: { [uuid]: { name, clear, move: [{ ref, id, x, y, rotation }], delete: [{ ref, id, reason }] } },
//         add: [{ ref, pageName, x, y, rotation, libraryUuid, name, lcsc, action }] }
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
const writeErrors = [];
const openPage = async (uuid) => {
  const tab = await eda.dmt_EditorControl.openDocument(uuid);
  if (!tab) throw new Error('无法打开图页 ' + uuid);
  await eda.dmt_EditorControl.activateDocument(tab);
  if (!(await eda.dmt_EditorControl.waitForDocumentReady(tab, 60000))) {
    throw new Error('图页未加载完成 ' + uuid);
  }
  return tab;
};
const closePage = async (tab, name) => {
  if (!(await eda.dmt_EditorControl.closeDocument(tab))) {
    writeErrors.push({ pageName: name, error: '画布未关闭' });
    return false;
  }
  return true;
};
const waitPersist = () => eda.sch_SourceDocument.waitForPersistReady({ projectId: a.projectId, timeoutMs: 60000 });
let allClosed = true;
for (const [uuid, act] of Object.entries(a.perPage)) {
  const tab = await openPage(uuid);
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
    const moved = await eda.sch_PrimitiveComponent.modify(m.id, { x: m.x, y: m.y, rotation: m.rotation ?? 0 });
    const result = moved ? { ref: m.ref, primitiveId: m.id, pageName: act.name, action: 'moved' }
                         : { ref: m.ref, error: '器件移动失败', action: 'move' };
    placed.push(result);
  }
  if ([act.move.length, ...Object.values(r)].some(Boolean) && !(await eda.sch_Document.save())) {
    writeErrors.push({ pageName: act.name, error: '画布保存失败' });
  }
  const current = await eda.sch_PrimitiveComponent.getAll();
  const byId = new Map(current.map((c) => [st(c, 'PrimitiveId'), c]));
  for (const d of act.delete) {
    if (byId.has(d.id)) {
      writeErrors.push({ ref: d.ref, id: d.id, pageName: act.name, error: '旧器件删除后仍可读回' });
      r.parts -= 1;
    }
  }
  for (const c of current) {
    if (st(c, 'ComponentType') === 'part' && !st(c, 'Component')?.uuid) lost.push(st(c, 'Designator'));
  }
  allClosed = (await closePage(tab, act.name)) && allClosed;
}
let persisted = await waitPersist();
// 原厂 Source API 按名称寻页。关闭画布并落盘之后再按原 UUID 读工程目录，
 // 早先 modifySchematicPageName 的即时回显可能在持久化时变化。
if (persisted.ok) {
  const actualPages = await listPages();
  for (const [planned, uuid] of Object.entries(uuidOf)) {
    const page = actualPages.find(pg => pg.uuid === uuid);
    if (!page || actualPages.filter(pg => pg.name === page.name).length !== 1) {
      throw new Error('图页 UUID 缺失或实际图页名不唯一：' + uuid);
    }
    nameOf[planned] = page.name;
  }
}
const written = new Map();
if (persisted.ok && writeErrors.length === 0 && lost.length === 0 && !placed.some((q) => 'error' in q)) {
  for (const p of a.add) {
    const name = nameOf[p.pageName];
    const r = await eda.sch_SourcePrimitiveComponent.add({ projectId: a.projectId, schematicName: a.schematicName, pageName: name,
      libraryUuid: p.libraryUuid, name: p.name, x: p.x, y: p.y, designator: p.ref, rotation: p.rotation ?? 0 });
    if (!r.ok) {
      placed.push({ ref: p.ref, error: r.error, action: p.action });
      break;
    }
    placed.push({ ref: p.ref, primitiveId: r.value.primitiveId, designator: r.value.designator, pageName: name, action: p.action });
    persisted = await waitPersist();
    if (!persisted.ok) break;
    const uuid = uuidOf[p.pageName];
    if (!written.has(uuid)) written.set(uuid, []);
    written.get(uuid).push({ ref: p.ref, lcsc: p.lcsc, id: r.value.primitiveId, pageName: name });
  }
}

// Source 写入返回成功只表示改动入队。重开目标页确认新件及其料号实际可读，再交给后续画线。
if (persisted.ok) {
  for (const [uuid, parts] of written) {
    const tab = await openPage(uuid);
    const current = await eda.sch_PrimitiveComponent.getAll();
    const byId = new Map(current.map((c) => [st(c, 'PrimitiveId'), c]));
    for (const expected of parts) {
      const c = byId.get(expected.id);
      const matches = c && st(c, 'Designator') === expected.ref && st(c, 'SupplierId') === expected.lcsc;
      if (!matches) {
        writeErrors.push({ ...expected, error: '新器件未按指定位号和料号读回' });
      }
    }
    allClosed = (await closePage(tab, parts[0].pageName)) && allClosed;
  }
}
const pages = (await listPages()).map((x) => ({ name: x.name, uuid: x.uuid }));
return { pageLog, pages, uuidOf, nameOf, removed, placed, lostDevice: lost, writeErrors, closed: allClosed, persisted };
