"""运行结果摘要：把运行目录里的大量 JSON 压成十几行，供模型与人快速判断，减少读取的内容。

只读 report.json 与失败步骤的 JSON，不读其他大文件。每行限长，失败步骤给出关键细节（最多 5 条）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

WIDTH = 110


def _cut(s: str, n: int = WIDTH) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def schematic_images(run_dir: Path) -> list[tuple[Path, str, str]]:
    """运行目录里的原理图图片：单页为 schematic.png，多页为 schematic_png/ 下按页序排列的各页。
    返回 [(源文件, 对外文件名, 说明)]：只有一页时叫 schematic.png，多页时叫 schematic-1.png、schematic-2.png …"""
    files = list(run_dir.glob("schematic.png")) + sorted(
        (run_dir / "schematic_png").glob("*.png"),
        key=lambda p: [int(part) if part.isdecimal() else part for part in re.split(r"(\d+)", p.name)],
    )
    if len(files) == 1:
        return [(files[0], "schematic.png", "原理图")]
    return [(src, f"schematic-{i}.png", f"原理图第 {i} 页") for i, src in enumerate(files, start=1)]


def latest_run(root: Path, board: str | None = None) -> Path | None:
    runs = sorted((p for p in root.iterdir() if (p / "report.json").exists()), key=lambda p: p.name, reverse=True) if root.exists() else []
    for p in runs:
        if not board:
            return p
        try:
            r = json.loads((p / "report.json").read_text(encoding="utf-8"))
        except ValueError:
            continue
        if board in (r.get("board"), (r.get("ids") or {}).get("boardName")):
            return p
    return None


def _step_file(run: Path, name: str) -> Path | None:
    hits = sorted(run.glob(f"steps/*_{name}.json"))
    return hits[-1] if hits else None


def _route_job_notes(error: str) -> list[str]:
    """只摘要当前作业自己返回的日志；百分数不能说明排队、死锁或另一块板占用。"""
    match=re.search(r'：(?=\{"(?:status|jobId)":)',error)
    if match is None: return []
    try:
        job,_=json.JSONDecoder().raw_decode(error[match.end():])
    except json.JSONDecodeError as exc:
        return [f"  当前作业日志在第 {exc.pos} 个字符处无法解析，请检查该步骤原始记录"]
    rows=job.get("log",{}).get("logs",[])
    if not rows: return []
    start=rows[0]["at"]
    latest=rows[-1]
    out=[f"  当前作业最后一条原生日志在第 {round((latest['at']-start)/1000)} 秒，{_cut(latest['message'],110)}"]
    rounds=[m for row in rows if (m:=re.search(r"\bnet round (\d+) open (.+)",row["message"]))]
    if rounds:
        m=rounds[-1]
        out.append(f"  第 {m[1]} 轮仍开放的网络 {_cut(m[2],180)}")
    clusters=list(dict.fromkeys(m[1] for row in rows if (m:=re.search(r"\bcluster (\S+) no solution",row["message"]))))
    if clusters: out.append("  原生局部寻路无解的网络 "+_cut("、".join(clusters),150))
    return out


def _details(run: Path, step: dict) -> list[str]:
    """失败步骤的关键细节。"""
    f = _step_file(run, step["name"])
    out = [f"  错误：{_cut(step.get('error') or step.get('summary') or '', 200)}"]
    if not f:
        return out
    record = json.loads(f.read_text(encoding="utf-8"))
    o = record.get("output") or {}
    if step["name"] == "verify_netlist":
        for m in (o.get("mismatch") or [])[:5]:
            out.append(f"  网络 {m.get('net')}：{m.get('problem')} {_cut(m.get('detail'), 60)}")
        for k in ("missing", "unexpected", "wrongPart", "unexpectedParts"):
            for m in (o.get(k) or [])[:3]:
                out.append(f"  {k}：{_cut(m, 90)}")
    elif step["name"] in ("pcb_route", "pcb_reroute", "pcb_stitch"):
        if isinstance(record.get("error"),str):
            out.extend(_route_job_notes(record["error"]))
        drc = o.get("drc") or {}
        for v in (drc.get("violations") or [])[:5] if isinstance(drc, dict) else []:
            objects = [str(v[k]) for k in ("object1","object2") if v.get(k)]
            identity = " / ".join(objects) if objects else "焊盘编号待核"
            out.append(f"  DRC {v.get('type')} {identity} @({v.get('x')}, {v.get('y')}) mil")
        if isinstance(o.get("drc"), list):  # pcb_route 的分组树
            def walk(n, acc):
                if isinstance(n, dict):
                    if "errorType" in n and len(acc) < 5:
                        e = (n.get("explanation") or {}).get("errData") or {}
                        acc.append(f"  DRC {n['errorType']}：{(n.get('obj1') or {}).get('typeName')} {(n.get('obj1') or {}).get('suffix')}"
                                   f" / {(n.get('obj2') or {}).get('typeName', '')} {(n.get('obj2') or {}).get('suffix', '')} @{e.get('position')}")
                    for x in n.get("list", []) or []:
                        walk(x, acc)
                elif isinstance(n, list):
                    for x in n:
                        walk(x, acc)
            acc: list[str] = []
            walk(o["drc"], acc)
            out += [_cut(x, 160) for x in acc]
        miss = (o.get("directKept") or {}).get("missing") or []
        if miss:
            out.append(f"  直连线段缺失：{_cut(miss, 120)}")
    elif step["name"] == "release":
        for i in [x for x in (o.get("items") or []) if x.get("level") == "error"][:5]:
            out.append(f"  {i['code']} {_cut(i['message'], 150)}")
    elif step["name"] == "plan_routing":
        error = record.get("error",step.get("error",""))
        if error:
            out.extend("  "+row for row in error.splitlines())
        footprint_step=_step_file(run,"pcb_prepare")
        if footprint_step:
            out.append("  封装和电气连接保持时，可调整候选规格的摆位，再离线比较所有已声明差分对："
                       f'easyboard plan "<候选规格路径>" --footprints "{footprint_step}" --out "<候选布线计划路径>"。'
                       "布线计划只给出几何候选，实际槽孔、铺铜和 DRC 在原生工程复核。")
    elif step["name"] == "check_pcb":
        for r in (o.get("rules") or []):
            if not r.get("ok"):
                out.append(f"  规则 {r['id']} {r['rule']}：{_cut(r.get('detail'), 60)}")
        footprint_step=_step_file(run,"pcb_prepare")
        if footprint_step:
            out.append("  未换料时可用本次真实封装离线复核候选排布，无需重新画原理图："
                       f'easyboard plan "<候选规格路径>" --footprints "{footprint_step}" --stage placement')
    elif step["name"] == "lint":
        for i in (o or [])[:5]:
            if i.get("level") == "error":
                out.append(f"  {i['code']} {_cut(i['message'], 100)}")
    elif isinstance(o, dict) and o.get("traceback"):
        out.append("  " + _cut(o["traceback"].strip().splitlines()[-1], 150))
    return out


def digest(run: Path) -> str:
    r = json.loads((run / "report.json").read_text(encoding="utf-8"))
    board = r.get("board") or (r.get("ids") or {}).get("boardName")
    sim=r.get("simulation")
    verdict="✓ 流程完成" if r.get("ok") else "✗ 流程未完成"
    if r.get("stage") in ("schematic", "layout", "route"):
        label = {"schematic": "原理图", "layout": "布局", "route": "布线"}[r["stage"]]
        verdict = f"仅{label}（未发版） · " + verdict
    if sim and sim["ok"] is False:
        verdict += "，仿真有未通过项" if sim["failed"] else "，仿真未取得验证结果"
    lines=[f"{verdict}  工程 {r.get('project')}  板子 {board}  运行目录 {run}"]
    if sim and sim["ok"] is False:
        lines.extend("  "+message for message in sim["failed"])
        if sim.get("error"):lines.append("  仿真执行异常 "+str(sim["error"]))
    if "critical" in r:
        if "crosstalk" in r["critical"]:
            lines.append("  串扰估算 " + r["critical"]["crosstalk"]["summary"])
        pending = r["critical"]["pending"]
        lines.append(f"  专项待核 {len(pending)} 项")
        lines.extend("  专项待核 · " + issue for issue in pending[:3])
        lines.append("  实际铜线与装配候选见 critical.json，原生回读见 critical-copper.json")
    uuid = r.get("ids", {}).get("pcbUuid")
    if uuid:
        lines.insert(1, f"  恢复未修项与同板复测记录  easyboard review {run} --brief")
        from .review import review_history
        for key, issue in review_history(run.resolve(), uuid).items():
            lines.append(f"  {issue['state']} · {key} · {issue['issue']}")
    failed = [s for s in r.get("steps", []) if not s.get("ok")]
    done = [s["name"] for s in r.get("steps", []) if s.get("ok")]
    lines.append(f"步骤 {len(done)}/{len(r.get('steps', []))} 通过" + (f"；失败：{failed[0]['name']}" if failed else ""))
    mm = r.get("boardMm")                       # 汇报必含：板框尺寸、丝印隐藏的位号（SKILL「汇报」）
    if mm:
        lines.append(f"  板框：{mm[0]:g} × {mm[1]:g} mm（{mm[0] * mm[1]:.0f} mm²）")
    silk = r.get("silk")
    if silk is not None:
        lines.append("  丝印位号：" + (f"放不下而隐藏 {silk['hidden']}（装配以坐标文件为准）" if silk.get("hidden") else "全部放上")
                     + (f"；读回核对问题 {silk['problems']}" if silk.get("problems") else ""))
    key = {s["name"]: s for s in r.get("steps", [])}
    for name in ("lint", "floating_pins", "pin_names", "verify_netlist", "datasheet_pins", "derating", "simulate",
                 "pcb_stackup", "check_pcb", "plan_routing", "pcb_route", "pcb_reroute", "pcb_stitch",
                 "differential_check", "pcb_silk", "via_in_pad", "release"):
        if name in key and key[name].get("ok"):
            lines.append(f"  {name}: {_cut(key[name].get('summary', ''))}")
    if "schematicDrc" in r:
        drc = r["schematicDrc"]
        if "raw" in drc:
            lines.append(f"  原理图 DRC 待核 {drc['raw']}")
        elif drc["errors"]:
            lines.append(f"  原理图 DRC 有 {drc['errors']} 处错误 {drc['byTypeRule']}")
    if r.get("pcbDrc") is not None:
        cats = r["pcbDrc"].get("byCategory")
        if isinstance(cats,dict):
            lines.append(f"  PCB DRC：{cats if cats else '0 个错误'}")
        else:
            lines.append("  PCB DRC：缺少原生分类结果，尚未确认")
    for s in failed[:1]:
        lines.append(f"失败步骤 {s['name']}：")
        lines += _details(run, s)
        lines.append(f"  详情：{_step_file(run, s['name'])}")
    files = ["report.md", "netlist.enet", "schematic.png", "schematic_png/", "sim/sim.md",
             "pcb_preview.md", "routing.md", "pcb_routed.png", "release/"]
    lines.append("文件：" + "、".join(name for name in files if (run / name).exists()))
    return "\n".join(lines)
