// 按图页实查画布包围盒，最后激活首页导出整套网表与 PNG。
const a = __CLI__.args;
const editor = eda.dmt_EditorControl;
const schematic = (await eda.dmt_Schematic.getAllSchematicsInfo())
  .find(s => s.page?.some(p => p.uuid === a.pageUuid));
if (!schematic) throw new Error('原理图缺少目标图页 ' + a.pageUuid);
const pages = schematic.page;
const checks = [];
// 首页最后打开，不依赖列表顺序，也不检查其他板子的图页。
const order = pages.filter(p => p.uuid !== a.pageUuid);
order.push(pages.find(p => p.uuid === a.pageUuid));
for (const page of order) {
  const tab = await editor.openDocument(page.uuid);
  if (!tab) throw new Error('原理图页打开失败 ' + page.name);
  await editor.activateDocument(tab);
  if (!await editor.waitForDocumentReady(tab, 60000))
    throw new Error('原理图页没有就绪 ' + page.name);
  const state = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs: 60000});
  if (!state.ok) throw new Error('画布与源数据未同步 ' + page.name + ' ' + JSON.stringify(state));
  const result = await eda.sch_Document.checkComponentOverlaps();
  if (result.pageUuid !== page.uuid) throw new Error('重叠检查期间活动图页改变 ' + page.name);
  if (!(Number.isInteger(result.checkedCount) && result.checkedCount >= 0 &&
        Array.isArray(result.overlaps) && Array.isArray(result.uncheckedComponents)))
    throw new Error('器件包围盒检查结果不完整 ' + page.name);
  checks.push({name:page.name, ...result});
}
const componentChecks = pages.map(p => checks.find(c => c.pageUuid === p.uuid));
const file = await eda.sch_ManufactureData.getNetlistFile(a.netlistName, 'JLCEDA');
const netlistText = file ? await file.text() : null;
let drc;
try { drc = await eda.sch_Drc.check(true, false, true); } catch (e) { drc = {error:String(e)}; }
const png = await eda.sch_ManufactureData.getPngFile(a.netlistName, {width: a.pngWidth ?? 2400});
if (!png?.size) throw new Error('原理图导出为空');
const written = await eda.sys_FileSystem.saveFileToFileSystem(a.imagePath, png);
if (!written) throw new Error('原理图导出文件未写入 ' + a.imagePath);
const image = {name: png.name, type: png.type, size: png.size};
return {ready:true, consistent:{ok:true, timeout:false}, componentChecks, netlistText, drc, image};
