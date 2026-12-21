// 布线：（可选）主地网络在顶 / 底层整板铺铜、贴片地焊盘就近打过孔；按所选风格自动布线其余网络；
// 重新填充覆铜、DRC、保存，并读回走线统计横竖比例。
// args: { pourNet（主地，不参与布线）, createGround, pours: [{net, layer, rect:[x0,y0,x1,y1], priority, role}],
//         vias: [{x,y,fromX,fromY}], holeMil, diameterMil, trackMil,
//         tracks: [{net, layer, width, points: [[x,y],...]}]：固定脚本规划的直连走线（design/direct_route.py），先于自动布线创建，
//         signalVias: [{net, x, y}]：R9 底层桥接过孔；teardrops: [{net, layer, poly: [[x,y],...]}]：泪滴填充，
//         自动布线保留已有走线，只布剩余连接，
//         clearSignal: 布线前删除非地网络的走线 / 圆弧 / 过孔（重新布线时用），
//         engine: { kind: 'ultra', config } | { kind: 'regular', cornerStyle, ignoreNets },
//         fallbackEngine：主引擎跳过了靠覆铜连接的电源网络时给出；布线后 DRC 报「未连接」才用它补线, timeoutMs }
const a = __CLI__.args;
const { copper, signal, groundPlanes } = a.layerStack;
const multi = copper.length > 2;
const {timeoutMs = multi ? 900000 : 300000} = a;
if (!(Number.isFinite(timeoutMs) && timeoutMs > 0)) throw new Error('timeoutMs 须为正数');
const steps = [];
const sleep = (ms) => new Promise((r) => eda.sys_Timer.setTimeoutTimer('easyboard-' + Math.random(), ms, r));
const step = async (name, fn) => { const t0 = Date.now(); try { const v = await fn(); steps.push({ name, ok: true, ms: Date.now() - t0, value: v }); return v; } catch (e) { steps.push({ name, ok: false, ms: Date.now() - t0, error: String((e && e.message) || e) }); } };
const st = (o, k) => (typeof o['getState_' + k] === 'function' ? o['getState_' + k]() : undefined);
const keep = new Set(a.pourNet ? [a.pourNet] : []);
const tdIds = [];                      // 本次创建的泪滴填充 ID（验收闭环用）
const teardropLoop = { created: 0, removedByDrc: 0 };
const pourIds = [];

