"""easyboard 命令行。供人调试，也供 Agent Skill 和 API 运行器调用。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .design.spec import DesignSpec, SpecError
from .eda.cli import EdaCli, EdaError, default_project_root


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1))


def cmd_doctor(a) -> int:
    """排查「嘉立创打不开 / 连不上」：客户端、环境、进程与连接、窗口、工程目录与运行模式。--fix 自动修复，--restart 允许重启客户端。"""
    from .eda.diagnose import diagnose
    if a.json:
        cli = EdaCli.find(a.cli)
        _print({"executable": cli.executable, "version": cli.version(), "doctor": cli.doctor(),
                "mode": cli.run(["mode", "query"]), "projectRoot": str(default_project_root())})
        return 0
    lines, ok = diagnose(a.cli, fix=a.fix or a.restart, restart=a.restart)
    print("\n".join(lines))
    if not ok and not (a.fix or a.restart):
        print("可运行 easyboard doctor --fix 自动修复（启动客户端、新开窗口）")
    return 0 if ok else 1


def cmd_window(a) -> int:
    """编辑器在后台运行但没有窗口时（例如窗口都关了、CLI 服务仍在），新开一个编辑器窗口并置前。"""
    cli = EdaCli.find(a.cli)
    _print(cli.run(["activate", "--new-window", "true"]))
    return 0


def cmd_parts(a) -> int:
    cli = EdaCli.find(a.cli)
    if a.search or a.native_batch:
        if a.limit < 1:
            raise SpecError(["--limit 必须大于零"])
        with cli.session() as s:
            r = s.invoke("find_parts", {"queries": [{"key": k, "limit": a.limit} for k in dict.fromkeys(a.lcsc)],
                                         "nativeBatch": a.native_batch}, 300000)
        errs = r["__errors__"]
        if a.json:
            _print(r)
            return int(bool(errs))
        for k in dict.fromkeys(a.lcsc):
            if k in errs:                       # 搜索服务失败 ≠ 没有候选
                print(f"# {k}：{errs[k]}（不是没有候选；稍后重试，或 easyboard doctor 检查连接与运行模式）")
                continue
            rows = sorted(r[k], key=lambda d: ("Basic" not in str(d.get("cls")), str(d.get("mpn"))))
            print(f"# {k}：{len(rows)} 个候选" + ("" if rows else "（换个关键字：型号、封装或中文类别名）"))
            for d in rows:
                cls = {"Basic Part":"基础库", "Extended Part":"扩展库"}.get(d.get("cls"), "库别待核")
                print(f"{d['lcsc']}  {d.get('mpn', d['name'])}  封装 {d.get('footprint', d.get('package'))}  {cls}  {' '.join(d['desc'].split())[:70]}")
        return 1 if errs else 0
    with cli.session() as s:
        r = s.invoke("resolve_parts", {"lcsc": a.lcsc})
    if a.json:
        _print(r)
        return 0
    bad = 0
    for c in a.lcsc:
        v = r.get(c) or {}
        if "error" in v or not v:
            bad += 1
            print(f"{c}  ✗ {v.get('error', '未找到')}")
            continue
        cls = "基础库" if "Basic" in str(v.get("partClass")) else "扩展库"
        desc = " ".join(str(v.get("description") or "").split())[:60]
        print(f"{c}  {v.get('manufacturerPart')}  封装 {v.get('footprint')}  {cls}  {v.get('manufacturer')}  {desc}")
    return 1 if bad else 0


def cmd_common(a) -> int:
    """常用器件表（已核对的通用器件，不连接编辑器）：不给参数时列出各类数量。"""
    from . import library
    if not (a.kind or a.text):
        for line in library.summary():
            print(line)
        return 0
    rows = library.find(a.kind, a.value, a.package, a.text, a.min_v, a.basic)
    if a.json:
        _print(rows)
        return 0 if rows else 1
    for p in rows[: a.limit]:
        print(library.row(p))
    if len(rows) > a.limit:
        print(f"…共 {len(rows)} 个，加 --limit 看更多，或加 --package / --min-v 缩小范围")
    if not rows:
        print("表里没有；用 easyboard parts <编号> 核对新料号（立创商城搜索后取 C 编号）")
    return 0 if rows else 1



def cmd_fab(a) -> int:
    """嘉立创工艺取值（两层 / 四层 / 六层 / 八层）。"""
    from .fab import summary
    for layers in ([a.layers] if a.layers else [2, 4, 6, 8]):
        for line in summary(layers):
            print(line)
    return 0

def _project_session(a, *, visible=False):
    cli = EdaCli.find(a.cli)
    path = default_project_root() / a.project / f"{a.project}.eprj3"
    if not path.exists():
        raise SystemExit(f"工程不存在：{path}")
    reuse = cli.claim(str(path))   # 复用用户窗口；清理本程序遗留的僵尸会话；工程被别的运行占用时报 PROJECT_BUSY
    return cli.session(path=str(path), headless=not visible, keep_open=bool(reuse), reuse_id=reuse)


def cmd_pins(a) -> int:
    """符号引脚表（编号、名称、所在侧），写规格时查引脚号用。注意：规格的 pinNames 以数据手册为准，不要照抄符号。"""
    cli = EdaCli.find(a.cli)
    with cli.session() as s:
        g = s.invoke("symbol_geometry", {"lcsc": a.lcsc}, 120000)
    key = lambda q: (len(str(q["pinNumber"])), str(q["pinNumber"]))
    for c in a.lcsc:
        v = g.get(c) or {}
        if "error" in v or "pins" not in v:
            print(f"{c}  ✗ {v.get('error', '未找到符号')}")
            continue
        print(f"{c}  {len(v['pins'])} 脚：" + "  ".join(f"{q['pinNumber']}={q['pinName']}" for q in sorted(v["pins"], key=key)))
    return 0


def read_part_records(path, spec):
    """接受原生 resolve_parts 步骤或以立创料号为键的器件表。"""
    import json
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("器件参数应为料号映射或成功的 resolve_parts 步骤")
    if "name" in data:
        if data["name"] != "resolve_parts" or data.get("ok") is not True:
            raise ValueError("需要成功的 resolve_parts 步骤，收到 " + str(data["name"]))
        data = data.get("output")
    if not isinstance(data, dict):
        raise ValueError("resolve_parts 缺少器件参数映射 output")
    for lcsc in sorted({p.lcsc for p in spec.parts}):
        if lcsc not in data or not isinstance(data[lcsc], dict):
            raise ValueError(f"器件参数记录缺少 {lcsc}")
        part = data[lcsc]
        if "supplierPart" in part and part["supplierPart"] != lcsc:
            raise ValueError(f"{lcsc} 与记录内的 supplierPart 不一致")
    return data


def cmd_sim(a) -> int:
    """电源网络仿真（ngspice 直流工作点）：模型由规格与立创器件参数生成，结果写入运行目录 sim/。"""
    import json as _json
    from datetime import datetime
    from .sim import brief, find_ngspice, ngspice_hint, simulate
    if not a.lceda_panel and a.lceda_extension is None and not find_ngspice():
        print(ngspice_hint())
        return 2
    spec = DesignSpec.load(a.spec)
    symbols = None
    if a.parts:
        try:
            parts = read_part_records(a.parts, spec)
        except (OSError, ValueError) as exc:
            print(f"--parts: {exc}", file=sys.stderr)
            return 2
        if a.symbols:
            from .review import read_json
            step = read_json(a.symbols)
            if step.get("name") != "symbol_geometry" or step.get("ok") is not True:
                print("需要成功的 symbol_geometry 步骤记录", file=sys.stderr)
                return 2
            symbols = step["output"]
            missing = [p.ref for p in spec.parts if p.lcsc not in symbols or "pins" not in symbols[p.lcsc]]
            if missing:
                print("符号记录缺少：" + "、".join(missing), file=sys.stderr)
                return 2
    else:
        if a.symbols:
            print("--symbols 与 --parts 一起用于离线复测；直接运行 sim 会读取编辑器符号。", file=sys.stderr)
            return 2
        cli = EdaCli.find(a.cli)
        with cli.session() as s:
            lcsc = sorted({p.lcsc for p in spec.parts})
            parts = s.invoke("resolve_parts", {"lcsc": lcsc})
            symbols = s.invoke("symbol_geometry", {"lcsc": lcsc})
    out = Path(a.out) if a.out else Path(a.runs) / f"{datetime.now():%Y%m%d-%H%M%S}-{spec.name}-sim"
    if a.lceda_panel:
        from .eda.ngspice import send_to_panel
        from .sim import build_model
        try:
            send_to_panel(EdaCli.find(a.cli), spec.name, build_model(spec, parts, symbols=symbols), out)
        except EdaError as exc:
            print(f"嘉立创仿真面板调用失败，{exc}", file=sys.stderr)
            return 3
        print(f"已发布 {out / 'sim-panel.cir'} 到嘉立创仿真面板主题。接收和计算结果请在面板核对。")
        return 0
    res = simulate(spec, parts, out, symbols=symbols, lceda_extension=a.lceda_extension)
    if a.lceda_extension is not None:
        print(res["exe"])
    (out / "parts.json").write_text(_json.dumps(parts, ensure_ascii=False, indent=1), encoding="utf-8")
    structured = {**res, "checkCount": len(res.get("checks", [])),
                  "passedChecks": sum(bool(x.get("ok")) for x in res.get("checks", [])),
                  "failedChecks": [x for x in res.get("checks", []) if not x.get("ok")]}
    (out / "sim.json").write_text(_json.dumps(structured, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for line in brief(res):
        print(line)
    for x in res.get("assumptions", []):
        print(f"假设：{x}")
    from .design.derating import check as derating_check, summarize as derating_summary
    dr = derating_check(spec, parts)
    print(f"降额核对：{derating_summary(dr)}")
    print(f"详情：{out / 'sim.md'}")
    return 0 if res.get("ok") and not any(i["level"] == "error" for i in dr["items"]) else 1


def cmd_circuit(a) -> int:
    """基本电路模板：list 列出；show 看说明；add 计算元件值并写入规格；power 只做电源选型。"""
    import json as _json
    from .circuits import DOCS, TEMPLATES, apply, choose_regulator
    if a.action == "list":
        for k, d in DOCS.items():
            print(f"{k:12} {(d or '').strip().splitlines()[0]}")
        return 0
    if a.action == "show":
        if a.name not in DOCS:
            print(f"没有这个模板：{a.name}；circuit list 列出全部")
            return 1
        print((DOCS.get(a.name) or "").strip())
        print("参数：" + _template_params(a.name))
        return 0
    kv = dict(x.split("=", 1) for x in a.params)
    num = {k: float(v) for k, v in kv.items() if k in ("vsupply", "current_ma", "value", "stray_pf", "vin_max", "vadc_max", "total_k", "vin", "vin_min", "vout")}
    kv.update(num)
    if a.action == "power":
        r = choose_regulator(float(kv.get("vin", 5)), float(kv.get("vout", 3.3)), float(kv.get("current_ma", 300)), kv.get("vin_min"))
        print(f"选择：{r['choice']}（{r['kind']}）")
        for x in r["reasons"]:
            print(f"  {x}")
        return 0 if r["choice"] else 1
    if a.name not in TEMPLATES:
        print(f"没有这个模板：{a.name}；circuit list 列出全部")
        return 1
    path = Path(a.spec or "")
    if not a.spec or not path.exists():
        print(f"规格文件 {a.spec} 不存在：先写一个骨架再加模板——"
              '{"project": {"name": "工程名", "board": "板子名"}, "board": {"auto": true}, "parts": [], "nets": {}}'
              "（格式见 Skill 的 references/spec-format.md）")
        return 1
    spec = _json.loads(path.read_text(encoding="utf-8"))
    try:
        f = TEMPLATES[a.name](spec, **kv)
    except TypeError as e:              # 缺参数 / 参数名写错：列出该模板的参数，不抛堆栈
        print(f"模板 {a.name} 的参数不对（{e}）。参数：{_template_params(a.name)}")
        print("  连到别的器件的参数写「位号.引脚」，如 scl=U1.21；没有 MCU 时写连接器的引脚，如 scl=J2.4")
        return 1
    apply(spec, f)
    path.write_text(_json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已加入 {path}：器件 {[p['ref'] for p in f.parts]}，网络 {list(f.nets)}")
    for n in f.notes:
        print(f"  {n}")
    for t in f.todo:
        print(f"  待办：{t}")
    return 0


def _template_params(name: str) -> str:
    """模板函数的参数（第一个是规格本身，不列）：必填的写名字，有默认值的写 名=默认值。"""
    import inspect
    from . import circuits
    fn = circuits.TEMPLATES[name]
    if fn.__name__ == "<lambda>":                    # pullup / pulldown 包了一层 t_pull
        fn = circuits.t_pull
    ps = [q for q in list(inspect.signature(fn).parameters.values())[1:] if q.kind not in (q.VAR_KEYWORD, q.VAR_POSITIONAL) and q.name != "kind"]
    req = [q.name for q in ps if q.default is q.empty]
    opt = [f"{q.name}={q.default!r}" for q in ps if q.default is not q.empty]
    return ("必填 " + " ".join(f"{x}=…" for x in req) if req else "没有必填") + ("；可选 " + " ".join(opt) if opt else "")


def _circuit_args(a):
    r = list(a.rest)
    a.spec = r.pop(0) if a.action == "add" and r else None
    a.name = r.pop(0) if a.action in ("add", "show") and r else None
    a.params = r
    return a


def cmd_calc(a) -> int:
    """硬件计算器：公式固定在程序里，模型只给参数。无参数时列出计算器。"""
    from .calc import CALCS, CalcError, run
    if not a.name or a.name == "list":
        for k, (_, _, doc) in CALCS.items():
            print(f"{k:10} {doc}")
        return 0
    try:
        print(run(a.name, a.params))
    except CalcError as e:
        print(f"✗ {e}")
        return 2
    return 0


def cmd_datasheet(a) -> int:
    """读数据手册（本地解析）：下载立创手册 PDF，提取引脚表，与编辑器符号比对；--spec/--ref 时把用到的引脚名写入规格 pinNames。"""
    import json as _json
    from .datasheet import brief, package_hint, read
    cli = EdaCli.find(a.cli)
    with cli.session() as s:
        parts = s.invoke("resolve_parts", {"lcsc": [a.lcsc]})
        geo = s.invoke("symbol_geometry", {"lcsc": [a.lcsc]}, 120000)
    info, g = parts.get(a.lcsc) or {}, geo.get(a.lcsc) or {}
    sym = {str(q["pinNumber"]): q["pinName"] for q in g.get("pins", [])}
    res = read(a.lcsc, a.package or package_hint(info.get("footprint")), len(sym) or None, sym or None,
               a.part or info.get("manufacturerPart"))
    print(f"{a.lcsc} {info.get('manufacturerPart')}（{info.get('footprint')}）：手册解析 {len(res['pins'])} 脚（{res['method']}）")
    if a.json:
        _print(res)
    else:
        print("\n".join(brief(res)))
    if a.spec and a.ref and not res.get("reliable", True):
        print("引脚表不可信，未写入规格")
        return 1
    if a.spec and a.ref:
        path = Path(a.spec)
        spec = _json.loads(path.read_text(encoding="utf-8"))
        used = sorted({e.split(".", 1)[1] for es in spec.get("nets", {}).values() for e in es if e.split(".", 1)[0] == a.ref},
                      key=lambda k: (len(k), k))
        selected = [part["lcsc"] for part in spec["parts"] if part["ref"] == a.ref]
        if selected != [a.lcsc]:
            print(f"规格中 {a.ref} 的实际料号 {selected} 与 {a.lcsc} 不符，原规格保留")
            return 1
        if not sym:
            print("符号脚号没有读回，原规格保留")
            return 1
        conflicts = {str(d["pin"]).upper() for d in res["symbol"]["diff"]}
        pending = [k for k in used if k.upper() not in res["pins"] or k.upper() in conflicts or k not in sym]
        if pending:
            print(f"{a.ref} 已用脚 {pending} 的手册与符号尚未对应；按该封装的原厂图核对，原规格保留")
            return 1
        names = {k: res["pins"][k.upper()]["name"] for k in used}
        spec.setdefault("pinNames", {})[a.ref] = {**spec.get("pinNames", {}).get(a.ref, {}), **names}
        path.write_text(_json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"已写入 {path} 的 pinNames.{a.ref}：{len(names)} 个已核对引脚")
    return 0 if res["pins"] else 1


def cmd_boards(a) -> int:
    with _project_session(a) as s:
        if a.delete:                # 删除板子（须用户同意）：板子及只属于它的原理图、PCB，删后回读核对
            bad = 0
            for name in a.delete:
                r = s.invoke("delete_board", {"boardName": name}, 120000)
                print(f"{name}：{'已删除' if r.get('ok') else '未删干净'}（板子 {r.get('boardDeleted')}、原理图 {r.get('schematicDeleted', '无')}、"
                      f"PCB {r.get('pcbDeleted', '无')}）；剩余板子 {', '.join(r.get('boardsAfter') or [])}")
                bad += 0 if r.get("ok") else 1
            return 1 if bad else 0
        for b in s.invoke("list_boards", {}, 60000)["boards"]:
            print(f"{b['name']}  原理图 {b['sch']}  PCB {b['pcb']}")
    return 0


def cmd_preview3d(a) -> int:
    """在可见窗口打开原生预览。只在显式导出时将 PNG 写到目标文件。"""
    import tempfile
    out = a.out
    if out is not None:
        if out.suffix.lower() != ".png":
            raise SpecError(["请为 --out 指定 .png 文件"])
        if out.exists():
            raise SpecError([f"文件已存在，请指定新文件名 {out}"])
        out.parent.mkdir(parents=True, exist_ok=True)
    with _project_session(a, visible=True) as s:
        board = next((b for b in s.invoke("list_boards", {}, 60000)["boards"] if b["name"] == a.board), None)
        if not board or not board.get("pcbUuid"):
            raise SpecError([f"找不到带 PCB 的板子 {a.board}"])
        args = {"pcbUuid": board["pcbUuid"], "view": a.view}
        if out is None:
            s.invoke("pcb_preview3d", args, 210000)
            s.keep_visible()
            print(f"已打开 {a.board} 的嘉立创 3D 预览（{a.view}）")
            return 0
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            image = Path(tmp).resolve() / "preview.png"
            result = s.invoke("pcb_preview3d", {**args, "imagePath": image.as_posix()}, 210000)
            if not image.is_file() or image.stat().st_size != result["size"]:
                raise EdaError("PREVIEW_EXPORT", "3D 图像未完整写入")
            with image.open("rb") as f:
                if f.read(8) != b"\x89PNG\r\n\x1a\n":
                    raise EdaError("PREVIEW_EXPORT", "3D 图像格式异常")
            image.replace(out)
    print(f"{a.board} 嘉立创 3D 预览（{a.view}）已导出 {out}")
    return 0


def cmd_inspect(a) -> int:
    """只读查看板子 PCB 现状：器件、走线、过孔、覆铜铜皮块数、DRC。"""
    with _project_session(a) as s:
        b = next((x for x in s.invoke("list_boards", {}, 60000)["boards"] if x["name"] == a.board), None)
        if not b or not b.get("pcbUuid"):
            print(f"工程 {a.project} 中没有带 PCB 的板子「{a.board}」")
            return 2
        r = s.invoke("pcb_inspect", {"pcbUuid": b["pcbUuid"]}, 180000)
        if r.get("ready"):
            from .design.route_shape import trace_review, trace_summary
            r["networks"] = s.invoke("pcb_networks", {"pcbUuid": b["pcbUuid"], "nets": a.net}, 180000)
            copper = s.invoke("pcb_pads", {"pcbUuid": b["pcbUuid"]}, 180000)
            r["traceReview"] = trace_review(copper, copper["pads"])
            from .design.crosstalk import declarations, pair_coverage, pair_summary, tracks
            pairs, _ = declarations({"nativeNetworks": r["networks"]})
            r["pairCoverage"] = pair_coverage(pairs, tracks(copper))
    if not r.get("ready"):
        if a.json:
            _print(r)
        else:
            print(f"PCB 未能加载（{r.get('state')}） {r.get('hint')}")
        return 1
    audit = r["networks"]
    d = r["drc"]
    problems = (d.get("errors") != 0 or bool(d.get("groups")) or "error" in d
                or audit["ratlineCount"] > 0 or any(p.get("missing") for p in audit["details"]))
    if a.json:
        _print(r)
        return int(problems)
    print(f"{a.board}：器件 {r['components']}，走线 {r['tracksByLayer']}，过孔 {r['viasByNet']}")
    print(f"正片覆铜 {r['pours']}，铺出铜皮块数 {r['pourFills']}")
    if r.get("planes"):
        print("内电层 " + "、".join(f"{p['name']} (ID {p['id']})" for p in r["planes"]))
    regs = r.get("regions") or []
    print(f"区域 {len(regs)} 块" + ("：" + "；".join(f"{g.get('name') or '（无名称）'} L{g.get('layer')} 规则 {g.get('ruleType')} ID {g.get('id')}" for g in regs) if regs else ""))
    print(f"飞线 {audit['ratlineCount']} 条，原生差分对 {len(audit['pairs'])} 组，等长组 {len(audit['groups'])} 组")
    for name, item in audit["ratlines"].items():
        if a.net and name not in a.net:
            continue
        print(f"  {name} 未连接 {item['count']} 条，示例 {item['examples'][0]['startId']} → {item['examples'][0]['endId']}")
    for item in audit["details"]:
        if item.get("missing"):
            print(f"{item['name']} 网络不存在")
            continue
        print(f"{item['name']} 总长 {item['lengthMil'] * .0254:.3f} mm（含分支），图元 {item['primitives']}，"
              f"等长组 {item['equalLengthGroups']}，线宽规则 {item.get('rule', {}).get('member', {}).get('Track', '未读回')}")
        if item.get("innerPlanes"):
            print(f"  {item['name']} 内电层轮廓所在层 ID {[p['layer'] for p in item['innerPlanes']]}，连续性另核")
    print(trace_summary(r["traceReview"]) + pair_summary(r["pairCoverage"]))
    print(f"DRC {d}" if problems else "DRC 0 个错误")
    return int(problems)


def cmd_release(a) -> int:
    """发版核对：导出已有板子的 Gerber / BOM / 坐标文件 / IPC 网表，核对后写到运行目录的 release/。给 --spec 才能核对立创编号与网络。"""
    from .digest import digest
    from .pipeline import RunLog, StepFailed, run_release
    RunLog.VERBOSE = bool(getattr(a, "verbose", False))
    spec = DesignSpec.load(a.spec) if a.spec else None
    with _project_session(a) as s:
        b = next((x for x in s.invoke("list_boards", {}, 60000)["boards"] if x["name"] == a.board), None)
        if not b or not b.get("pcbUuid"):
            print(f"工程 {a.project} 中没有带 PCB 的板子「{a.board}」")
            return 2
        log = RunLog(Path(a.runs), f"{a.board}-release")
        report: dict = {"project": a.project, "board": a.board, "runDir": str(log.dir), "ok": False}
        try:
            run_release(s, log, report, spec, {"pcbUuid": b["pcbUuid"], "boardName": b["name"]}, None)
            report["ok"] = bool(report["release"]["ok"])
        except (EdaError, StepFailed) as e:
            report["error"] = str(e)
        finally:
            report["steps"] = log.steps
            log.save("report.json", report)
            from .pipeline import render_markdown
            log.save("report.md", render_markdown(report))
    print("\n" + digest(log.dir))
    if report.get("release"):
        print(f"下单文件与核对报告：{report['release']['dir']}")
    return 0 if report.get("ok") else 1


def cmd_showcase(a) -> int:
    from .showcase import build_entry, build_index
    if not a.run:
        print(f"首页已更新：{build_index(Path(a.site))}")
        return 0
    page = build_entry(Path(a.run), Path(a.meta), Path(a.site))
    print(f"展示页：{page}（首页 {Path(a.site) / 'index.html'} 已更新）")
    return 0


def cmd_summary(a) -> int:
    from .digest import digest, latest_run
    run = Path(a.run) if a.run else latest_run(Path(a.runs), a.board)
    if not run or not (run / "report.json").exists():
        print("没有找到运行记录")
        return 2
    print(digest(run))
    return 0


def cmd_review(a) -> int:
    from zipfile import BadZipFile
    from .review import read_json, render_review, review_context

    def read_symbols(spec: DesignSpec) -> tuple[dict, list[str]]:
        if a.read_symbols:
            with EdaCli.find(a.cli).session() as s:
                found = s.invoke("symbol_geometry", {"lcsc": sorted({p.lcsc for p in spec.parts})}, 120000)
            return found, ["嘉立创符号库"]
        symbols, sources = {}, []
        for path in a.symbols:
            doc = read_json(path)
            if doc.get("name") != "symbol_geometry" or not isinstance(doc.get("output"), dict):
                raise ValueError(f"{path} 需要 symbol_geometry 的步骤输出")
            symbols.update(doc["output"])
            sources.append(str(path.resolve()))
        return symbols, sources

    symbol_reader = read_symbols if a.read_symbols or a.symbols else None
    try:
        if a.all_pages and (not a.brief or a.page != 1):
            raise ValueError("--all-pages 与 --brief 一起使用，省略 --page")
        if a.recheck_copper and a.run and a.run.suffix.lower() in (".epcb2", ".epro2"):
            from .design.crosstalk import assess, native
            from .design.route_shape import trace_review, trace_summary
            if any((a.trace, a.finding, a.resolve, a.spec, a.release, a.pins, symbol_reader, a.all_pages, a.page != 1)):
                raise ValueError("原生板串扰复量可配 --compare-routing、--brief、--json")
            previous = native(a.compare_routing) if a.compare_routing else None
            copper = native(a.run)
            result = assess(copper, previous)
            result["traceReview"] = trace_review(copper, copper["pads"])
            result["traceReview"]["missingLands"] = copper["missingLands"]
            before = trace_review(previous, previous["pads"]) if previous is not None else None
            geometry = trace_summary(result["traceReview"], before)
            result["summary"] += f" · 直线预筛（缺 {copper['missingLands']} 个焊盘轮廓，圆弧另核） " + geometry
            if a.json:
                _print({"summary": result["summary"]} if a.brief else result)
            else:
                print("原生铜线复量", result["summary"])
            return 0
        if a.recheck_copper:
            if a.run is None or any((a.trace, a.finding, a.resolve, a.spec, a.release, a.pins,
                                     a.compare_routing, symbol_reader)):
                raise ValueError("--recheck-copper 只读构建目录内的规格和原生铜线，可配 --brief、--json")
            from .review import recheck_copper
            from .design.physical_zones import zone_summary
            result = recheck_copper(a.run)
            if a.brief:
                from .iteration import handoff, render_handoff
                context = review_context(None, a.run, None, [])
                context["critical"] = result
                short = handoff(context, a.page, complete=a.all_pages)
                short["coverage"]["铜线"] = "同版离线复量"
                if a.json:
                    _print(short)
                else:
                    print(render_handoff(short))
                return 0
            if a.json:
                _print(result)
            else:
                print("离线复量", a.run, zone_summary(result["zones"]))
                if "crosstalk" in result:
                    print("串扰估算", result["crosstalk"]["summary"])
                for message in result["pending"]:
                    print("待核", message)
            return 0
        if a.trace:
            from .review_trace import pin_trace, render_trace
            if a.run is None or any((a.brief, a.finding, a.resolve, a.pins, a.compare_routing, symbol_reader)):
                raise ValueError("--trace 用于单独读取构建端点，可配 --spec、--release、--json")
            trace = pin_trace(a.run, a.trace, a.spec, a.release)
            if a.json:
                _print(trace)
            else:
                print(render_trace(trace))
            return 0
        result = review_context(a.spec, a.run, a.release, a.pins, symbol_reader)
        if a.compare_routing:
            if a.run is None:
                raise ValueError("--compare-routing 需要指定本次构建运行")
            from .review import compare_routing
            result["routingComparison"] = compare_routing(a.compare_routing, a.run)
        if a.finding or a.resolve:
            from .review import record_findings
            result["findings"] = record_findings(result, a.finding, a.resolve)
            from .iteration import save_handoff
            save_handoff(a.run)
        if a.brief:
            if a.run is None:
                raise ValueError("--brief 需要运行目录")
            from .iteration import handoff, render_handoff
            short = handoff(result, a.page, complete=a.all_pages)
            if a.json:
                _print(short)
            else:
                print(render_handoff(short))
            return 0
    except (OSError, ValueError, BadZipFile) as exc:
        print(f"评审输入有误：{exc}", file=sys.stderr)
        return 2
    if a.json:
        _print(result)
    else:
        print(render_review(result))
    if a.run is None:
        items = result["spec"]["items"] + result.get("symbols", {}).get("items", [])
        return int(any(item["level"] == "error" for item in items))
    return 0


def cmd_selftest(a) -> int:
    """不连接编辑器的自检：单元与回归测试 + 示例规格检查。"""
    import subprocess
    from .design.lint import lint, summarize
    root = Path(__file__).resolve().parents[1]
    import os
    r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(root / "tests")], cwd=root, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    tail = (r.stderr or r.stdout).strip().splitlines()
    print(f"测试：{tail[-3] if len(tail) >= 3 else ''} {tail[-1] if tail else ''}".strip())
    if r.returncode:
        print("\n".join(l for l in tail if l.startswith(("FAIL", "ERROR", "AssertionError")))[:1500])
    bad = 0
    for spec in sorted((root / "examples").glob("*/spec.json")):
        items = lint(DesignSpec.load(spec))
        bad += any(i["level"] == "error" for i in items)
        print(f"规格检查 {spec.parent.name}：{summarize(items)}")
    return 1 if r.returncode or bad else 0


def cmd_golden(a) -> int:
    """重新生成回归存档（规则有意修改后运行，并在提交说明里写明原因）。"""
    import json as _json
    from .design.route_plan import load_footprints, plan_offline
    root = Path(__file__).resolve().parents[1]
    for spec in sorted((root / "examples").glob("*/spec.json")):
        name = spec.parent.name
        fx = root / "tests" / "fixtures" / f"{name}.footprints.json"
        if not fx.exists():
            print(f"{name}：没有封装夹具 {fx.name}，跳过")
            continue
        fps, direction = load_footprints(fx)
        out = plan_offline(DesignSpec.load(spec), fps, direction, "chamfer45", 8.0)
        out.pop("pads")
        dst = root / "tests" / "golden" / f"{name}.plan.json"
        old = dst.read_text(encoding="utf-8") if dst.exists() else ""
        new = _json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
        dst.write_text(new, encoding="utf-8")
        st = out["routing"]["direct"]["stats"]
        print(f"{name}：{'未变' if old == new else '已更新'}；直连 {st['direct']}/{st['connections']}（直线 {st['straight']}）")
    # 读数据手册的存档：用本机缓存的手册与存档里的符号引脚重新解析
    from .datasheet import cache_dir, compare, extract_pins
    for g_path in sorted((root / "tests" / "golden" / "datasheets").glob("*.json")):
        g = _json.loads(g_path.read_text(encoding="utf-8"))
        pdf = cache_dir() / f"{g['lcsc']}.pdf"
        if not pdf.exists():
            print(f"{g['part']}：本机没有缓存手册，跳过（先运行 easyboard datasheet {g['lcsc']}）")
            continue
        r = extract_pins(pdf, g["package"], g["expect"], g["part"], set(g["symbolPins"]))
        sc = compare(r["pins"], g["symbolPins"])
        cov = len(set(r["pins"]) & {k.upper() for k in g["symbolPins"]}) / len(g["symbolPins"])
        newg = {**g, "method": r["method"], "coverage": round(cov, 3), "reliable": cov >= 0.6,
                "pins": {k: v["name"] for k, v in sorted(r["pins"].items(), key=lambda kv: (len(kv[0]), kv[0]))},
                "symbol": {k: sc[k] for k in ("checked", "same", "diff", "missing")}}
        changed = newg != g
        g_path.write_text(_json.dumps(newg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{g['part']}：{'已更新' if changed else '未变'}；手册与符号 {sc['same']}/{sc['checked']}")
    return 0


def cmd_evidence(a) -> int:
    """按工程和板名找最近一次通过的设计运行，保存到 docs/evidence/<示例>/。"""
    root = Path(__file__).resolve().parents[1]
    latest: dict[tuple[str, str], Path] = {}
    for path in sorted(Path(a.runs).glob("*/report.json"), reverse=True):
        run = path.parent
        # release 命令也写运行报告，只有设计闭环包含原理图回读网表。
        if not (run / "netlist.enet").is_file():
            continue
        report = json.loads(path.read_text(encoding="utf-8"))
        if report["ok"]:
            board = report["board"] if "board" in report else report["ids"]["boardName"]
            latest.setdefault((report["project"], board), run)

    for path in sorted((root / "examples").glob("*/spec.json")):
        spec = DesignSpec.load(path)
        example = path.parent.name
        run = latest.get((spec.name, spec.board_name))
        if run is None:
            print(f"{example}（{spec.name}/{spec.board_name}）：没有通过的设计运行记录")
            continue
        dest = root / "docs" / "evidence" / example
        n = copy_evidence(run, dest)
        print(f"{example}：{run.name} → {dest.relative_to(root)}（{n} 个文件）")
    return 0


EVIDENCE_FILES = ("report.md", "routing.md", "pcb_routed.png", "pcb_preview.png", "pcb_preview.md", "schematic_preview.md",
                  "routing_plan.json", "sim/sim.md", "sim/sim.cir")


def copy_evidence(run: Path, dst: Path) -> int:
    """把一次运行的验收材料拷到 dst，返回文件数。原理图单页为 schematic.png，多页为 schematic-1.png、schematic-2.png …
    （与 showcase 同名）；先删掉 dst 里上次留下的原理图图片，避免页数变化后留下旧页。"""
    import re
    import shutil
    from .digest import schematic_images
    dst.mkdir(parents=True, exist_ok=True)
    for old in dst.glob("schematic*.png"):
        if re.fullmatch(r"schematic(-\d+)?\.png", old.name):
            old.unlink()
    n = 0
    for f in EVIDENCE_FILES:
        if (run / f).exists():
            shutil.copy2(run / f, dst / Path(f).name)
            n += 1
    for src, name, _ in schematic_images(run):
        shutil.copy2(src, dst / name)
        n += 1
    # 公开材料里不带本机用户目录
    home = str(Path.home())
    for f in dst.iterdir():
        if f.suffix in (".md", ".json", ".cir"):
            t = f.read_text(encoding="utf-8")
            if home in t:
                f.write_text(t.replace(home, "~"), encoding="utf-8")
    return n


DEFAULTS = {"target_existing": "new-board", "route_style": "chamfer45", "signal_width": 8.0}
DEFAULTS_TEXT = ("默认方案：工程不存在时新建工程、已存在时在工程里新建板子（不动原有内容）；"
                 "布线风格 chamfer45（直线 + 45° 倒角）；信号线宽 8 mil（电源线按电流计算）")


def resolve_choices(a, spec: DesignSpec, exists: bool, need_target: bool = True) -> dict | int:
    """决定运行目标、布线风格、信号线宽。命令行 > 规格 > 用户 / Agent 决定。
    缺项时只问一次「自己决定还是交给 Agent 用默认方案」；被 Agent 调用且未给 --decide 时返回退出码 6。"""
    target = getattr(a, "target", None)
    style = a.route_style or spec.routing.get("style")
    width = getattr(a, "signal_width", None) or spec.routing.get("signalWidthMil")
    route = not getattr(a, "no_route", False)
    missing = [k for k, v in (("运行目标", target if (exists and need_target) else "x"),
                              ("布线风格", style if route else "x"), ("信号线宽", width)) if not v]
    decide = getattr(a, "decide", None)
    if missing and not decide:
        q = f"以下设置尚未指定：{'、'.join(missing)}。要自己决定，还是交给 Agent 用默认方案？\n{DEFAULTS_TEXT}"
        if sys.stdin.isatty():
            print(q)
            decide = "user" if input("输入 y 自己选；直接回车交给 Agent：").strip().lower() in ("y", "yes", "是") else "agent"
        else:
            print(q + "\n由 Agent 调用时：先这样问用户一次。用户交给 Agent → 加 --decide agent；"
                  "用户自己选 → 逐项询问后用 --target / --route-style / --signal-width 传入（或加 --decide user 在终端里选）。",
                  file=sys.stderr)
            return 6
    if decide == "agent":
        target = target or ("new-board" if exists else "new-project")
        style = style or DEFAULTS["route_style"]
        width = width or DEFAULTS["signal_width"]
    else:
        if exists and need_target and not target:
            choices = {"1": "new-project", "2": "new-board", "3": "modify"}
            msg = (f"工程「{spec.name}」已存在。请选择：\n  1 new-project  新建工程（需换一个 project.name）\n"
                   "  2 new-board    在该工程里新建一块板子（原有板子保留）\n  3 modify       原位修改该工程中的板子")
            if not sys.stdin.isatty():
                print(msg, file=sys.stderr)
                return 4
            print(msg)
            target = choices.get(input("输入 1/2/3：").strip())
            if not target:
                return 4
        if route and not style:
            style = ask_route_style(None)
            if not style:
                return 5
        if not width:
            if not sys.stdin.isatty():
                print("请选择信号线宽：8 或 10 mil（最低 8）", file=sys.stderr)
                return 6
            pick = input("信号线宽：输入 8 或 10（最低 8，直接回车用 8）：").strip()
            width = float(pick) if pick else DEFAULTS["signal_width"]
    if style:
        style = ask_route_style(style)  # 校验名称
        if not style:
            return 5
    if float(width) < 8:
        print(f"信号线宽 {width} mil 低于最低 8 mil", file=sys.stderr)
        return 2
    return {"target": target or "new-project", "style": style, "width": float(width), "decide": decide or "user"}


def cmd_build(a) -> int:
    from .pipeline import RunLog
    RunLog.VERBOSE = bool(getattr(a, "verbose", False))
    from .pipeline import build
    spec = DesignSpec.load(a.spec, project_name=a.project, power_pour=getattr(a, "power_pour", None))
    root = default_project_root()
    exists = bool(root and (root / spec.name / f"{spec.name}.eprj3").exists())
    if a.stage in ("route", "schematic") and a.relayout:
        print("--relayout 只适用于整板和布局", file=sys.stderr)
        return 2
    if a.stage == "route" and a.no_route:
        print("布线阶段与 --no-route 冲突", file=sys.stderr)
        return 2
    if a.stage in ("layout", "route") or (a.stage == "schematic" and exists):
        if a.target not in (None, "modify") or not exists or not spec.board_name:
            print("请指定已有工程的 project.name 和 project.board，单阶段操作原位执行", file=sys.stderr)
            return 2
        a.target = "modify"
    if a.stage in ("schematic", "layout"):
        a.no_route = True
    ch = resolve_choices(a, spec, exists)
    if isinstance(ch, int):
        return ch
    print(f"运行设置（{'Agent 默认方案' if ch['decide'] == 'agent' else '用户指定'}）：目标 {ch['target']}，"
          f"布线风格 {ch['style'] if not a.no_route else '不布线'}，信号线宽 {ch['width']:g} mil")
    if ch["target"] == "modify":  # 原位修改：原理图重画、PCB 重建覆铜并按新线宽重布信号线
        from .pipeline import modify
        report = modify(spec, EdaCli.find(a.cli), Path(a.runs), show=a.show, route_style=ch["style"], signal_width=ch["width"],
                        relayout=a.relayout, route=not a.no_route, stage=a.stage)
    else:
        report = build(spec, EdaCli.find(a.cli), Path(a.runs), show=a.show, keep_open=a.keep_open, pcb_mode=a.pcb,
                       route=not a.no_route, stage=a.stage, target_mode=ch["target"], route_style=ch["style"] or DEFAULTS["route_style"],
                       signal_width=ch["width"])
    from .digest import digest
    print("\n" + digest(Path(report["runDir"])))
    return 0 if report.get("ok") else 1


def cmd_lint(a) -> int:
    import json as _json
    from .design.lint import lint, summarize
    spec = DesignSpec.load(a.spec)
    try:
        parts = read_part_records(a.parts, spec) if a.parts else None
    except (OSError, ValueError) as exc:
        print(f"--parts: {exc}", file=sys.stderr)
        return 2
    items = lint(spec, parts)
    for i in items:
        print(f"[{i['level']:5}] {i['code']} {i['message']}")
    print(summarize(items))
    if parts is None:
        print("（加 --parts <parts.json> 可同时做器件降额核对；parts.json 由 easyboard parts --json C… 生成）")
    return 1 if any(i["level"] == "error" for i in items) else 0


def cmd_plan_pages(a) -> int:
    """用原生符号读回和构建用的同一绘图程序离线排页。"""
    from .review import read_json
    from .design.sch_draw import plan_drawing
    from .design.lint import floating_pins
    spec = DesignSpec.load(a.spec)
    if spec.layout == "manual":
        print("manual 规格已指定图面坐标。该命令用于 zones 或 pages 自动排页。", file=sys.stderr)
        return 2
    try:
        step = read_json(a.symbols)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if step.get("name") != "symbol_geometry" or step.get("ok") is not True or not isinstance(step.get("output"), dict):
        print("需要一次成功的 symbol_geometry 步骤记录。", file=sys.stderr)
        return 2
    symbols = step["output"]
    missing = [f"{p.ref} ({p.lcsc})" for p in spec.parts if p.lcsc not in symbols or
               any(k not in symbols[p.lcsc] for k in ("pins", "fullBBox", "bodyBBox"))]
    if missing:
        print("原生符号几何缺失，请取得本版料号的读回：" + "、".join(missing), file=sys.stderr)
        return 2
    geo = {p.ref: symbols[p.lcsc] for p in spec.parts}
    errors = [i for i in floating_pins(spec, geo) if i["level"] == "error"]
    if errors:
        for item in errors:
            print(item["code"], item["message"], file=sys.stderr)
        return 1
    try:
        plan = plan_drawing(spec, geo, spec.layout, spec.blocks)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    for page in plan["pages"]:
        print(f"{page['name']}  {len(page['parts'])} 个器件  " + "、".join(z["title"] for z in page["zones"]))
    print(f"共 {len(plan['pages'])} 页。离线排页完成，实际画图与网表尚须在编辑器核对。")
    return 0


def cmd_trace_span(a) -> int:
    from importlib.util import find_spec
    if find_spec("shapely") is None:
        print("量实际铜线需要 Shapely。请在安装 EasyBoard 的 Python 环境执行 python -m pip install 'shapely>=2,<3'。",file=sys.stderr)
        return 2
    from .skills.easyboard.scripts.trace_span import measure, run_readback
    try:
        result=measure(run_readback(a.run),a.net,a.start,a.end)
    except (ValueError, FileNotFoundError, KeyError) as exc:
        print(f"未取得焊盘间中心线测量：{exc}",file=sys.stderr)
        return 1
    result["source"]=str(Path(a.run)/"steps")
    result["stage"]="pcb_route 原生读回；之后的编辑器改线和制板图另核。"
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0


def cmd_trace_usb_c(a) -> int:
    from importlib.util import find_spec
    if find_spec("shapely") is None:
        print("测量需要 EasyBoard 的 cam 可选依赖。", file=sys.stderr)
        return 2
    from .skills.easyboard.scripts.trace_span import receptacle_paths, run_readback
    try:
        result = receptacle_paths(run_readback(a.run), a.connector, a.dp_end, a.dm_end)
    except (ValueError, FileNotFoundError, KeyError) as exc:
        print(f"无法测量两种插向：{exc}", file=sys.stderr)
        return 1
    print(json.dumps({**result, "run": str(a.run)}, ensure_ascii=False, indent=2))
    return int(bool(result["measurementErrors"]))


def cmd_joint(a) -> int:
    """离线联合求解。只输出位姿与铜线候选，保留输入的工程与规则。"""
    from .design.strategy import plan_native
    try:
        result = plan_native(json.loads(a.pcb.read_text(encoding="utf-8")),
                             json.loads(a.job.read_text(encoding="utf-8")))
    except (OSError, KeyError, ValueError, TypeError, ImportError) as exc:
        print(f"联合试排未完成 {exc}", file=sys.stderr)
        return 2
    _print(result)
    return 0


def cmd_plan(a) -> int:
    """离线：规格 + 封装焊盘 → 排布与完整布线计划（不连接编辑器）。用于复现、比对不同模型写的规格、回归测试。"""
    import json
    from .design.route_plan import load_footprints, plan_offline
    spec = DesignSpec.load(a.spec)
    fps, direction = load_footprints(a.footprints,a.pcb_source)
    unknown = [ref for ref, fp in fps.items() if not fp.get("lcsc") and "sourceLcsc" not in fp]
    if unknown:
        print(f"{len(unknown)} 个封装缺来源料号（含 {', '.join(unknown[:5])}），试排仅供几何比较。"
              "核对换料请用原运行 steps/*_pcb_prepare.json 和同目录上级的 spec.json。", file=sys.stderr)
    if a.compare or a.explore or a.rsi is not None:
        from .design.strategy import compare_layouts, render_comparison
        if a.stage != "all" or a.with_pads:
            raise SpecError(["候选比较同时试排和布线，--stage placement 与 --with-pads 用于单一方案"])
        if a.out:
            inputs = [a.spec, a.footprints, *a.compare]
            if a.pcb_source:
                inputs.append(a.pcb_source)
            if Path(a.out).resolve() in {Path(src).resolve() for src in inputs}:
                raise SpecError(["候选比较的 --out 需与输入文件分开"])
        data = compare_layouts(spec, fps, direction, candidates=a.compare, explore=a.explore, rsi=a.rsi,
                               style=a.route_style, width=a.signal_width)
        if a.rsi is not None:
            from .iteration import prior_plan_failure
            prior = prior_plan_failure(spec, Path(a.footprints))
            if prior:
                data["rsi"]["prior"] = prior
        if a.out:
            Path(a.out).write_text(json.dumps(data, ensure_ascii=False, indent=1)+"\n", encoding="utf-8")
        print(render_comparison(data))
        return 0  # 比较是只读诊断，方案本身的结果见每个候选。
    if a.stage == "placement":
        from .design.pcb_place import MIL
        from .design.route_plan import offline_layout
        layout, pads, verified = offline_layout(spec, fps, direction)
        result={"stage":"placement","placement":layout,"rules":verified["rules"],"ok":verified["ok"],
                "filterSpans":verified["filterSpans"],
                "boardMm":[round(n/MIL,3) for n in layout["boardMil"]],
                "scope":"基于输入封装的离线排布。更换料号后须重新读取实际封装。布线、外壳干涉及原生 DRC 另验。"}
        if "assembly" in verified:
            from .design.layout_quality import layout_quality
            result["assembly"] = verified["assembly"]
            result["quality"] = layout_quality(spec,layout,pads,verified["assembly"])
        else:
            result["scope"] += " 输入缺外形与丝印，当前只量焊盘框。"
        if a.with_pads: result["pads"]=pads
        text=json.dumps(result,ensure_ascii=False,indent=1)
        if a.out:
            Path(a.out).write_text(text+"\n",encoding="utf-8")
            print(f"离线排布写入 {a.out}，板框 {result['boardMm']} mm")
            if result["filterSpans"]:
                from .design.pcb_place import filter_summary
                print(filter_summary(result["filterSpans"]))
            if "quality" in result:
                quality = result["quality"]
                print("装配冲突组",len(result["assembly"]["groups"]),"最大连续空区",
                      f"{quality['largestSpace']['percent']}%，关键网焊盘跨度见 quality.criticalSpans")
            for row in result["rules"]:
                if not row["ok"]:
                    detail = row["detail"]
                    if isinstance(detail,list) and len(detail)>6:
                        print(row["id"],row["rule"],len(detail),"条，完整明细见输出文件。前 6 条",detail[:6])
                    else:
                        print(row["id"],row["rule"],detail)
        else:
            print(text)
        return 0 if result["ok"] else 1
    from .design.differential import PairRoutingError
    try:
        out = plan_offline(spec, fps, direction, a.route_style, a.signal_width)
    except PairRoutingError as error:
        print(f"当前排布的差分通道未通过\n{error}", file=sys.stderr)
        from .design.strategy import exploration_hint
        print(exploration_hint(error.failures), file=sys.stderr)
        return 1
    if not a.with_pads:
        out.pop("pads")
    text = json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
        st = out["routing"]["direct"]["stats"]
        w, h = (v * 0.0254 for v in out["placement"]["boardMil"])
        bad = [f"{r['id']} {r['rule']}（{r['detail']}）" for r in out["rules"] if not r["ok"]]
        edges = {p["ref"]: p["edge"] for p in out["placement"]["placements"] if p.get("edge")}
        print(f"已写入 {a.out}")
        print(f"板框 {w:.1f} × {h:.1f} mm（{w * h:.0f} mm²）；排布规则 {len(out['rules']) - len(bad)}/{len(out['rules'])} 通过"
              + (f"，不通过：{bad}" if bad else "") + (f"；连接器板边 {edges}" if edges else ""))
        print(f"器件 {len(out['placement']['placements'])}，直连 {st['direct']}/{st['connections']}"
              f"（直线 {st['straight']}），地过孔 {len(out['routing']['groundVias']['vias'])}，计划铺铜 {len(out['pours']['pours'])} 块")
        print("计划铺铜网络", sorted({p["net"] for p in out["pours"]["pours"]}), "分区与散热见 pours.regions，实铺见布线后复核")
        for net, reg in out["pours"]["regions"].items():
            for part in reg.get("groups", [reg]):
                if "excludedAnchors" in part:
                    print(f"{net} 计划铜皮缺锚点", "、".join(part["excludedAnchors"]))
        ground = out["routing"]["groundVias"]
        if ground["skipped"]:
            print("未安排地孔，核回流", "、".join(ground["skipped"]))
        if "startConflicts" in ground:
            print("同封装盘心起线间距不足", "、".join(ground["startConflicts"]),
                  "整体平移无效，见 routing.groundVias.startConflicts")
    else:
        print(text)
    return 0


def cmd_verify_netlist(a) -> int:
    from .verify.netlist import verify_netlist
    netlist = json.loads(Path(a.netlist).read_text(encoding="utf-8"))
    r = verify_netlist(netlist, DesignSpec.load(a.spec))
    _print(r)
    return 0 if r["ok"] else 1


def cmd_skills_list(a) -> int:
    from .skills_install import HOST_DIRS, bundled, host_dir
    _print({"bundled": [{"name": s["name"], "thirdParty": s["thirdParty"], "problems": s["problems"],
                         "source": str(s["source"])} for s in bundled()],
            "hosts": {h: {"user": str(host_dir(h)), "project": HOST_DIRS[h][1]} for h in HOST_DIRS}})
    return 0


def cmd_skills_validate(a) -> int:
    from .skills_install import bundled, validate
    items = [(Path(p), validate(Path(p))) for p in a.paths] if a.paths else [(s["source"], s["problems"]) for s in bundled()]
    for path, problems in items:
        print(f"{'✓' if not problems else '✗'} {path}" + ("" if not problems else "\n    - " + "\n    - ".join(problems)))
    return 0 if all(not p for _, p in items) else 1


def cmd_skills_install(a) -> int:
    from .skills_install import ALL_HOSTS, host_dir, install
    if a.dest:
        targets = [("custom", Path(a.dest).expanduser())]
    else:
        hosts = ALL_HOSTS if a.host == "all" else (a.host,)
        proj = Path(a.project_dir).expanduser() if a.project_dir else None
        targets = [(h, host_dir(h, a.scope, proj)) for h in hosts]
    ok = True
    for host, dest in targets:
        print(f"== {host}: {dest}")
        for r in install(dest, force=a.force, include_third_party=not a.no_third_party, dry_run=a.dry_run):
            print(f"   {r['name']:28} {r['status']}")
            ok = ok and not r["status"].startswith(("skipped", "dry-run: skipped"))
    if a.host == "all" and not a.dest:
        print("OpenCode 会读取 Claude Code 和 Codex 的目录，单独安装可用 --host opencode。")
    return 0 if ok else 1


def ask_route_style(style: str | None) -> str | None:
    """布线风格须由用户选择：已指定则校验；交互终端里列出各风格及影响让用户选；由 Agent 调用时返回 None（退出码 5）。"""
    from .design.routing import STYLES, describe_styles
    if style:
        if style not in STYLES:
            print(f"未知布线风格「{style}」，可选：{', '.join(STYLES)}", file=sys.stderr)
            return None
        return style
    msg = "请选择布线风格（不同风格的影响见 skills/easyboard/references/routing-guide.md）：\n" + describe_styles()
    if sys.stdin.isatty():
        print(msg)
        pick = input(f"输入 1–{len(STYLES)}：").strip()
        keys = list(STYLES)
        return keys[int(pick) - 1] if pick.isdigit() and 1 <= int(pick) <= len(keys) else None
    print(msg + "\n未指定 --route-style（规格中也没有 pcb.routing.style）。由 Agent 调用时，请先向用户说明各风格的影响并确认，"
          "再用 --route-style 重新运行。", file=sys.stderr)
    return None


def cmd_reroute(a) -> int:
    """原位重新布线：只替换已有板子上非地网络的走线与过孔，器件位置、覆铜、地过孔不变。"""
    from .design.differential import check_board
    from .design.routing import engine_params
    from .design.stackup import COPPER_LAYERS, routing_stack
    from .verify.layout import summarize_pcb_drc
    spec_for = DesignSpec.load(a.spec) if a.spec else DesignSpec.from_dict(
        {"project": {"name": a.project}, "board": {"auto": True}, "parts": [{"ref": "X1", "lcsc": "C1"}], "nets": {}})
    ch = resolve_choices(a, spec_for, exists=True, need_target=False)
    if isinstance(ch, int):
        return ch
    style = ch["style"]
    root = default_project_root()
    path = root / a.project / f"{a.project}.eprj3"
    if not path.exists():
        print(f"工程不存在：{path}", file=sys.stderr)
        return 2
    cli = EdaCli.find(a.cli)
    reuse = cli.claim(str(path))   # 复用用户窗口；清理本程序遗留的僵尸会话；工程被别的运行占用时报 PROJECT_BUSY
    with cli.session(path=str(path), headless=not a.show, keep_open=a.show or bool(reuse), reuse_id=reuse) as sess:
        info = sess.invoke("open_board_pcb", {"board": a.board}, 120000)
        args = {"pcbUuid": info["pcbUuid"]}
        if a.spec:
            args["expected"] = COPPER_LAYERS[spec_for.copper_layers]
        copper = sess.invoke("pcb_stackup", args)["copper"]
        if tuple(copper) not in COPPER_LAYERS.values():
            raise EdaError("UNSUPPORTED_STACKUP", f"重布线支持 2、4、6、8 层板，当前铜层 ID 为 {copper}")
        if len(copper) > 2 and not a.spec:
            raise EdaError("MISSING_SPEC", "多层板重布线请提供 --spec，确认参考地层和信号层")
        stack = routing_stack(len(copper), spec_for.stackup_name if a.spec else None)
        route_in = {"pourNet": a.ground, "createGround": False, "clearSignal": True, "layerStack": stack}
        plan_stats = None
        if a.spec:  # 有规格：按固定方案（直连 + 引擎）重布，与 build 相同
            from .design.direct_route import shift
            from .design.route_plan import plan_routing
            from .design.netclass import reference_ground
            from .design.slots import board_slots, routing_exclusions
            from .pipeline import clean_route_shape
            ground = reference_ground(spec_for)
            pp = sess.invoke("pcb_pads", {"pcbUuid": info["pcbUuid"]}, 120000)
            from .design.ground import retained_pad_contacts
            for clash in retained_pad_contacts(pp["pads"],pp["lines"],ground):
                print(f"保留的 {ground} 铜线 {clash['line']} 在层 {clash['layer']} 的端点"
                      f" ({clash['x']}, {clash['y']}) mil 落在 {clash['pad']} ({clash['net']}) 焊盘中心。"
                      "移动器件后须一起重接旧地引线及过孔；按规格重排的副本可用 build --target modify --relayout。", file=sys.stderr)
            box = pp["outline"]
            pads = {r_: {**c, "pads": [{**q, "x": q["x"] - box[0], "y": q["y"] - box[1]} for q in c["pads"]]} for r_, c in pp["pads"].items()}
            lines = [{**l, "x0": l["x0"] - box[0], "y0": l["y0"] - box[1], "x1": l["x1"] - box[0], "y1": l["y1"] - box[1]}
                     for l in pp["lines"] if l["net"] == ground]
            vias = [{**v, "x": v["x"] - box[0], "y": v["y"] - box[1]} for v in pp["vias"] if v["net"] == ground]
            board_mil = box[2] - box[0], box[3] - box[1]
            slots, notes = board_slots(pads, sess.invoke("fp_slots", args, 180000))
            for note in notes:
                print(note, file=sys.stderr)
            route_in["slotExclusions"] = routing_exclusions(slots, box[:2])
            rp = plan_routing(spec_for, pads, board_mil, style, ch["width"], make_ground=False,
                              existing_lines=lines, existing_vias=vias, slots=slots)
            shift(rp["direct"], box[0], box[1])
            route_in.update({
                "pourNet": rp["groundNet"], "engine": rp["engine"], "fallbackEngine": rp["fallbackEngine"],
                "tracks": [{k: t[k] for k in ("net", "layer", "width", "points")} for t in rp["direct"]["tracks"]],
                "signalVias": [{**v, "x": v["x"] + box[0], "y": v["y"] + box[1]} for v in rp["direct"]["vias"]],
                "holeMil": rp["groundVias"]["holeMil"], "diameterMil": rp["groundVias"]["diameterMil"],
            })
            plan_stats = rp["direct"]["stats"]
        else:
            from .design.slots import board_slots, routing_exclusions
            pp = sess.invoke("pcb_pads", {"pcbUuid": info["pcbUuid"]}, 120000)
            holes, notes = board_slots(pp["pads"], sess.invoke("fp_slots", {"pcbUuid": info["pcbUuid"]}, 180000))
            for note in notes:
                print(note, file=sys.stderr)
            route_in["slotExclusions"] = routing_exclusions(holes)
            print("未给 --spec：只按网络名推断地网络，所有连接交给布线引擎，线宽用引擎默认值", file=sys.stderr)
            route_in["engine"] = engine_params(style, [a.ground], [])
        from .pipeline import route_job_budgets
        per_job, request_ms = route_job_budgets(len(copper), 2 if route_in.get("fallbackEngine") else 1)
        route_in["timeoutMs"] = per_job
        r = sess.invoke("pcb_route", route_in, request_ms)
        if a.spec:
            clean_route_shape(sess, r, rp, pads, board_mil, (box[0], box[1]))
            from .pipeline import apply_local_zones
            apply_local_zones(sess, r, rp, spec_for, info["pcbUuid"], Path("runs"), pp["pads"], box)
        si = None
        if a.spec:
            from .design.critical import inspect_copper
            pcb = sess.invoke("pcb_pads", {"pcbUuid": info["pcbUuid"], "critical": True,
                                          "signalIntegrity": bool(spec_for.differential_pairs)}, 120000)
            from .design.assembly import body_boxes
            pcb["bodies"] = body_boxes(sess.invoke("fp_slots", {"pcbUuid": info["pcbUuid"]}, 180000))
            from .pipeline import read_native_networks
            read_native_networks(sess, spec_for, pcb, info["pcbUuid"], [p for p in r["fills"] if "priority" in p])
            if rp["engine"].get("nativePairs"):
                from .design.native_checks import native_pair_notes
                pcb["nativePairNotes"] = list(native_pair_notes(r["steps"]))
            physical = inspect_copper(spec_for, pcb)
            physical["nativeNetworks"] = pcb["nativeNetworks"]
            if spec_for.differential_pairs:
                si = check_board(spec_for, pcb)
    drc = summarize_pcb_drc(r.get("drc"))
    result = {"board": info, "style": style, "steps": [{k: x.get(k) for k in ("name", "ok", "ms", "error")} for x in r["steps"]],
              "direct": plan_stats, "stats": r.get("stats"), "drc": drc, "saved": r.get("saved")}
    if a.spec:
        if "crosstalk" in physical:
            physical["crosstalk"] = {"summary": physical["crosstalk"]["summary"]}
        result["critical"] = physical
    if si is not None:
        result["signalIntegrity"] = si
    if "shape" in r:
        result["shape"] = r["shape"]
    _print(result)
    return int(bool(drc.get("byCategory")) or (si is not None and not si["ok"]))


def _utf8_console() -> None:
    """Windows 控制台默认 GBK 等编码，打印 ✓、≈ 等字符会出错；统一改成 UTF-8（无法编码的字符替换）。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            if (stream.encoding or "").lower().replace("-", "") != "utf8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    try:  # 被终止（SIGTERM）时也走 with 语句的退出流程，关闭本次打开的编辑器会话，不留僵尸会话
        import signal
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    except (ValueError, AttributeError, OSError):
        pass
    ap = argparse.ArgumentParser(prog="easyboard", description="嘉立创 EDA 设计 Agent 工具")
    ap.add_argument("--cli", help="嘉立创 EDA 可执行文件路径（默认自动查找）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor", help="排查嘉立创打不开 / 连不上：客户端、环境、连接、窗口、工程目录（--fix 自动修复）")
    p.add_argument("--fix", action="store_true", help="自动修复：没运行就启动客户端；在后台运行却没有窗口就新开窗口")
    p.add_argument("--restart", action="store_true", help="客户端卡住时正常停止并重启（没有用户打开的窗口时才执行）")
    p.add_argument("--json", action="store_true", help="输出原始连接信息")
    p.set_defaults(fn=cmd_doctor)
    sub.add_parser("window", help="编辑器在后台运行却没有窗口时，新开一个窗口并置前").set_defaults(fn=cmd_window)

    p = sub.add_parser("parts", help="按立创 C 编号核对器件（每个料号一行）")
    p.add_argument("lcsc", nargs="+", help="立创编号；加 --search 时为搜索关键字")
    p.add_argument("--json", action="store_true", help="输出完整参数")
    search = p.add_mutually_exclusive_group()
    search.add_argument("--search", action="store_true", help="按关键词搜索，跨词合并料号查询")
    search.add_argument("--native-batch", action="store_true", help="直接调用嘉立创 batchSearchDevices（实验性）")
    p.add_argument("--limit", type=int, default=15, help="--search 每个关键字最多列几个")
    p.set_defaults(fn=cmd_parts)

    p = sub.add_parser("common", help="常用器件表（已核对，基础库优先）：common R 4.7k、common C 10u --min-v 16、common TVS；不给参数列出类别")
    p.add_argument("kind", nargs="?", help="类别：R C LED D ZD TVS ESD NMOS PMOS NPN PNP XTAL FB L F J SW OPAMP CMP REF IF MEM BAT OPTO NTC BUZ")
    p.add_argument("value", nargs="?", help="数值，如 4.7k、4k7、100n、10u、8M")
    p.add_argument("--package", help="封装，如 0402、0603")
    p.add_argument("--text", help="型号或参数里包含的文字，如 SS34、C0G")
    p.add_argument("--min-v", type=float, help="最低额定电压（电容）")
    p.add_argument("--basic", action="store_true", help="只要基础库")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_common)

    p = sub.add_parser("fab", help="嘉立创工艺取值：两层 / 四层 / 六层 / 八层的 DRC 规则、加工能力、EasyBoard 取值与默认叠层")
    p.add_argument("layers", nargs="?", type=int, choices=(2, 4, 6, 8))
    p.set_defaults(fn=cmd_fab)

    p = sub.add_parser("pins", help="查器件符号的引脚号与引脚名（写规格用；pinNames 以手册为准）")
    p.add_argument("lcsc", nargs="+")
    p.set_defaults(fn=cmd_pins)

    p = sub.add_parser("sim", help="电源网络仿真（ngspice）：电压、稳压器余量与功耗、LED 电流、电阻功耗、电容耐压")
    p.add_argument("spec")
    engines = p.add_mutually_exclusive_group()
    engines.add_argument("--lceda-panel", action="store_true", help="发送额定工作点网表到原工程已打开的官方 NGspice 面板，结果在面板核对")
    engines.add_argument("--lceda-extension", type=Path, metavar="DIR", help="用 Node.js 本地运行指定的可信官方 NGspice 扩展目录内的 WASM，自动核对结果")
    p.add_argument("--symbols", type=Path, help="与 --parts 合用的原生 NN_symbol_geometry.json，按料号复核二极管和 MOS 的方向")
    p.add_argument("--parts", help="按料号的 parts.json 或同版成功的 NN_resolve_parts.json；省略时查询编辑器")
    p.add_argument("--out", help="输出目录（默认 runs/<时间>-<工程>-sim）")
    p.add_argument("--runs", default="runs")
    p.set_defaults(fn=cmd_sim)

    p = sub.add_parser("circuit", help="基本电路模板：list / show 名称 / add 规格 名称 参数=值 … / power vin=5 vout=3.3 current_ma=300")
    p.add_argument("action", choices=("list", "show", "add", "power"))
    p.add_argument("rest", nargs="*")
    p.set_defaults(fn=lambda a: cmd_circuit(_circuit_args(a)))

    p = sub.add_parser("calc", help="硬件计算器：buck / derate / ecap-life / deadtime / i2c-pullup / adc-source（list 列出，参数写成 名=值，如 vin=200 fsw=100k）")
    p.add_argument("name", nargs="?")
    p.add_argument("params", nargs="*")
    p.set_defaults(fn=cmd_calc)

    p = sub.add_parser("datasheet", help="读数据手册引脚表（本地解析，不上传），与符号比对；可把引脚名写入规格")
    p.add_argument("lcsc")
    p.add_argument("--package", help="封装（默认取立创封装名，如 LQFP48）")
    p.add_argument("--part", help="料号（默认取立创型号，用于多型号表选列）")
    p.add_argument("--spec", help="把用到的引脚名写入该规格的 pinNames")
    p.add_argument("--ref", help="配合 --spec：器件位号，如 U1")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_datasheet)

    p = sub.add_parser("boards", help="列出工程中的板子；--delete 删除指定板子（须用户同意）")
    p.add_argument("--project", required=True)
    p.add_argument("--delete", nargs="+", metavar="板子名", help="删除这些板子及只属于它们的原理图与 PCB（不可撤销，先征得用户同意）")
    p.set_defaults(fn=cmd_boards)

    p = sub.add_parser("inspect", help="只读查看板子 PCB 现状（走线、过孔、覆铜、DRC）")
    p.add_argument("--project", required=True)
    p.add_argument("--board", required=True)
    p.add_argument("--net", nargs="+", default=[], help="按网络读回铜线、长度、等长组和规则")
    p.add_argument("--json", action="store_true", help="输出原生网络分配、飞线端点和同层覆铜优先级")
    p.set_defaults(fn=cmd_inspect)

    p = sub.add_parser("preview3d", help="打开嘉立创原生 3D 预览或导出 PNG")
    p.add_argument("--project", required=True)
    p.add_argument("--board", required=True)
    p.add_argument("--view", choices=("iso", "top", "bottom"), default="iso")
    p.add_argument("--out", type=Path, help="导出到新的 PNG 文件，省略则保留预览窗口")
    p.set_defaults(fn=cmd_preview3d)

    p = sub.add_parser("release", help="发版核对：导出并核对 Gerber / BOM / 坐标文件 / IPC 网表（缺层、立创编号、位号、板框、扩展库、过孔压焊盘），下单文件写到运行目录 release/")
    p.add_argument("--project", required=True)
    p.add_argument("--board", required=True)
    p.add_argument("--spec", help="设计规格（可选；给了才核对 BOM 的立创编号与 PCB 网表是否与规格一致）")
    p.add_argument("--runs", default="runs", help="运行记录目录")
    p.add_argument("--verbose", action="store_true")
    p.set_defaults(fn=cmd_release)

    p = sub.add_parser("showcase", help="生成展示网页（GitHub Pages）：从运行目录与说明文件生成 docs/showcase/<slug>/，并更新首页")
    p.add_argument("run", nargs="?", help="运行目录（不给只重建首页）")
    p.add_argument("--meta", help="说明文件 JSON：slug、title、wish（用户原话）、model、host、stats 等")
    p.add_argument("--site", default="docs", help="网站目录（默认 docs，GitHub Pages 从 main 分支 /docs 发布）")
    p.set_defaults(fn=cmd_showcase)
    p = sub.add_parser("summary", help="把运行结果压成十几行（默认最近一次运行）")
    p.add_argument("run", nargs="?", help="运行目录")
    p.add_argument("--board", help="取该板子最近一次运行")
    p.add_argument("--runs", default="runs")
    p.set_defaults(fn=cmd_summary)

    p = sub.add_parser("review", help="整理独立评审的规格、网表引脚和同版发版证据，按需记录问题")
    p.add_argument("run", nargs="?", type=Path, help="本次构建运行目录；省略时读取规格草案")
    p.add_argument("--spec", type=Path, help="设计规格")
    p.add_argument("--release", type=Path, help="单独导出的 release 目录")
    p.add_argument("--compare-routing", type=Path, metavar="上次运行", help="比较同一块板的两次布线 DRC，或配 --recheck-copper 对比原生板局部串扰")
    p.add_argument("--pins", nargs="+", default=[], metavar="位号", help="展开指定器件的引脚")
    p.add_argument("--trace", nargs="+", metavar="位号或位号.脚号", help="只查实际引脚、同网端点、铜线与同版 IPC")
    symbols = p.add_mutually_exclusive_group()
    symbols.add_argument("--read-symbols", action="store_true", help="草案阶段从编辑器只读获取本批料号的符号")
    symbols.add_argument("--symbols", nargs="+", type=Path, metavar="步骤 JSON", help="草案阶段使用已有 symbol_geometry 记录")
    p.add_argument("--json", action="store_true")
    p.add_argument("--brief", action="store_true", help="只读接续同一 PCB 的故障、未复测项与本版专项检查")
    p.add_argument("--recheck-copper", action="store_true", help="原生 .epcb2/.epro2 检查线形并估算局部串扰，或用构建目录原始回读和规格复量铜线，可配 --brief 分页，不改历史报告")
    p.add_argument("--page", type=int, default=1, help="短评审页码，每页 6 条")
    p.add_argument("--all-pages", action="store_true", help="配合 --brief 在一次复核中列出全页待办，公共摘要只显示一次")
    p.add_argument("--finding", nargs=2, metavar=("KEY", "问题"), action="append", default=[], help="记录本次独立评审发现")
    p.add_argument("--resolve", nargs=2, metavar=("KEY", "证据"), action="append", default=[], help="记录本版复测依据，后续改版重新复核")
    p.set_defaults(fn=cmd_review)

    sub.add_parser("selftest", help="不连接编辑器的自检：测试 + 示例规格检查").set_defaults(fn=cmd_selftest)
    sub.add_parser("golden", help="重新生成回归存档（规则有意修改后）").set_defaults(fn=cmd_golden)
    p = sub.add_parser("evidence", help="把各示例板最近一次通过的运行结果拷到 docs/evidence")
    p.add_argument("--runs", default="runs")
    p.set_defaults(fn=cmd_evidence)

    p = sub.add_parser("build", help="按设计规格跑完整设计闭环")
    p.add_argument("spec")
    p.add_argument("--project", help="覆盖规格中的工程名（只能包含字母、数字和中划线）")
    p.add_argument("--runs", default="runs", help="运行记录目录")
    p.add_argument("--pcb", choices=["rules", "autolayout"], default="rules", help="PCB 排布：规则排布（默认）或编辑器自动布局（对照）")
    p.add_argument("--stage", choices=("board", "schematic", "layout", "route"), default="board",
                   help="整板（默认）、仅原理图、仅布局、仅布线。单阶段均核对电气，保留上游设计，不自动发版")
    p.add_argument("--no-route", action="store_true", help="不做覆铜与自动布线")
    p.add_argument("--route-style", help="布线风格：chamfer45 / orthogonal / free45 / free90（不指定时按 --decide 决定）")
    p.add_argument("--signal-width", type=float, help="信号线宽 mil，可选 8 或 10 等，最低 8（默认 8 或规格 pcb.routing.signalWidthMil）")
    p.add_argument("--decide", choices=["user", "agent"], help="未指定的设置由谁决定：user 逐项选择，agent 用默认方案")
    p.add_argument("--target", choices=["new-project", "new-board", "modify"],
                   help="工程已存在时必须与用户确认：新建工程 / 在已有工程中新建板子 / 原位修改")
    p.add_argument("--show", action="store_true", help="用可见窗口运行（默认隐藏窗口）")
    p.add_argument("--keep-open", action="store_true", default=None, help="结束后保留编辑器窗口")
    p.add_argument("--verbose", action="store_true", help="每步打印完整摘要（默认一行短摘要，完整内容在 report.md）")
    p.add_argument("--power-pour", choices=("auto", "off"), help="电源铺铜策略：auto 按规则判断（默认）/ off 电源一律走线")
    p.add_argument("--relayout", action="store_true", help="原位修改（--target modify）时重新排布 PCB：保留器件对象，重做板框、覆铜与布线")
    p.set_defaults(fn=cmd_build)

    p = sub.add_parser("plan-pages", help="用已有原生符号几何离线检查原理图分页及各块尺寸")
    p.add_argument("spec", type=Path)
    p.add_argument("--symbols", required=True, type=Path, help="原生构建的 NN_symbol_geometry.json")
    p.set_defaults(fn=cmd_plan_pages)
    p = sub.add_parser("trace-span",help="从一次原生 build 的 PCB 铜线量两个实际焊盘间的同网长度和过孔")
    p.add_argument("run",type=Path)
    p.add_argument("net")
    p.add_argument("start",help="起点位号.焊盘编号")
    p.add_argument("end",help="终点位号.焊盘编号")
    p.set_defaults(fn=cmd_trace_span)

    p = sub.add_parser("trace-usb-c", help="量 Type-C 母座两个插向至下一个器件的 D+/D− 铜线及镜像脚间短接线")
    p.add_argument("run", type=Path)
    p.add_argument("connector", help="使用标准 A6/B6、A7/B7 触点编号的母座位号")
    p.add_argument("dp_end", help="D+ 所接的下一个器件焊盘")
    p.add_argument("dm_end", help="D− 所接的下一个器件焊盘")
    p.set_defaults(fn=cmd_trace_usb_c)

    p = sub.add_parser("plan-joint", help="原生 PCB 联合试排，按板框、扇出、成组铜线、参考面和配长选择位姿与路径")
    p.add_argument("pcb",type=Path,help="pcb_pads 实板回读 JSON，移走拟重布的铜段后作为输入")
    p.add_argument("job",type=Path,help="绝对 mil 的范围、间距、可动位置、扇出与完整路线备选，见 strategy.plan_native")
    p.set_defaults(fn=cmd_joint)

    p = sub.add_parser("plan", help="离线算出排布与布线计划（不连接编辑器），同样输入得到同样结果")
    p.add_argument("spec")
    p.add_argument("--compare", nargs="+", type=Path, default=[], metavar="SPEC", help="用同一封装比较候选规格的排布、差分和地孔，--out 写比较明细")
    p.add_argument("--rsi", type=int, metavar="N", help="与 --explore 同用，按差分失败反馈累计试排，至多 N 个自动候选，保留原规格")
    p.add_argument("--explore", nargs="+", default=[], metavar="REF", help="离线试转指定的可动器件，固定板框可试对齐相邻两站，仅输出方案")
    p.add_argument("--pcb-source", type=Path, help="只读同板 .epcb2 的内嵌外形和丝印，与原生 pcb_prepare 同用")
    p.add_argument("--footprints", required=True, help="封装焊盘：tests/fixtures/*.footprints.json 或运行目录 steps/*_pcb_prepare.json")
    p.add_argument("--stage", choices=("all","placement"), default="all", help="仅比较摆位用 placement；默认包括完整布线计划")
    p.add_argument("--route-style", default="chamfer45")
    p.add_argument("--signal-width", type=float, default=8.0)
    p.add_argument("--out", help="写入文件（默认打印）")
    p.add_argument("--with-pads", action="store_true", help="同时输出各焊盘绝对坐标")
    p.set_defaults(fn=cmd_plan)

    p = sub.add_parser("lint", help="检查设计规格的缺漏与不规范之处（不连接编辑器）；给 --parts 时同时做器件降额核对")
    p.add_argument("spec")
    p.add_argument("--parts", help="器件参数 JSON（easyboard parts --json C… 的输出）；核对器件降额与晶振配套参数")
    p.set_defaults(fn=cmd_lint)

    p = sub.add_parser("verify-netlist", help="核对导出的网表与设计规格")
    p.add_argument("netlist")
    p.add_argument("spec")
    p.set_defaults(fn=cmd_verify_netlist)

    p = sub.add_parser("reroute", help="原位重新布线：只替换已有板子的信号走线，器件、覆铜、地过孔不变")
    p.add_argument("--project", required=True, help="工程名（客户端默认工程目录下）")
    p.add_argument("--board", required=True, help="板子名称")
    p.add_argument("--route-style", help="布线风格（不指定时按 --decide 决定）")
    p.add_argument("--signal-width", type=float, help="信号线宽 mil，最低 8")
    p.add_argument("--decide", choices=["user", "agent"], help="未指定的设置由谁决定：user 逐项选择，agent 用默认方案")
    p.add_argument("--spec", help="设计规格（用于识别电源网络以加宽线宽，可选）")
    p.add_argument("--ground", default="GND", help="铺铜的地网络名，不参与布线")
    p.add_argument("--show", action="store_true", help="用可见窗口运行")
    p.set_defaults(fn=cmd_reroute)

    sk = sub.add_parser("skills", help="列出或安装随包的 Agent Skill").add_subparsers(dest="skills_cmd", required=True)
    sk.add_parser("list", help="列出随包 Skill 与支持的宿主").set_defaults(fn=cmd_skills_list)
    p = sk.add_parser("validate", help="按 Agent Skills 通用约定检查 Skill 格式")
    p.add_argument("paths", nargs="*", help="Skill 目录；省略时检查随包的全部 Skill")
    p.set_defaults(fn=cmd_skills_validate)
    from .skills_install import HOST_DIRS
    p = sk.add_parser("install", help="安装到 Claude Code、Codex、OpenCode 或 DeepSeek Harness")
    p.add_argument("--host", choices=[*HOST_DIRS, "dsh", "all"], default="claude-code",
                   help="宿主，dsh 是 deepseek-harness 的别名")
    p.add_argument("--scope", choices=["user", "project"], default="user", help="用户级或项目级目录")
    p.add_argument("--project-dir", help="--scope project 时的工程目录（默认当前目录）")
    p.add_argument("--dest", help="自定义 skills 目录（其他 Agent 宿主用，忽略 --host/--scope）")
    p.add_argument("--force", action="store_true", help="先备份不同内容的目录或旧符号链接，再安装")
    p.add_argument("--no-third-party", action="store_true", help="只装本项目的 Skill")
    p.add_argument("--dry-run", action="store_true", help="只显示将要执行的操作")
    p.set_defaults(fn=cmd_skills_install)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except SpecError as e:
        print(e, file=sys.stderr)
        return 2
    except EdaError as e:
        print(f"EDA 错误 {e}", file=sys.stderr)
        if getattr(a, "fn", None) is not cmd_doctor:
            print("排查：运行 easyboard doctor --fix（自动启动客户端、新开窗口；会逐项说明原因）", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
