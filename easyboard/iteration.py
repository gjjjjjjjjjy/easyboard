"""从同一 PCB 的已有运行与独立评审记录重建短上下文交接。只读。"""
from pathlib import Path
from .review import compare_routing, drc_groups, read_json, review_history, review_context


def _concise(value, limit=135):
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[:limit-1] + "…"


def reference_vias(result):
    """短交接列出孔位及同轮布线证据。"""
    from .review import reference_sites
    sites = result["referenceSites"] if "referenceSites" in result else reference_sites(result)
    if not sites:
        return ""
    parts = []
    for site in sites[:6]:
        x,y = site["xyMm"]
        spot = "含中心" if site["centerSamples"] else "线边"
        layers = site.get("endpointLayers")
        ends = "，线端层" + "/".join(map(str, layers)) if layers else ""
        parts.append(f"{site['net']}@{x:g},{y:g}（参考层{site['layer']}，{spot}{ends}）")
    extra = sum(s.get("seenAfterRouting") is True and s.get("inRouteRequest") is False for s in sites)
    note = f" · {extra} 个孔在原生布线后已有，未列入预布孔，核对邻网换层" if extra else ""
    return f"参考地缺口同区孔 {len(sites)} 个，mm " + "、".join(parts) + note


def prior_plan_failure(spec, footprints: Path):
    """在可选试排里带回这份封装所属运行的失败证据。其他规格只复用几何。"""
    if footprints.parent.name != "steps" or not footprints.name.endswith("_pcb_prepare.json"):
        return
    run = footprints.parent.parent
    if not (run/"report.json").is_file():
        return
    report = read_json(run/"report.json")
    if report.get("specSha256") != spec.fingerprint or report.get("ok") is not False:
        return
    failed = [step for step in report["steps"] if step["ok"] is False]
    feedback = dict(run=run.name, failed=[step["name"] for step in failed])
    if failed:
        feedback["issue"] = _concise(failed[-1].get("summary", failed[-1]["name"]))
    else:
        feedback["issue"] = _concise(report.get("error", "上次运行中断"))
    if ("differential_check" in feedback["failed"] and (run/"critical-copper.json").is_file()
            and (run/"spec.json").is_file()):
        from .review import recheck_copper
        check = recheck_copper(run)
        if "differentialRecheck" in check:
            result = check["differentialRecheck"]
            feedback["differentialRecheckOk"] = result["ok"]
            if result["referenceSites"]:
                feedback["referenceVias"] = reference_vias(result)
    return feedback


def measured_route(directory, name):
    steps = list((directory/"steps").glob(f"*_{name}.json"))
    if len(steps) != 1:
        return False
    out = read_json(steps[0]).get("output")
    return isinstance(out, dict) and isinstance(out.get("drc"), list)


def final_inspection(run, report):
    """取最后一次 PCB 写入之后、当前板上独立读回的原生 DRC。"""
    steps = report.get("steps", [])
    for index in range(len(steps), 0, -1):
        name = steps[index-1]["name"]
        if name == "pcb_inspect":
            path = run / "steps" / f"{index:02d}_pcb_inspect.json"
            if not path.is_file():
                return "缺检查原件"
            record = read_json(path)
            args, result = record.get("input"), record.get("output")
            if not isinstance(args, dict) or args.get("pcbUuid") != report["ids"]["pcbUuid"]:
                return "检查对象待核"
            if isinstance(result, dict) and result.get("ready") is True:
                drc = result.get("drc")
                if isinstance(drc, dict) and type(drc.get("errors")) is int and drc["errors"] >= 0:
                    return str(drc["errors"])
            return "未取得原生结果"
        if name in {"pcb_import","pcb_clear","pcb_prepare","pcb_apply","pcb_outline","pcb_autolayout",
                    "pcb_repour","pcb_route","pcb_reroute","pcb_stitch","pcb_silk","pcb_shape","pcb_local_zones"}:
            break


