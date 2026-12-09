// 原理图原位修改后，把变更导入 PCB（强制模式，不弹窗）。器件位置保留；局部网络的自动命名随原理图同步。
// args: { pcbUuid, schematicUuid }
const a = __CLI__.args;
const tab = await eda.dmt_EditorControl.openDocument(a.pcbUuid);
if (tab) { try { await eda.dmt_EditorControl.activateDocument(tab); } catch (e) { /* 激活失败时仍按 UUID 等待 */ } }
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tab || a.pcbUuid, 20000))) {
  throw new Error('PCB 文档未能加载（状态 ' + (await eda.dmt_EditorControl.getDocumentReadyState(a.pcbUuid)) +
    '）。常见原因：该 PCB 正在另一个编辑器窗口中打开；请在其他窗口关闭该 PCB 标签页后重试');
}
const imported = await eda.pcb_Document.importChanges(a.schematicUuid, true);
const components = (await eda.pcb_PrimitiveComponent.getAll()).map((c) => ({
  ref: c.getState_Designator(), id: c.getState_PrimitiveId(), lcsc: c.getState_SupplierId() ?? null,
}));
return { imported, components };
