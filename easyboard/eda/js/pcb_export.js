// 导出下单文件：Gerber（一键导出的默认设置，zip）、BOM（csv，实际为 UTF-16）、坐标文件（csv，UTF-16LE + TAB，mm）、IPC-D-356A 网表。
// 只读导出，不改板子。args: { pcbUuid, name }
const a = __CLI__.args;
const tab = await eda.dmt_EditorControl.openDocument(a.pcbUuid);
if (tab) { try { await eda.dmt_EditorControl.activateDocument(tab); } catch (e) { /* 激活失败时仍按 UUID 等待 */ } }
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tab || a.pcbUuid, 30000))) {
  throw new Error('PCB 文档未能加载；该 PCB 可能正在另一个编辑器窗口中打开，请关闭那个标签页后重试');
}
const b64 = (file) => new Promise((resolve) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(',')[1] || '');
  reader.readAsDataURL(file);
});
const files = {};
const grab = async (key, fn) => {
  try {
    const f = await fn();
    files[key] = f ? { name: f.name, type: f.type, size: f.size, base64: await b64(f) } : { error: '接口返回空' };
  } catch (e) { files[key] = { error: String((e && e.message) || e) }; }
};
await grab('gerber', () => eda.pcb_ManufactureData.getGerberFile(a.name));
await grab('bom', () => eda.pcb_ManufactureData.getBomFile(a.name, 'csv'));
await grab('cpl', () => eda.pcb_ManufactureData.getPickAndPlaceFile(a.name, 'csv', 'mm'));
await grab('ipc', () => eda.pcb_ManufactureData.getIpcD356AFile(a.name));
return { files };