// 瞬时布线助手：ID 只属于本次作业。4.1.126 的 NO_WIRES 可能没有名称，用图元主键清理。
const machiningIds = [];
const clearMachining = async () => {
  if (machiningIds.length) {
    await eda.pcb_PrimitiveRegion.delete(machiningIds);
    machiningIds.length = 0;
  }
};
try {
// layer 12 的封装机械孔在一些客户端版本中参与 DRC 却没有被原生自动布线器避让。
if (Array.isArray(a.slotExclusions)) {
  const name = 'EasyBoard: footprint machining clearance';
  const regions = eda.pcb_PrimitiveRegion;
  const expected = [];
  for (const ring of a.slotExclusions) {
    const [first, ...rest] = ring;
    const path = [first[0], first[1], 'L', ...rest.flat(), ...first];
    for (const layer of signal) {
      const region = await regions.create(layer, eda.pcb_MathPolygon.createPolygon(path), [5], name, 1, false);
      if (!region) throw new Error('槽孔禁布区创建失败，铜层 ' + layer);
      const id = region.getState_PrimitiveId();
      machiningIds.push(id);
      expected.push({id, layer});
    }
  }
  const actual = [];
  for (const {id,layer} of expected) {
    const item = await regions.get(id);
    if (!item) throw new Error('槽孔禁布区未按图元 ID 读回 ' + id + ' 层 ' + layer);
    const row = {id, layer: item.getState_Layer(), types: item.getState_RuleType(), name: item.getState_RegionName()};
    actual.push(row);
    if (row.layer !== layer || !row.types.includes(5))
      throw new Error('槽孔禁布区规则读回 ' + JSON.stringify(row) + '，预期层 ' + layer + '，NO_WIRES=5');
  }
  steps.push({name: 'slotExclusions', ok: true, value: {holes: a.slotExclusions.length, regions: actual}});

}

if (a.createGround === false) {
  // 原位重布沿用已经创建的覆铜。收全所有铜层，内层参考地单独核对。
  for (const p of await eda.pcb_PrimitivePour.getAll()) {
    const layer = p.getState_Layer();
    if (copper.includes(layer)) pourIds.push({id: p.getState_PrimitiveId(), net: p.getState_Net(), layer});
  }
  for (const layer of groundPlanes) {
    if (!pourIds.some(p => p.layer === layer && p.net === a.pourNet))
      throw new Error(`EDA 图层 ID ${layer} 缺少 ${a.pourNet} 参考地覆铜，请先按规格重建覆铜`);
  }
}

if (a.clearSignal) {
  await step('clearSignal', async () => {
    let n = 0;
    for (const cls of [eda.pcb_PrimitiveLine, eda.pcb_PrimitiveArc, eda.pcb_PrimitiveVia]) {
      const ids = (await cls.getAll()).filter((p) => st(p, 'Net') && !keep.has(st(p, 'Net'))).map((p) => st(p, 'PrimitiveId'));
      if (ids.length) { await cls.delete(ids); n += ids.length; }
    }
    // 上次生成的泪滴（顶 / 底层、带信号网络的实心填充）一并删除，否则重布后重复
    const fills = ((await eda.pcb_PrimitiveFill.getAll()) || []).filter((p) => st(p, 'Net') && !keep.has(st(p, 'Net')) && signal.includes(st(p, 'Layer')));
    if (fills.length) { await eda.pcb_PrimitiveFill.delete(fills.map((p) => st(p, 'PrimitiveId'))); n += fills.length; }
    return n;
  });
}
if (a.createGround !== false) {
  // 分区铺铜。编辑器按同层创建顺序排优先级（请求的优先级超出现有数量时置底），
  // 所以先建分区（优先级数值小），再建整板平面，并按每层的创建序号传优先级。
  const order = [...(a.pours || [])].sort((x, y) => x.priority - y.priority);
  const perLayer = {};
  for (const q of order) {
    const pri = perLayer[q.layer] = (perLayer[q.layer] === undefined ? 0 : perLayer[q.layer] + 1);
    const id = await step(`pour_${q.net}_L${q.layer}`, async () => {
      const [x0, y0, x1, y1] = q.rect;
      const poly = eda.pcb_MathPolygon.createPolygon([x0, y0, 'L', x1, y0, x1, y1, x0, y1, x0, y0]);
      const p = await eda.pcb_PrimitivePour.create(q.net, q.layer, poly, 'solid', false, `${q.net}_L${q.layer}`, pri);
      return p.getState_PrimitiveId();
    });
    if (!id) throw new Error('未能创建覆铜 ' + q.net + ' 层 ' + q.layer);
    pourIds.push({ id, net: q.net, layer: q.layer, role: q.role, priority: pri });
  }
}
// 独立布线已由 pcb_repour 创建并核对参考面。初次从布局布线仍需要地引线和过孔。
if (a.vias?.length) {
  await step('groundVias', async () => {
    for (const v of a.vias) {
      await eda.pcb_PrimitiveVia.create(a.pourNet, v.x, v.y, a.holeMil, a.diameterMil);
      await eda.pcb_PrimitiveLine.create(a.pourNet, 1, v.fromX, v.fromY, v.x, v.y, Object.hasOwn(v, "widthMil") ? v.widthMil : a.trackMil);
    }
    return a.vias.length;
  });
}
if ((a.tracks || []).length) {
  await step('directTracks', async () => {
    let n = 0;
    for (const t of a.tracks) {
      for (let i = 0; i + 1 < t.points.length; i++) {
        const [x0, y0] = t.points[i]; const [x1, y1] = t.points[i + 1];
        if (await eda.pcb_PrimitiveLine.create(t.net, t.layer || 1, x0, y0, x1, y1, t.width)) n += 1;
      }
    }
    return n;
  });
}
if ((a.signalVias || []).length) {   // R9 连接器同网络引脚的底层桥接过孔（位置由固定脚本给出）
  await step('signalVias', async () => {
    let n = 0;
    for (const v of a.signalVias) if (await eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, a.holeMil, a.diameterMil)) n += 1;
    return n;
  });
}
if ((a.teardrops || []).length) {    // 泪滴：同网络实心铜填充（编辑器没有泪滴接口），焊盘入口与先细后粗的过渡处
  await step('teardrops', async () => {
    let n = 0;
    for (const t of a.teardrops) {
      const flat = [];
      t.poly.forEach(([x, y], i) => { if (i === 1) flat.push('L'); flat.push(x, y); });
      flat.push(t.poly[0][0], t.poly[0][1]);
      try {
        const f = await eda.pcb_PrimitiveFill.create(t.layer || 1, eda.pcb_MathPolygon.createPolygon(flat), t.net, 0, 0, false);
        if (f) { n += 1; tdIds.push(st(f, 'PrimitiveId')); }
      } catch (e) { /* 单个泪滴失败不影响布线 */ }
    }
    return n;
  });
}
if ((a.pours || []).length || a.pourNet) await step('fillPour', async () => { await eda.pcb_PrimitivePour.rebuildAllCopperRegions(); return true; });

