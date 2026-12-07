// 只读：按关键字搜索立创器件，返回候选（去掉社区伪编号 C99…），并取回每个候选的参数用于筛选。
// args: { queries: [{ key, limit? }] }
// 返回 { 关键字: [候选…], __errors__: { 关键字: 失败原因 } }：搜索或取参数失败与「确实没有候选」分开报告
const a = __CLI__.args;
const out = {};
const errors = {};
for (const q of a.queries) {
  // 第一次搜索常返回空（编辑器的器件库还在加载），空结果与出错都重试，最多 3 次；三次都出错才算搜索失败
  let items = [], lastErr = null, ok = false;
  for (let i = 0; i < 3 && !items.length; i++) {
    // 先多取（至少 30 条）再过滤社区伪编号，过滤后再截到 limit：只取 limit 条时，前几条都是伪编号就会漏掉真结果
    try { items = (await eda.lib_Device.search(q.key, undefined, undefined, 2, Math.max(30, (q.limit || 30) * 3), 1)) || []; ok = true; }
    catch (e) { lastErr = String((e && e.message) || e); }
    if (!items.length) await new Promise((r) => eda.sys_Timer.setTimeoutTimer('easyboard-' + Math.random(), 1500, r));
  }
  if (!ok) { errors[q.key] = '搜索失败：' + lastErr; out[q.key] = []; continue; }
  const ids = [...new Set(items.map((x) => x.supplierId || x.supplierPart || (x.otherProperty || {})['Supplier Part']).filter((c) => c && /^C\d+$/.test(c) && !/^C99\d{6,}$/.test(c)))];
  let full = [];
  if (ids.length) {
    try { full = (await eda.lib_Device.getByLcscIds(ids.slice(0, q.limit || 30))) || []; }
    catch (e) { errors[q.key] = '取候选参数失败：' + String((e && e.message) || e); full = []; }
  }
  out[q.key] = full.map((d) => {
    const p = d.otherProperty || {};
    return { lcsc: d.supplierId || p['Supplier Part'], name: d.name, mpn: p['Manufacturer Part'] || d.manufacturerId, footprint: p['Supplier Footprint'],
             cls: p['JLCPCB Part Class'], value: p['Value'] || p['Frequency'] || null, voltage: p['Voltage Rating'] || null,
             load: p['Load Capacitance'] || null, desc: (d.description || '').slice(0, 90) };
  });
}
out.__errors__ = errors;
return out;
