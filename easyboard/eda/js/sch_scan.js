// 只读：列出原理图的全部图页，以及每页上的器件（位号、图元 ID、器件引用是否完好、立创编号），供原位修改决定图页对应与器件处理。
// args: { schematicUuid }
const a = __CLI__.args;
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
const sch = (await eda.dmt_Schematic.getAllSchematicsInfo()).find((s) => s.uuid === a.schematicUuid);
if (!sch) throw new Error('找不到原理图 ' + a.schematicUuid);
const pages = [];
for (const pg of sch.page || []) {
  const tab = await eda.dmt_EditorControl.openDocument(pg.uuid);
  if (tab) { try { await eda.dmt_EditorControl.activateDocument(tab); } catch (e) { /* 激活失败时仍按 UUID 等待 */ } } // 懒加载标签页须激活后才加载
  await eda.dmt_EditorControl.waitForDocumentReady(tab || pg.uuid, 60000);
  const comps = await eda.sch_PrimitiveComponent.getAll();
  const parts = comps.filter((c) => st(c, 'ComponentType') === 'part')
    .map((c) => ({ ref: st(c, 'Designator'), id: st(c, 'PrimitiveId'), broken: !(st(c, 'Component') || {}).uuid,
                   lcsc: st(c, 'SupplierId') || null }));   // 立创编号：与规格不同说明换了料，删除后按新料号重放
  pages.push({ name: pg.name, uuid: pg.uuid, parts });
  // 只读也关闭标签：留着的画布副本之后若被保存，会覆盖数据接口写入的内容
  if (tab) { try { await eda.dmt_EditorControl.closeDocument(tab); } catch (e) { /* 已关闭 */ } }
}
return { pages };