// 自动布线一次：返回作业最终状态
const route = async (e, tag) => {
  const created = [];
  try {
  if (e.nativePairs) {
    const list = async () => Object.values(await eda.pcb_Drc.getAllDifferentialPairs());
    for (const spec of e.nativePairs) {
      const name = 'EasyBoard route ' + spec.name;
      const pairs = await list();
      const existing = pairs.find(p => p.positiveNet === spec.positive && p.negativeNet === spec.negative);
      if (existing) continue;
      const ends = new Set([spec.positive,spec.negative]);
      const clash = pairs.find(p => [p.name===name,ends.has(p.positiveNet),ends.has(p.negativeNet)].includes(true));
      if (clash) throw new Error('原生差分定义与工程冲突：' + JSON.stringify({spec,clash}));
      if (!await eda.pcb_Drc.createDifferentialPair(name,spec.positive,spec.negative))
        throw new Error('创建原生差分对失败：' + name);
      created.push(name);
      const saved = (await list()).find(p => p.name===name && p.positiveNet===spec.positive && p.negativeNet===spec.negative);
      if (!saved) throw new Error('原生差分网络和极性读回失败：' + name);
    }
    steps.push({name:'nativePairs:'+tag,ok:true,value:{definitions:e.nativePairs,classes:e.config.pairClasses}});
  }
  const job = await step(`startAutoRouting:${tag}:${e.kind}`, () => (e.kind === 'ultra'
    ? eda.pcb_Document.startAutoRouting({ optimization: 2, existingPrimitiveMode: 'keep', engineConfig: e.config })  // 2 = ULTRA_FAST
    : eda.pcb_Document.startAutoRouting({ optimization: 1, cornerStyle: e.cornerStyle, layers: signal, existingPrimitiveMode: 'keep', ignoreNets: e.ignoreNets })));
  if (!job?.jobId) {
    const failure = steps[steps.length - 1];
    throw new Error(`启动 ${e.kind} 布线失败：${failure.error ?? '未返回作业号'}`);
  }
  let s = null;
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    await sleep(2000);
    s = await eda.pcb_Document.getAutoJobStatus(job.jobId);
    if (!s || ['completed', 'failed', 'cancelled', 'canceled', 'error'].includes(String(s.state).toLowerCase())) break;
  }
  if (s && ['running','pending','queued'].includes(String(s.state).toLowerCase())) {
    const log = await eda.pcb_Document.getAutoJobLog(job.jobId);
    const cancelled = await eda.pcb_Document.cancelAutoJob(job.jobId);
    const finalStatus = await eda.pcb_Document.getAutoJobStatus(job.jobId);
    if (String(finalStatus?.state).toLowerCase() === 'completed') {
      s = finalStatus;
    } else {
      throw new Error(`本次 ${e.kind} 作业达到 ${timeoutMs}ms，未提交已完成布线：${JSON.stringify({jobId:job.jobId,cancelled,finalStatus,log})}`);
    }
  }
  steps.push({ name: `routeStatus:${tag}`, ok: !!s && String(s.state).toLowerCase() === 'completed', ms: Date.now() - t0, value: s });
  // 作业完成仅表示队列已结束。只提取这个作业的配对摘要，不保存整份日志。
  if (e.nativePairs?.length && String(s?.state).toLowerCase() === 'completed') {
    await step('nativePairResult:' + tag, async () => {
      const {logs} = await eda.pcb_Document.getAutoJobLog(job.jobId);
      const counts = /\bpairs done,\s*edges\s+(\d+)\s+failed\s+(\d+)\s+pair states\s+(\d+)\b/i;
      const samePart = new Set();
      let last;
      for (const {message} of logs) {
        const summary = counts.exec(message);
        if (summary) last = summary;
        const failure = /\bPAIR FAIL\s+(.+?)\s+\S+\s+>\s+\S+\s+same part\b/i.exec(message);
        if (failure) samePart.add(failure[1]);
      }
      const result = {jobId:job.jobId, samePart:[...samePart]};
      if (last) {
        const [,edges,failed,states] = last;
        result.counts = {edges:Number(edges), failed:Number(failed), states:Number(states)};
      }
      return result;
    });
  }
  if (multi && String(s?.state).toLowerCase() !== 'completed') {
    const detail = await eda.pcb_Document.getAutoJobLog(job.jobId);
    throw new Error(`多层板 ${e.kind} 布线未完成：${JSON.stringify({ status: s, log: detail })}`);
  }
  return s;
  } finally {
    for (const name of created.reverse()) {
      if (!await eda.pcb_Drc.deleteDifferentialPair(name)) throw new Error('本次布线差分组未释放：'+name);
    }
  }
};
let fills = [];
const refill = async (tag) => {
  if (!((a.pours || []).length || a.pourNet)) return;
  const res = await step(`refillPour:${tag}`, () => eda.pcb_PrimitivePour.rebuildAllCopperRegions());
  if (!Array.isArray(res)) throw new Error('重铺铜未返回区域列表 ' + tag);
  // 每块覆铜实际铺出的铜皮块数；为 0 说明被其他覆铜完全盖住或区域内无可铺空间
  const actual = new Map((await eda.pcb_PrimitivePour.getAll()).map(p=>[p.getState_PrimitiveId(),p.getState_PourPriority()]));
  fills = pourIds.map(q => ({...q, actualPriority:actual.get(q.id),
                            fillCount:res.find(f=>f.pourPrimitiveId===q.id)?.pourFills.length ?? 0}));
};
const noConnection = async () => {
  try {
    const r = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
    return (r.violations || []).filter((v) => v.errorType === 'No Connection').map((v) => ({ x: v.position && v.position.x, y: v.position && v.position.y, obj: v.obj1Type }));
  } catch (err) { return null; }
};

