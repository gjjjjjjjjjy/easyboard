// 打开图页并等画布与源数据一致，导出 JLCEDA 网表与原理图 PNG（多页时为 zip），运行原理图 DRC（返回明细）。
// args: { pageUuid, netlistName, pngWidth? }
const a = __CLI__.args;
const tab = await eda.dmt_EditorControl.openDocument(a.pageUuid);
if (tab) { try { await eda.dmt_EditorControl.activateDocument(tab); } catch (e) { /* 激活失败时仍按 UUID 等待 */ } } // 懒加载标签页须激活后才加载
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tab || a.pageUuid, 60000);
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
const file = await eda.sch_ManufactureData.getNetlistFile(a.netlistName || 'netlist', 'JLCEDA');
const netlistText = file ? await file.text() : null;
let drc;
try { drc = await eda.sch_Drc.check(true, false, true); } catch (e) { drc = { error: String((e && e.message) || e) }; }
// 原图直接写入本次运行的私有临时文件，CLI 回应只承载元数据。
const png = await eda.sch_ManufactureData.getPngFile(a.netlistName ?? 'schematic', {width: a.pngWidth ?? 2400});
if (!png || !png.size) throw new Error('原理图导出为空');
const written = await eda.sys_FileSystem.saveFileToFileSystem(a.imagePath, png);
if (!written) throw new Error('原理图导出文件未写入 ' + a.imagePath);
const image = {name: png.name, type: png.type, size: png.size};
return { ready, consistent: { ok: consistent.ok, timeout: consistent.timeout }, netlistText, drc, image };
