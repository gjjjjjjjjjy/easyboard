// 关键词按原词归组。常规查询合并相同料号，一次查多件详情。原生批搜由调用者单独选择。
const {queries, nativeBatch = false} = __CLI__.args;
const keys = new Map();
for (const {key,limit} of queries) {
  const wd = key.trim();
  if (!(wd.length && wd.length <= 256 && Number.isInteger(limit) && limit > 0))
    throw new Error('搜索词须为 1–256 字符，数量须为正整数');
  const id = wd.toLowerCase();
  if (!keys.has(id)) keys.set(id, {wd,limit,ids:new Set(),offset:0});
}
const valid = c => /^C\d+$/.test(c) && !/^C99\d{6,}$/.test(c);
const parts = new Map(), errors = new Map();
const rows = [...keys.values()];
const candidate = (lcsc,name,description,p) => ({
  lcsc,name,mpn:p['Manufacturer Part'],footprint:p['Supplier Footprint'],
  cls:p['JLCPCB Part Class'],value:p.Value ?? p.Frequency,voltage:p['Voltage Rating'],
  load:p['Load Capacitance'],desc:description.slice(0,90)
});
if (nativeBatch) {
  // 官方接口每批至多 100 词，每词每页 10 条。零命中词不在返回数组中。
  for (let start=0; start<rows.length; start+=100) {
    let pending = rows.slice(start,start+100);
    while (pending.length) {
      const request = pending.map(q => ({wd:q.wd,limit:Math.min(10,q.limit-q.ids.size),offset:q.offset}));
      const groups = await eda.lib_Device.batchSearchDevices({uid:'lcsc',queries:request});
      if (!Array.isArray(groups)) throw new Error('batchSearchDevices 未返回分组列表');
      const next = [];
      for (const {wd,devices,total} of groups) {
        const q = keys.get(wd.toLowerCase());
        if (!(pending.includes(q) && Array.isArray(devices) && Number.isInteger(total)))
          throw new Error('批量检索返回异常分组 ' + wd);
        for (const d of devices) {
          const p = d.attributes, id = p['Supplier Part'];
          if (!valid(id)) continue;
          q.ids.add(id);
          parts.set(id,{...candidate(id,d.displayTitle,d.description,p),package:p.Package,
                        symbol:d.symbol?.displayTitle,libraryFootprint:d.footprint?.displayTitle});
        }
        q.offset += devices.length;
        if (q.ids.size < q.limit && q.offset < total) {
          if (!(devices.length && q.offset <= 1000)) throw new Error('批量检索分页无法继续 ' + wd);
          next.push(q);
        }
      }
      pending = next;
    }
  }
} else {
  // 4.1.126 库列表 ready 时搜索索引仍可能在初始化。只等待搜索自身的 DOCUMENT_NOT_READY。
  const deadline = Date.now()+15000;
  const search = async q => {
    while (true) {
      try { return await eda.lib_Device.search(q.wd,undefined,undefined,2,Math.max(30,q.limit*3),1); }
      catch (e) {
        if (e.code !== 'DOCUMENT_NOT_READY') throw e;
        if (Date.now()>=deadline) throw e;
        await new Promise(resolve=>eda.sys_Timer.setTimeoutTimer('easyboard-library',250,resolve));
      }
    }
  };
  for (const q of rows) {
    try {
      const items = await search(q);
      for (const d of items) {
        const id = d.supplierId ?? d.supplierPart ?? d.otherProperty?.['Supplier Part'];
        if (valid(id)) q.ids.add(id);
        if (q.ids.size === q.limit) break;
      }
    } catch (e) { errors.set(q,String(e)); }
  }
  const ids = [...new Set(rows.flatMap(q=>[...q.ids]))];
  for (let i=0; i<ids.length; i+=30) {
    const batch = ids.slice(i,i+30);
    const details = await eda.lib_Device.getByLcscIds(batch);
    for (const d of details) {
      const p = d.otherProperty;
      const id = d.supplierId ?? p['Supplier Part'];
      parts.set(id,candidate(id,d.name,d.description,p));
    }
    for (const q of rows) {
      const missing = batch.filter(id => q.ids.has(id) && !parts.has(id));
      if (missing.length) errors.set(q,'器件详情未返回 ' + missing.join(', '));
    }
  }
}
const out = new Map(), failed = new Map();
for (const {key,limit} of queries) {
  const row = keys.get(key.trim().toLowerCase());
  if (errors.has(row)) failed.set(key,errors.get(row));
  out.set(key,[...row.ids].filter(id=>parts.has(id)).slice(0,limit).map(id=>parts.get(id)));
}
return {...Object.fromEntries(out),__errors__:Object.fromEntries(failed)};