let status = await route(a.engine, 'main');
await refill('main');
// 电源分域时，主引擎不布电源网络（由各自的电源覆铜连接）；DRC 报「未连接」时再用补线引擎布全部剩余连接
let powerByPour = null;
if (a.fallbackEngine) {
  const open = await noConnection();
  steps.push({ name: 'checkConnection', ok: !!open && open.length === 0, value: open });
  powerByPour = !!open && open.length === 0;
  if (!powerByPour) {
    status = await route(a.fallbackEngine, 'fallback');
    await refill('fallback');
  }
}

// 泪滴验收闭环：DRC 里与某个泪滴有关的违规，删掉该泪滴（宁可不要泪滴，也不留违规），再做最终 DRC
teardropLoop.created = tdIds.length;
if (tdIds.length) {
  await step('teardropDrcLoop', async () => {
    // 反复：查 DRC → 删与泪滴有关的违规泪滴 → 重铺铜，直到没有与泪滴有关的违规（最多 3 轮）
    let alive = tdIds.filter(Boolean);
    for (let round = 0; round < 3 && alive.length; round++) {
      const r = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
      const bad = new Set();
      for (const v of (r && r.violations) || []) {
        const text = JSON.stringify(v);
        for (const id of alive) if (text.includes(id)) bad.add(id);
      }
      if (!bad.size) break;
      await eda.pcb_PrimitiveFill.delete([...bad]);
      await refill('teardrop-' + round);
      teardropLoop.removedByDrc += bad.size;
      alive = alive.filter((id) => !bad.has(id));
    }
    return teardropLoop.removedByDrc;
  });
}
// DRC 接口出错或返回异常时仍先保存布线结果，最后再报错（不丢已布的线与铜皮）
let drc, drcError = null;
try { drc = await eda.pcb_Drc.check(true, false, true); } catch (err) { drcError = String((err && err.message) || err); }
if (!drcError && !Array.isArray(drc)) drcError = 'PCB 布线后的 DRC 未返回检查结果';
// 走线统计：非地网络的直线段按方向分类（横 / 竖 / 斜），另计圆弧
const emptyPlanes = groundPlanes.filter((layer) => !fills.some((fill) =>
  fill.layer === layer && fill.net === a.pourNet && fill.fillCount > 0));
