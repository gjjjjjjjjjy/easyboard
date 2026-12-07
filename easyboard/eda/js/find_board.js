// 在已打开的工程中按名称找到板子，返回其原理图（首页）与 PCB 标识。args: { board }
const sleep = (ms) => new Promise((r) => eda.sys_Timer.setTimeoutTimer('easyboard-' + Math.random(), ms, r));
let proj;
for (let i = 0; i < 20 && !proj; i++) { proj = await eda.dmt_Project.getCurrentProjectInfo(); if (!proj) await sleep(1000); }
if (!proj) throw new Error('未能读取当前工程');
if (!(await eda.dmt_Project.waitForReady(proj.uuid, 60000))) {
  throw new Error(`工程 ${proj.uuid} 未加载完成`);
}
const boards = await eda.dmt_Board.getAllBoardsInfo();
if (!(Array.isArray(boards) && boards.every((x) => x?.name))) {
  throw new Error(`工程 ${proj.uuid} 返回了无效的板子列表`);
}
const b = boards.find((x) => x.name === __CLI__.args.board);
if (!b || !b.schematic || !b.pcb) throw new Error(`工程中没有名为「${__CLI__.args.board}」的完整板子；现有：${boards.map((x) => x.name).join(', ')}`);
const schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
if (!Array.isArray(schematics)) throw new Error(`工程 ${proj.uuid} 未返回原理图列表`);
const sch = schematics.find((s) => s?.uuid === b.schematic.uuid);
if (!sch) throw new Error(`板子「${b.name}」引用的原理图 ${b.schematic.uuid} 不在工程中`);
const page = sch.page?.[0];
if (!(page?.uuid && page.name)) throw new Error(`原理图「${sch.name}」缺少可读取的首页`);
return { projectUuid: proj.uuid, boardName: b.name, schematicUuid: sch.uuid, schematicName: sch.name,
         pageName: page.name, pageUuid: page.uuid, pcbUuid: b.pcb.uuid, boardsBefore: boards.length - 1 };
