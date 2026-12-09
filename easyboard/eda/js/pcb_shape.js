// 改写已回读的铜线。最终 DRC 有错误时恢复原线，并返回具体拒绝原因。
const a = __CLI__.args;
const copper = eda.pcb_PrimitiveLine;
const read = async () => (await copper.getAll()).filter((p) => a.layers.includes(p.getState_Layer())).map((p) => ({
  id: p.getState_PrimitiveId(), net: p.getState_Net() ?? '', layer: p.getState_Layer(),
  x0: p.getState_StartX(), y0: p.getState_StartY(), x1: p.getState_EndX(), y1: p.getState_EndY(), width: p.getState_LineWidth(),
}));
const before = new Map((await read()).map((l) => [l.id, l]));
const ids = a.edits.flatMap((e) => e.ids);
const originals = ids.map((id) => {
  if (!before.has(id)) throw new Error('改写预定的走线已变更：' + id);
  return before.get(id);
});
if (ids.length !== new Set(ids).size) throw new Error('改写请求包含重叠走线');

const create = async (l) => {
  const p = await copper.create(l.net, l.layer, l.x0, l.y0, l.x1, l.y1, l.width);
  if (!p?.getState_PrimitiveId()) throw new Error('写入 45° 转接失败：' + l.net);
  return p.getState_PrimitiveId();
};
const finish = async () => {
  const fills = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  const drc = await eda.pcb_Drc.check(true, false, true);
  if (!Array.isArray(drc)) throw new Error('铜线改写后的 DRC 未返回检查结果');
  return { drc, fills: a.fills.map((p) => ({
    ...p, fillCount: fills.find((f) => f.pourPrimitiveId === p.id)?.pourFills.length ?? 0,
  })) };
};
const save = async () => {
  const saved = await eda.pcb_Document.save();
  if (!saved) throw new Error('保存铜线改写结果失败');
  return saved;
};
const added = new Map();
const restore = async () => {
  if (added.size) await copper.delete([...added.keys()]);
  const current = new Set((await read()).map((l) => l.id));
  for (const l of originals) {
    if (!current.has(l.id)) await create(l);
  }
  const result = await finish();
  if (result.drc.length) throw new Error('恢复原走线后 DRC 存在错误：' + JSON.stringify(result.drc));
  return { ...result, saved: await save(), lines: await read() };
};

let rejected;
try {
  await copper.delete(ids);
  for (const edit of a.edits) {
    for (const l of edit.lines) added.set(await create(l), l);
  }
  const lines = await read();
  const final = new Map(lines.map((l) => [l.id, l]));
  if (ids.some((id) => final.has(id))) throw new Error('编辑器未删除全部旧台阶走线');
  const geometry = ['x0', 'y0', 'x1', 'y1', 'width'];
  for (const [id, wanted] of added) {
    const actual = final.get(id);
    const matches = actual && actual.net === wanted.net && actual.layer === wanted.layer
      && geometry.every((k) => Math.abs(actual[k] - wanted[k]) <= 0.01);
    if (!matches) {
      throw new Error('改写后走线回读不一致：' + wanted.net);
    }
  }
  const result = await finish();
  if (result.drc.length === 0 && result.fills.every((f) => f.fillCount > 0)) {
    return { ...result, lines, saved: await save(), applied: true };
  }
  rejected = result;
} catch (error) {
  await restore();
  throw error;
}
return { ...await restore(), applied: false, rejected };
