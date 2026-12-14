// 只读：读每种封装的源码（3.0 格式），取出槽孔 / 定位孔（FILL，layerId = 12）的路径和封装内焊盘坐标，供 design/slots.py 换算到板坐标。
// 槽孔不是焊盘，读焊盘的接口读不到；封装内部的槽孔是嵌在封装里的子图元，全局 getAll() 也不一定有。同一封装只读一次。
// args: { pcbUuid }
const a = __CLI__.args;
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
const tab = await eda.dmt_EditorControl.openDocument(a.pcbUuid);
if (tab) { try { await eda.dmt_EditorControl.activateDocument(tab); } catch (e) { /* 激活失败时仍按 UUID 等待 */ } }
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tab || a.pcbUuid, 30000))) {
  throw new Error('PCB 文档未能加载；该 PCB 可能正在另一个编辑器窗口中打开，请关闭那个标签页后重试');
}
const comps = {};
const layers = {};
const footprints = {};
const errors = [];
for (const c of (await eda.pcb_PrimitiveComponent.getAll()) || []) {
  const ref = st(c, 'Designator');
  const fp = st(c, 'Footprint') || {};
  if (!ref || !fp.uuid) continue;
  comps[ref] = fp.uuid;
  layers[ref] = st(c, 'Layer');
  if (footprints[fp.uuid]) continue;
  footprints[fp.uuid] = { slots: [], pads: {}, shapes: [], silk: [] };
  let src = null;
  try { src = await eda.lib_Footprint.getDocumentSource(fp.uuid, fp.libraryUuid); } catch (e) { errors.push(`${ref}: ${String((e && e.message) || e)}`); }
  if (!src) continue;
  const pads = {};
  for (const line of src.split('\n')) {
    const cut = line.indexOf('||');
    if (cut < 0) continue;
    let head; let body;
    try { head = JSON.parse(line.slice(0, cut)); } catch (e) { continue; }
    if (!['FILL','POLY','PAD'].includes(head.type)) continue;
    try { body = JSON.parse(line.slice(cut + 2).replace(/\|\s*$/, '')); } catch (e) { continue; }
    // 封装零度原图的丝印图形。位号和属性是 ATTR/TEXT，独立排版。
    if (body.layerId === 3 && ['FILL','POLY'].includes(head.type)) {
      footprints[fp.uuid].silk.push({path: body.path, width: head.type === 'POLY' ? body.width : 0});
    }
    if (body.layerId === 48 && ['FILL','POLY'].includes(head.type)) footprints[fp.uuid].shapes.push(body.path);
    if (head.type === 'FILL' && body.layerId === 12) footprints[fp.uuid].slots.push(body.path);
    if (head.type === 'PAD' && body.num != null) pads[String(body.num)] = [body.centerX, body.centerY];
  }
  if (footprints[fp.uuid].slots.length) footprints[fp.uuid].pads = pads;   // 没有槽孔的封装不回传焊盘，减小输出
}
return { comps, layers, footprints, errors };
