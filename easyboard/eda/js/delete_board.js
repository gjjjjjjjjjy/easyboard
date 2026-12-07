// 删除工程里的一块板子（须用户同意）：先删板子，再按 UUID 删掉只属于这块板的原理图与 PCB（deleteBoard 不一定连带删除文档），
// 然后回读核对。不碰别的板子与文档。args: { boardName }
const a = __CLI__.args;
const sleep = (ms) => new Promise((r) => eda.sys_Timer.setTimeoutTimer('easyboard-' + Math.random(), ms, r));
let proj;
for (let i = 0; i < 20 && !proj; i++) { proj = await eda.dmt_Project.getCurrentProjectInfo(); if (!proj) await sleep(1000); }   // 会话刚打开时工程可能还没加载
if (!proj) throw new Error('未能读取当前工程');
await eda.dmt_Project.waitForReady(proj.uuid, 60000);
const before = await eda.dmt_Board.getAllBoardsInfo();
const b = (before || []).find((x) => x.name === a.boardName);
if (!b) throw new Error(`工程中没有名为「${a.boardName}」的板子；现有：${(before || []).map((x) => x.name).join(', ')}`);
const sch = b.schematic && b.schematic.uuid, pcb = b.pcb && b.pcb.uuid;
// 只删这块板独有的文档：别的板子也引用的不删
const shared = (u, key) => !!u && before.some((x) => x.name !== a.boardName && x[key] && x[key].uuid === u);
const result = { board: a.boardName, schematicUuid: sch || null, pcbUuid: pcb || null };
result.boardDeleted = await eda.dmt_Board.deleteBoard(a.boardName);
await eda.dmt_Project.waitForReady(proj.uuid, 60000);
await sleep(500);
if (sch && !shared(sch, 'schematic') && (await eda.dmt_Schematic.getAllSchematicsInfo()).some((s) => s.uuid === sch)) {
  result.schematicDeleted = await eda.dmt_Schematic.deleteSchematic(sch);
}
if (pcb && !shared(pcb, 'pcb') && (await eda.dmt_Pcb.getAllPcbsInfo()).some((p) => p.uuid === pcb)) {
  result.pcbDeleted = await eda.dmt_Pcb.deletePcb(pcb);
}
await eda.dmt_Project.waitForReady(proj.uuid, 60000);
await sleep(500);
const after = await eda.dmt_Board.getAllBoardsInfo();
result.boardsAfter = (after || []).map((x) => x.name);
result.schematicLeft = !!sch && (await eda.dmt_Schematic.getAllSchematicsInfo()).some((s) => s.uuid === sch);
result.pcbLeft = !!pcb && (await eda.dmt_Pcb.getAllPcbsInfo()).some((p) => p.uuid === pcb);
result.ok = !result.boardsAfter.includes(a.boardName) && !result.schematicLeft && !result.pcbLeft;
return result;