if (emptyPlanes.length) throw new Error(`参考地未铺出铜皮，EDA 图层 ID：${emptyPlanes.join('/')}`);
const lines = await eda.pcb_PrimitiveLine.getAll();
const vias = await eda.pcb_PrimitiveVia.getAll();
if (!Array.isArray(lines)) throw new Error('PCB 布线后未返回走线列表');
if (!Array.isArray(vias)) throw new Error('PCB 布线后未返回过孔列表');
const stats = { segments: 0, orthoMil: 0, diagMil: 0, arcs: 0, vias: 0 };
for (const l of lines) {
  if (!st(l, 'Net') || keep.has(st(l, 'Net'))) continue;
  const dx = Math.abs(st(l, 'EndX') - st(l, 'StartX')), dy = Math.abs(st(l, 'EndY') - st(l, 'StartY'));
  const len = Math.hypot(dx, dy);
  stats.segments += 1;
  if (dx < 0.5 || dy < 0.5) stats.orthoMil += len; else stats.diagMil += len;
}
const arcs = await eda.pcb_PrimitiveArc.getAll();
stats.arcs = arcs.filter((x) => st(x, 'Net') && !keep.has(st(x, 'Net'))).length;
const invalidLayers = [...new Set([...lines, ...arcs]
  .filter((x) => st(x, 'Net') && st(x, 'Net') !== a.pourNet && groundPlanes.includes(st(x, 'Layer'))).map((x) => st(x, 'Layer')))];
if (invalidLayers.length) throw new Error(`布线占用了整板参考地层，EDA 图层 ID：${invalidLayers.join('/')}`);
stats.vias = vias.filter((x) => st(x, 'Net') && !keep.has(st(x, 'Net'))).length;
stats.orthoRatio = +(stats.orthoMil / Math.max(1, stats.orthoMil + stats.diagMil)).toFixed(3);

// 读回最终走线与过孔（核对直连是否被保留、生成布线预览图）
const routed = {
  lines: lines.filter((l) => copper.includes(st(l, 'Layer'))).map((l) => ({
    id: st(l, 'PrimitiveId'), net: st(l, 'Net') || '', layer: st(l, 'Layer'), x0: st(l, 'StartX'), y0: st(l, 'StartY'),
    x1: st(l, 'EndX'), y1: st(l, 'EndY'), width: st(l, 'LineWidth') })),
  arcs: arcs.filter((l) => copper.includes(st(l, 'Layer'))).map((l) => ({ net: st(l, 'Net'), layer: st(l, 'Layer') })),
  vias: vias.map((v) => ({ net: st(v, 'Net') || '', x: st(v, 'X'), y: st(v, 'Y'), d: st(v, 'Diameter'), type: st(v, 'ViaType') })),
};
// DRC 已包含禁布区；仅移除本次寻路提示，工程原有槽孔、用户区域及所有铜线保持原样。
await clearMachining();
const saved = await eda.pcb_Document.save();
if (drcError) throw new Error(`${drcError}（布线结果已保存：${saved}）`);
return { steps, status, stats, fills, drc, saved, routed, powerByPour, teardropLoop };

} finally {
  await clearMachining();
}
