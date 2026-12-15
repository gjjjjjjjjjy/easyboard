// 可见窗口内打开原生 3D 标签。相机围绕编辑器给出的板中心转动，保留当前取景距离。
const {pcbUuid,view,imagePath} = __CLI__.args;
const editor = eda.dmt_EditorControl;
const tab = await editor.openDocument(pcbUuid);
if (!tab) throw new Error('无法打开指定 PCB');
await editor.activateDocument(tab);
if (!await editor.waitForDocumentReady(tab,60000)) throw new Error('PCB 未加载完成');
const preview = await editor.openPcb3DPreview(tab);
if (!preview) throw new Error('嘉立创未能打开 3D 预览');
await editor.activateDocument(preview);
if (!await editor.waitForDocumentReady(preview,60000)) throw new Error('3D 标签未就绪');
const api = eda.pcb_3DPreview;
const wait = () => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('easyboard-3d-' + preview,250,resolve));
const readCamera = async () => {
  const raw = await api.getCamera();
  if (raw === null) throw new Error('原生 3D 预览未返回相机，请使用有图形界面的客户端');
  // 4.1.126 把姿态包装为 {message: pose}。setCamera 接受直接姿态。
  const pose = Object.hasOwn(raw,'message') ? raw.message : raw;
  if (!(pose?.position && pose.target && pose.up)) throw new Error('原生相机姿态不完整');
  return pose;
};
// 标签就绪和画面就绪是两个时间点。等待引擎产生连续稳定的场景帧。
const deadline = Date.now()+30000;
let engine, previous, stable=0;
while (stable<3) {
  if (Date.now()>deadline) throw new Error('等待 3D 场景渲染超时');
  await wait();
  engine = await api.getEngineInfo();
  stable = engine.fps>0 && engine.ptNum>0 && engine.ptNum===previous ? stable+1 : 0;
  previous=engine.ptNum;
}
const original = await readCamera();
const {position,target} = original;
// 导出时给伸出板边的连接器留白，完成后恢复原取景，重复导出不会累计缩放。
const distance = Math.hypot(position.x-target.x,position.y-target.y,position.z-target.z);
if (!(Number.isFinite(distance) && distance>0)) throw new Error('3D 相机距离无效');
const iso = view==='iso';
const angle = iso ? Math.PI/4 : 0;
const sign = view==='bottom' ? -1 : 1;
const v = {x:0,y:-Math.sin(angle),z:sign*Math.cos(angle)};
const wanted = {x:target.x,y:target.y+distance*v.y,z:target.z+distance*v.z};
try {
  const scale = imagePath ? original.scale * 0.8 : original.scale;
  await api.setCamera({position:wanted,target,up:{x:0,y:Math.cos(angle),z:Math.sin(angle)},isOrth:false,scale});
  await wait();
  const camera = await readCamera();
  const p = camera.position;
  if (!(Math.hypot(p.x-wanted.x,p.y-wanted.y,p.z-wanted.z) <= distance*0.001))
    throw new Error('3D 视角与请求不一致');
  if (!imagePath) return {view,camera,engine};
  const image = await editor.getCurrentRenderedAreaImage(preview);
  if (!(image?.type==='image/png' && image.size>0)) throw new Error('3D 画布未返回 PNG 图像');
  if (!await eda.sys_FileSystem.saveFileToFileSystem(imagePath,image)) throw new Error('3D 图像写入失败');
  return {view,camera,engine,size:image.size};
} finally {
  if (imagePath) await api.setCamera(original);
}
