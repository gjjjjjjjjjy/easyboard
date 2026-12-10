// 每个要连接的引脚沿所在一侧画一段引出短线并写网络名，同名网络由编辑器自动连通。
// 可选 expectNames：按手册核对符号引脚名，不一致的引脚不连线并报告。
// args: { projectId, schematicName, pageName, stub, components: { REF: { primitiveId, pageName?, pins: { num: net }, expectNames?: { num: name } } } }
const a = __CLI__.args;
const id = { projectId: a.projectId, schematicName: a.schematicName, pageName: a.pageName };
const stub = a.stub ?? 20;
if (!(Number.isFinite(stub) && stub > 0)) throw new Error('stub must be a positive length');
const vectors = new Map([['left', [-1, 0]], ['right', [1, 0]], ['top', [0, 1]], ['bottom', [0, -1]]]);
const wires = [];
const nameCheck = [];
for (const [ref, c] of Object.entries(a.components)) {
  const cid = { ...id, pageName: c.pageName || a.pageName };
  const g = await eda.sch_SourcePin.getGeometry({ ...cid, primitiveId: c.primitiveId });
  if (!g.ok) { wires.push({ ref, error: g.error }); continue; }
  const byNum = Object.fromEntries(g.value.map((p) => [String(p.pinNumber), p]));
  for (const [num, net] of Object.entries(c.pins)) {
    const p = byNum[num];
    if (!p) { wires.push({ ref, num, net, ok: false, error: 'PIN_NOT_FOUND' }); continue; }
    const want = c.expectNames && c.expectNames[num];
    if (want) {
      const ok = p.pinName.split('-')[0].toUpperCase() === String(want).toUpperCase();
      nameCheck.push({ ref, num, symbolName: p.pinName, expected: want, ok });
      if (!ok) { wires.push({ ref, num, net, ok: false, error: 'PIN_NAME_MISMATCH' }); continue; }
    }
    // SourcePin 的 side 是该实例变换后的引出侧。连接点可以落在图形包围盒上或内部。
    if (!vectors.has(p.side)) {
      wires.push({ ref, num, net, ok: false, error: 'PIN_SIDE_UNKNOWN', side: p.side, x: p.x, y: p.y });
      continue;
    }
    const [dx, dy] = vectors.get(p.side).map(v => v * stub);
    const r = await eda.sch_SourcePrimitiveWire.add({ ...cid, line: [[p.x, p.y], [p.x + dx, p.y + dy]], net });
    wires.push({ ref, num, net, ok: r.ok, error: r.ok ? undefined : r.error });
  }
}
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId: a.projectId, timeoutMs: 60000 });
return { nameCheck, wires, persisted };