def recent_routing(reports):
    """两次都按同一原生阶段取数，跳过其间仅画原理图或只导出文件的运行。"""
    current, report = reports[-1]

    def routed(record):
        return any(step["name"] in ("pcb_route", "pcb_reroute") for step in record.get("steps", []))

    if routed(report):
        for directory, record in reversed(reports[:-1]):
            if record.get("project") == report.get("project") and routed(record):
                return compare_routing(directory, current, automatic=True)


def route_progress(comparison):
    """相同网络也可能在不同位置出错。无定位证据的条目只计数。"""
    from collections import Counter
    delta = dict(previous=Path(comparison["beforeFile"]).parent.parent.name,
                 before=0, after=0, repeated=[], added=[], cleared=[], unlocated=0)
    for row in comparison["rows"]:
        def locations(side):
            observed = Counter()
            for issue in row[side]:
                delta[side] += 1
                pos = issue["editorPosition"]
                xy = (pos["x"],pos["y"]) if isinstance(pos,dict) and "x" in pos and "y" in pos else None
                pins = tuple(issue["pads"])
                if xy is None and not pins:
                    delta["unlocated"] += 1
                else:
                    observed[pins,xy] += 1
            return observed

        a, b = locations("before"), locations("after")
        for key, counts in (("repeated", a & b), ("added", b-a), ("cleared", a-b)):
            for (pins,xy), count in counts.items():
                delta[key].append(dict(category=row["category"], nets=row["nets"], group=row["group"],
                                       pads=list(pins), editorPosition=xy, count=count))
    return delta


def routing_advice(delta):
    def targets(rows):
        by_net = {}
        for issue in rows:
            name = "/".join(issue["nets"]) if issue["nets"] else issue["group"]
            by_net.setdefault(name, set()).update(issue["pads"])
        return "、".join(" ".join([net, *sorted(pads)[:3]]) for net,pads in list(by_net.items())[:3])

    text = [f"原生布线 DRC {delta['before']}→{delta['after']}"]
    if delta["unlocated"]:
        text.append("部分记录缺焊盘与位置，逐项核实")
    if delta["cleared"]:
        text.append("本轮未见 " + targets(delta["cleared"]))
    if delta["added"]:
        text.append("新增或移位 " + targets(delta["added"]) + "，复核受影响回路")
    if delta["repeated"]:
        text.append("重复 " + targets(delta["repeated"]) + "，查局部出线与障碍")
    return " · ".join(text)


