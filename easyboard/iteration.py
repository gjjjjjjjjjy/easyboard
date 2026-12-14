"""从同一 PCB 的已有运行与独立评审记录重建短上下文交接。只读。"""
from pathlib import Path
from .review import read_json, review_history, review_context


def _concise(value, limit=135):
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[:limit-1] + "…"


def handoff(context, page=1, *, complete=False):
    run = Path(context["run"])
    uuid = context["pcbUuid"]
    if not uuid:
        raise ValueError("缺 PCB 编号，请指定原板的构建目录")
    if page < 1:
        raise ValueError("页码从 1 开始")
    reports = []
    for path in sorted(run.parent.glob("*/report.json")):
        if path.parent.name > run.name:
            continue
        r = read_json(path)
        if r.get("ids", {}).get("pcbUuid") == uuid:
            reports.append((path.parent, r))
    last, report = reports[-1]
    if last != run:
        raise ValueError("当前运行与指定 PCB 不一致")
    checks = {}
    for directory, record in reports:
        for step in record.get("steps", []):
            key = step["name"]
            if key not in ("verify_netlist","simulate","derating","floating_pins","pin_names","datasheet_pins",
                           "schematic_check","check_pcb","pcb_route","pcb_stitch","differential_check","release") and directory != run:
                continue
            if step["ok"]:
                checks.pop(key, None)
            else:
                count = checks[key]["count"] + 1 if key in checks else 1
                checks[key] = dict(run=directory.name, count=count, issue=step.get("summary", key))
        for key in ("simulation", "derating", "signalIntegrity", "release"):
            if key not in record:
                continue
            item = record[key]
            if item.get("ok") is True:
                checks.pop(key, None)
            else:
                checks[key] = dict(run=directory.name, count=1, issue=item)
    items = []
    def add(kind, key, issue, source):
        items.append(dict(kind=kind, key=_concise(key, 42), issue=_concise(issue), source=source))
    if "spec" in context and context["spec"]["state"] != "matched":
        add("版次", "spec", "工作规格与运行快照未确认一致，先核对改动", run.name)
    for key, row in sorted(checks.items(), key=lambda it: it[1]["run"], reverse=True):
        state = "失败" if row["run"] == run.name else "未复测"
        if row["count"] > 1:
            state += f"×{row['count']}，换方法"
        if key == "check_pcb":
            steps = list((run.parent/row["run"]/"steps").glob("*_check_pcb.json"))
            if steps:
                output = read_json(steps[0]).get("output", {})
                for group in output.get("assembly",{}).get("groups",[]):
                    pair = group["worst"]
                    add("成组重排", "P6b", f"{group['count']} 对，先看 {pair['a']}–{pair['b']}，关联 {group['refs']}", row["run"])
                problems = [(item["id"], item["detail"]) for item in output.get("rules", []) if not item["ok"]]
                if problems:
                    for rule, detail in problems:
                        for item in detail if isinstance(detail, list) else [detail]:
                            add(state, rule, item, row["run"])
                    continue
        add(state, key, row["issue"], row["run"])
    if report.get("ok") is False and not any(c["run"] == run.name for c in checks.values()):
        add("中断", "build", report.get("error", "本次流程没有完成"), run.name)
    findings = review_history(run, uuid)
    for key, row in findings.items():
        if row["state"] != "本版已复测":
            add(row["state"], key, row["issue"], row["run"])
    for key in ("pinNamesUnverified", "derating"):
        if key == "derating":
            missing = [entry[0] for entry in report.get(key,{}).get("skipped",[])]
        else:
            missing = sorted(report.get(key,{}))
        if missing:
            add("未覆盖", key, f"{len(missing)} 件待核，见 report.json 的 {key}，包括 {missing[:6]}", run.name)
    if report.get("release",{}).get("ok") and "release" not in context:
        add("下单包", "release", "只有导出状态，需指定同版 release 目录并核对原件", run.name)
    if "release" in context:
        evidence = context["release"]
        if evidence["state"] != "matched" or evidence["missing"] or evidence.get("errors"):
            add("下单包", "release", [evidence["state"], evidence["missing"], evidence.get("errors")], run.name)
    pending = {}
    for key in ("critical", "releaseCritical"):
        if key in context:
            for message in context[key]["pending"]:
                pending[message] = key
    for message in context.get("assemblyNotes", []) if "check_pcb" not in checks else []:
        if message not in pending:
            pending[message] = "assembly"
    for message, key in pending.items():
        add("专项待核", key, message, run.name)
    if "critical" not in report:
        for directory, old in reversed(reports[:-1]):
            if "critical" in old:
                add("改版待复测", "critical", f"上次布线有 {len(old['critical']['pending'])} 条专项待核，本轮尚未取得铜线复测", directory.name)
                break
    order = {"版次":0, "待修复":1, "改版待复测":2, "中断":3, "专项待核":5, "未覆盖":6, "下单包":7}
    items.sort(key=lambda row:order.get(row["kind"],4))
    size = 6
    pages = max(1, (len(items)+size-1)//size)
    if page > pages:
        raise ValueError(f"共有 {pages} 页")
    stage = report.get("stage", "board")
    coverage = {}
    for name in ("simulation", "derating", "pcbCheck", "signalIntegrity", "release"):
        if name in report:
            coverage[name] = "通过" if report[name].get("ok") is True else "未通过或缺结果"
    if "pcbDrc" in report and "byCategory" in report["pcbDrc"]:
        label = "DRC" if "routing" in report else "布线前 DRC"
        coverage[label] = str(sum(report["pcbDrc"]["byCategory"].values()))
    coverage["铜线"] = "已回读" if "critical" in report else "缺本轮专项回读"
    if "layoutQuality" in report:
        quality=report["layoutQuality"]
        coverage["最大空区"] = f"{quality['largestSpace']['percent']}% · 详见 layout-quality.json"
    return dict(run=run.name, pcbUuid=uuid, stage=stage, coverage=coverage, total=len(items), page=page, pages=pages,
                reviewed=sum(r["state"] == "本版已复测" for r in findings.values()),
                issues=items if complete else items[(page-1)*size:page*size])


def render_handoff(data):
    lines = [f"{data['run']} · PCB {data['pcbUuid']} · {data['stage']}",
             "处理顺序  首次编程、供电安全与满载 → 装配与分区 → 禁区与高速回流 → 同版复测及交付",
             "应有结构缺失须改设计。证据缺失先查原件。命令成功仅说明本次检查范围。",
             " · ".join(f"{k} {v}" for k,v in data["coverage"].items()),
             f"待办 {data['total']} · 本版已记录复测 {data['reviewed']} · 第 {data['page']}/{data['pages']} 页"]
    for n,row in enumerate(data["issues"]):
        if n and n % 6 == 0:
            lines.append(f"第 {1+n//6}/{data['pages']} 页")
        lines.append(f"{row['kind']} {row['key']} · {row['issue']} · {row['source']}")
    if data["page"] < data["pages"] and len(data["issues"]) < data["total"]:
        lines.append(f"继续用 --brief --page {data['page']+1}，详细数据见相应运行的步骤文件和评审记录")
    lines.append("已记录复测仅代表评审填写了依据。交付仍须核对同版原始产物和未覆盖工况。")
    return "\n".join(lines)


def save_handoff(run):
    """短上下文宿主可直接读同一份交接，原始记录仍是依据。"""
    run = Path(run)
    report = read_json(run/"report.json")
    if not report.get("ids",{}).get("pcbUuid"):
        return
    context = review_context(None,run,None,[])
    short = handoff(context,complete=True)
    (run/"handoff.md").write_text(render_handoff(short)+"\n",encoding="utf-8")
