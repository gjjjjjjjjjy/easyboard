// 按排布结果准备图页：数量不够就新建，再依次改名（分页模式下每个功能块一页）。
// 实测 4.1.126 在 CLI 会话中改名接口返回 false、名字不变；调用方按返回的实际图页名继续。
// args: { projectId, schematicUuid, names: ["MCU 最小系统", ...] }
const a = __CLI__.args;
const log = [];
const pages = async () => ((await eda.dmt_Schematic.getAllSchematicsInfo()).find((s) => s.uuid === a.schematicUuid) || {}).page || [];
let cur = await pages();
while (cur.length < a.names.length) {
  log.push(['createSchematicPage', await eda.dmt_Schematic.createSchematicPage(a.schematicUuid)]);
  await eda.dmt_Project.waitForReady(a.projectId, 60000);
  cur = await pages();
}
for (let i = 0; i < a.names.length; i++) {
  if (cur[i].name !== a.names[i]) {
    log.push(['rename', cur[i].name, a.names[i], await eda.dmt_Schematic.modifySchematicPageName(cur[i].uuid, a.names[i])]);
  }
}
await eda.dmt_Project.waitForReady(a.projectId, 60000);
cur = await pages();
return { pages: cur.map((p) => ({ name: p.name, uuid: p.uuid })), log };
