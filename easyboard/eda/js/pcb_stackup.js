// 为新 PCB 设置铜层，或读取已有 PCB 的物理铜层顺序。
// args: { pcbUuid, expected?: [...layerIds], configure?: boolean }
const a = __CLI__.args;
const tab = await eda.dmt_EditorControl.openDocument(a.pcbUuid);
if (tab) await eda.dmt_EditorControl.activateDocument(tab);
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tab ?? a.pcbUuid, 20000))) {
  throw new Error(`PCB ${a.pcbUuid} 未加载完成，无法读取铜层`);
}
// 铜层开关由图层管理器维护，与物理材料、厚度使用的叠层表独立。
const order = (id) => id === 2 ? Number.POSITIVE_INFINITY : id;
const read = async () => (await eda.pcb_Layer.getAllLayers())
  .filter((layer) => layer.layerStatus === 1 && ['SIGNAL', 'PLANE'].includes(layer.type))
  .sort((x, y) => order(x.id) - order(y.id))
  .map(({ id, name, type }) => ({ id, name, type }));
let layers = await read();
const matches = () => JSON.stringify(layers.map((layer) => layer.id)) === JSON.stringify(a.expected);
if (a.configure && !matches()) {
  if (!(await eda.pcb_Layer.setTheNumberOfCopperLayers(a.expected.length))) {
    throw new Error(`嘉立创 EDA 未能将新 PCB 设置为 ${a.expected.length} 层`);
  }
  layers = await read();
}
if (a.expected && !matches()) {
  throw new Error(`PCB 铜层为 ${layers.map((layer) => layer.id).join('/')}，规格要求 ${a.expected.join('/')}。请核对所选 PCB 和层数`);
}
if (a.expected && layers.some((layer) => layer.type === 'PLANE')) {
  throw new Error('EasyBoard 通过正片信号层铺参考地。请确认所选 PCB 使用正片铜层');
}
if (a.configure && !(await eda.pcb_Document.save())) throw new Error('新 PCB 铜层设置无法保存');
return { copper: layers.map((layer) => layer.id), layers };