def retained_layout(context, run):
    """修改前和布线失败时对照实板。量出需要重排的对象，保留已有布局的决定权。"""
    from .design.critical import placement_changes
    from .design.netclass import reference_ground
    from .design.spec import DesignSpec

    draft = context.get("spec")
    if draft and draft["state"] == "different":
        spec = DesignSpec.load(Path(draft["path"]))
        if spec.name != context["project"] or spec.board_name != context["board"]:
            return
    elif "critical" not in context and (run/"spec.json").is_file():
        spec = DesignSpec.load(run/"spec.json")
    else:
        return
    if (run/"critical-copper.json").is_file():
        observed = read_json(run/"critical-copper.json")
    elif "pcb_pads" in context["steps"]:
        step = read_json(Path(context["steps"]["pcb_pads"]))
        if not step["ok"]:
            return
        observed = step["output"]
    else:
        return
    changes = placement_changes(spec, observed)
    if changes is None:
        yield "缺板框原点，核对实际坐标"
        return
    reasons = []
    if changes:
        reasons.append(f"位置差异 {len(changes)} 件 " + " ".join(sorted(changes)[:8]))
    ground = reference_ground(spec)
    if ground:
        prev = {f"{ref}.{pad['num']}" for ref, part in observed["pads"].items()
                for pad in part["pads"] if pad["net"] == ground}
        new = sorted(set(spec.nets[ground]) - prev)
        if new:
            reasons.append(f"新增主地端点 {len(new)} 个 " + " ".join(new[:6]))
    if reasons:
        yield ("modify 保留布局与地孔。授权重排用 --relayout，局部修改复核地回路。" + "，".join(reasons))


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
    comparison = context["routingComparison"] if "routingComparison" in context else recent_routing(reports)
    delta = route_progress(comparison) if comparison is not None else None
    checks = {}
    for directory, record in reports:
        for step in record.get("steps", []):
            key = step["name"]
            if key not in ("verify_netlist","simulate","derating","floating_pins","pin_names","datasheet_pins",
                           "schematic_check","check_pcb","pcb_route","pcb_reroute","pcb_stitch","differential_check","release") and directory != run:
                continue
            if key in ("pcb_route", "pcb_reroute") and "byCategory" in record.get("pcbDrc", {}):
                # 两种入口均重测本板原生 DRC。只有实际布线步骤才会更新前一条布线诊断。
                other = "pcb_reroute" if key == "pcb_route" else "pcb_route"
                if other in checks and measured_route(directory, key):
                    checks[key] = checks.pop(other)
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
    # 同轮失败在步骤、结构化结果、实铜复量中各出现一次。只有完整匹配的明细才合并。
    repeated = set()
    failure = checks.get("differential_check")
    integrity = checks.get("signalIntegrity")
    if failure and integrity and failure["run"] == integrity["run"]:
        si = integrity["issue"]
        issues = [(msg, msg) for msg in si.get("problems", [])]
        issues.extend((f"{pair['name']}：{msg}", f"{pair['name']} {msg}")
                      for pair in si.get("pairs", []) for msg in pair.get("problems", []))
        summary = "；".join(text for text, _ in issues)
        if issues and summary == failure["issue"]:
            del checks["signalIntegrity"]
            if failure["run"] == run.name and _concise(summary) == summary:
                repeated = {"差分复量 " + detail for _, detail in issues}
    items = []
    def add(kind, key, issue, source, **details):
        items.append(dict(kind=kind, key=_concise(key, 42), issue=_concise(issue), source=source, **details))
    if "spec" in context and context["spec"]["state"] != "matched":
        add("版次", "spec", "工作规格与运行快照未确认一致，先核对改动", run.name)
    for hint in retained_layout(context, run):
        add("布局", "modify", hint, run.name)
    for note in report.get("schematicOverlaps", {}).get("pending", []):
        add("原理图待核", "schematic_check", note, run.name)
    for key, row in sorted(checks.items(), key=lambda it: it[1]["run"], reverse=True):
        state = "失败" if row["run"] == run.name else "未复测"
        if row["count"] > 1:
            advice = "" if delta and key in ("pcb_route", "pcb_reroute") else "，确认同因再换方法"
            state += f"（步骤×{row['count']}{advice}）"
        if key == "pcb_stitch":
            directory = run.parent/row["run"]
            artifacts = list((directory/"steps").glob("*_pcb_stitch.json"))
            if len(artifacts) == 1:
                raw = read_json(artifacts[0]).get("output")
                if isinstance(raw, dict) and isinstance(raw.get("drc"), dict):
                    issues = raw["drc"].get("violations", [])
                    if issues:
                        names = sorted({str(v["object1"]) for v in issues if v.get("object1")})
                        add(state, key, f"缝合后 DRC 明细 {len(issues)} 项 {' '.join(names)}", row["run"])
                        path = directory/"routing_plan.json"
                        if path.is_file():
                            ground = read_json(path).get("groundVias", {})
                            skipped = ground.get("skipped", [])
                            if skipped:
                                add(state, key, f"计划未打地孔 {' '.join(skipped)}，按实铜逐脚查回流", row["run"])
                            conflicts = ground.get("startConflicts", {})
                            if conflicts:
                                add(state, key, f"同封装盘心起线间距不足 {' '.join(conflicts)}，整体平移无效", row["run"])
                        continue
        if key in ("pcb_route", "pcb_reroute"):
            steps = list((run.parent/row["run"]/"steps").glob(f"*_{key}.json"))
            if len(steps) == 1:
                raw = read_json(steps[0]).get("output")
                if isinstance(raw, dict) and isinstance(raw.get("drc"), list) and raw["drc"]:
                    for (category, nets, group), errors in drc_groups(raw["drc"], steps[0]).items():
                        pins = sorted({p for e in errors for p in e["pads"]})
                        target = "、".join(nets) if nets else group
                        add(state, key, f"{category} ×{len(errors)} · {target} {' '.join(pins)}", row["run"])
                    continue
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
        if row["state"] == "本版已复测":
            continue
        prior = {"previousEvidence": _concise(row["evidence"])} if row["state"] == "改版待复测" else {}
        add(row["state"], key, row["issue"], row["run"], **prior)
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
                if key == "critical" and message in repeated:
                    continue
                pending[message] = key
    for message in context.get("assemblyNotes", []) if "check_pcb" not in checks else []:
        if message not in pending:
            pending[message] = "assembly"
    # 先展示可改变设计的依据，避免封装提醒和长度复查把关键回路挤到后页。
    def priority(item):
        message = item[0]
        if any(token in message for token in ("覆铜优先级", "条飞线", "差分分配冲突", "固定位置与实板", "按信号布线", "未声明差分", "未读到主地实铺", "未读到电源实铺", "超过 ", "低于 1 oz")):
            return 0
        if any(token in message for token in ("禁铺覆盖", "复核穿越", "其他层/网")):
            return 1
        return 2
    for message, key in sorted(pending.items(), key=priority):
        add("专项待核", key, message, run.name)
    if "critical" not in report:
        for directory, old in reversed(reports[:-1]):
            if "critical" in old:
                add("改版待复测", "critical", f"上次布线有 {len(old['critical']['pending'])} 条专项待核，本轮尚未取得铜线复测", directory.name)
                break
    # 每类先展示一条，避免大量同类间距问题把未解的电气发现挤出首页。
    order = {"版次":0, "中断":1, "待修复":2, "改版待复测":3, "专项待核":4, "未覆盖":5, "下单包":6}
    groups = {}
    for item in items:
        groups.setdefault(item["kind"], []).append(item)
    kinds = sorted(groups, key=lambda kind: order.get(kind, 1))
    items = [row for kind in kinds for row in groups[kind][:1]]
    items.extend(row for kind in kinds for row in groups[kind][1:])
    size = 6
    pages = max(1, (len(items)+size-1)//size)
    if page > pages:
        raise ValueError(f"共有 {pages} 页")
    stage = report.get("stage", "board")
    coverage = {}
    for name in ("simulation", "derating", "pcbCheck", "signalIntegrity", "release"):
        if name in report:
            coverage[name] = "通过" if report[name].get("ok") is True else "未通过或缺结果"
    if "loadCoverage" in context:
        from .sim import coverage_summary
        coverage["负载"] = coverage_summary(context["loadCoverage"])
    elif report.get("simulation", {}).get("ok") is True:
        coverage["负载"] = "缺分项覆盖，查 sim/sim.md"
    critical = context.get("critical", {})
    if "crosstalk" in critical:
        coverage["串扰估算"] = critical["crosstalk"]["summary"]
    if "differentialRecheck" in critical:
        coverage["signalIntegrity"] = "同版复量通过" if critical["differentialRecheck"]["ok"] else "同版复量有差异"
        holes = reference_vias(critical["differentialRecheck"])
    else:
        holes = reference_vias(report.get("signalIntegrity", {}))
    if holes:
        coverage["回流"] = holes
    spans = critical.get("usbSpans", [])
    if spans:
        worst = max(spans, key=lambda row: row["planarSkewMm"])
        coverage["USB"] = (f"{len(spans)} 路候选，最大平面差 {worst['planarSkewMm']} mm "
                           f"{worst['port']}.{worst['face']}→{worst['candidate']}，核终点")
    windows = critical.get("clockWindows", [])
    if windows:
        coverage["晶振框投影"] = "、".join(f"{w['ref']} 其他层/网 {len(w['projectedTracks'])} 组" for w in windows)
    zones = critical.get("zones", {})
    if "observedPower" in zones:
        from .design.physical_zones import zone_summary
        coverage["分区"] = zone_summary(zones)
    elif zones:
        coverage["分区"] = "历史记录，按需 --recheck-copper"
    inspected = final_inspection(run, report)
    if inspected is not None:
        coverage["DRC"] = inspected
    elif "pcbDrc" in report and "byCategory" in report["pcbDrc"]:
        routed = any(step["name"] == "pcb_stitch" or
                     (step["name"] in ("pcb_route", "pcb_reroute") and measured_route(run, step["name"]))
                     for step in report["steps"])
        label = "DRC" if routed or "routing" in report else "布线前 DRC"
        coverage[label] = str(sum(report["pcbDrc"]["byCategory"].values()))
    coverage["铜线"] = "已回读" if "critical" in report else "缺本轮专项回读"
    if "layoutQuality" in report:
        quality=report["layoutQuality"]
        coverage["最大空区"] = f"{quality['largestSpace']['percent']}%"
    filters = report.get("pcbCheck", {}).get("filterSpans")
    if filters:
        from .design.pcb_place import filter_summary
        coverage["滤波"] = filter_summary(filters)
    return dict(run=run.name, pcbUuid=uuid, stage=stage, coverage=coverage, total=len(items), page=page, pages=pages,
                **({"routeProgress":delta} if delta else {}),
                reviewed=sum(r["state"] == "本版已复测" for r in findings.values()),
                issues=items if complete else items[(page-1)*size:page*size])


def render_handoff(data):
    lines = [f"{data['run']} · PCB {data['pcbUuid']} · {data['stage']}"]
    if data["page"] == 1:
        lines.append(" · ".join(f"{k} {v}" for k,v in data["coverage"].items()))
        if "routeProgress" in data and (data["routeProgress"]["before"] or data["routeProgress"]["after"]):
            lines.append(routing_advice(data["routeProgress"]))
    lines.append(f"待办 {data['total']} · 本版已记录复测 {data['reviewed']} · 第 {data['page']}/{data['pages']} 页")
    for n,row in enumerate(data["issues"]):
        if n and n % 6 == 0:
            lines.append(f"第 {1+n//6}/{data['pages']} 页")
        source = "" if row["source"] == data["run"] else f" · {row['source']}"
        lines.append(f"{row['kind']} {row['key']} · {row['issue']}{source}")
        if "previousEvidence" in row:
            lines.append(f"  上次依据 {row['previousEvidence']}，请用本版原件复测")
    if data["page"] < data["pages"] and len(data["issues"]) < data["total"]:
        lines.append(f"沿用原命令，页码改为 --page {data['page']+1}")
    if data["page"] == 1:
        lines.append("按同版原件核对复测依据与未覆盖工况。")
    return "\n".join(lines)


def save_handoff(run, *, announce=False):
    """短上下文宿主可直接读同一份交接，原始记录仍是依据。"""
    run = Path(run)
    report = read_json(run/"report.json")
    if not report.get("ids",{}).get("pcbUuid"):
        return
    context = review_context(None,run,None,[])
    short = handoff(context,complete=True)
    (run/"handoff.md").write_text(render_handoff(short)+"\n",encoding="utf-8")
    if announce and "routeProgress" in short:
        delta = short["routeProgress"]
        if delta["before"] or delta["after"]:
            print(routing_advice(delta))
