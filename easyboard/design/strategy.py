"""在原规格和同一套封装上试排。比较实际结果，只返回给设计者复核的改动。"""
from __future__ import annotations

import json

from .differential import PairRoutingError
from .pcb_place import MIL, edge_kind
from .route_plan import offline_layout, plan_routing
from .spec import DesignSpec, SpecError


def plan_native(pcb, job):
    """Solve a local native PCB window using absolute mil and GeoJSON polygons.

    Readback plus actual boundary (with holes), courtyards, rule clearances and
    permitted locations. Alternative tracks may be from any router.
    """
    from shapely.geometry import shape
    from .joint import JointPlan, Feature

    spacing = {tuple(sorted(k.split("/"))):v for k,v in job["spacing"].items()}
    bodies = {r:(row["layer"],shape(row["polygon"])) for r,row in job["bodies"].items()}
    obstacles = [Feature("keepout",row["layer"],"",shape(row["polygon"]),0,row["name"])
                 for row in job.get("keepouts", [])]
    references = {int(layer):shape(region) for layer,region in job.get("references",{}).items()}
    plan = JointPlan(pcb,shape(job["boundary"]),spacing=spacing,edge=job["edge"],
                     via_pitch=job["viaPitch"],poses=job["poses"],body_gap=job["bodyGap"],
                     bodies=bodies,keepouts=obstacles,references=references,antipad=job.get("antipad"))
    for key in ("escape","link","pair","offer","match"):
        for request in job.get(key, []):
            getattr(plan,key)(**request)
    return plan.solve()


def exploration_hint(blocked):
    """同一器件牵涉多段时提示联动影响，不推断它一定可以移动。"""
    from collections import Counter
    counts = Counter(ref for issue in blocked
                     for ref in {pin.split(".")[0] for side in issue["pins"] for pin in side})
    common = sorted(ref for ref, count in counts.items() if count > 1)
    if common:
        return f"多段共同涉及 {'、'.join(common)}。若可调整，原命令加 --explore {common[0]} 离线试排，可选 --rsi 6 连续试排，也可 --compare 候选.json。"
    return "原命令可加 --compare 候选.json 对比实排，或 --explore 可动位号 离线试排。"


def _changes(a, b):
    """标出另行核对的条件。允许不同的设计策略并列。"""
    domains = {
        "工程或板名": ("name","board_name"),
        "板框或叠层": ("board_mm","board_auto","board_margin","copper_layers","stackup_name"),
        "连接或器件": ("nets","parts","no_connect","pin_names"),
        "电源": ("power","net_props"),
        "布线条件": ("routing",),
    }
    return [name for name, fields in domains.items() if any(getattr(a,k)!=getattr(b,k) for k in fields)]


def _geometry(plan, pads):
    return (plan["boardMil"], {ref: (p["x"], p["y"], p["rotation"]) for ref, p in pads.items()})


def _evaluate(spec, fps, direction, style, width, measured=None):
    plan, pads, check = offline_layout(spec, fps, direction)
    # 同一次 RSI 只改变摆位。语义不同的自拟方案独立算，排布检查每次都做。
    if measured is not None:
        geometry = _geometry(plan, pads)
        for pose, pairs, rules, previous in measured:
            if pose == geometry and pairs == plan["decapPairs"] and rules == check["rules"]:
                return previous, plan, pads
    row = dict(placement=[r for r in check["rules"] if not r["ok"]], blocked=[],
               native=[p.name for p in spec.differential_pairs if p.router == "native"])
    try:
        route = plan_routing(spec, pads, tuple(plan["boardMil"]), style, width, placement=plan)
    except PairRoutingError as exc:
        row["blocked"] = exc.failures
    else:
        ground = route["groundVias"]
        row.update(skipped=ground["skipped"], startConflicts=sorted(ground.get("startConflicts", {})),
                   toEngine=route["direct"]["stats"]["toEngine"])
    if measured is not None:
        measured.append((geometry, plan["decapPairs"], check["rules"], row))
    return row, plan, pads


def _align(ref, issues, pads):
    """两侧都有走廊障碍的中间器件，按两站实盘中点提出另一种摆位。"""
    def center(names):
        lands = []
        for name in names:
            owner, num = name.split(".")
            matching = [p for p in pads[owner]["pads"] if str(p["num"]) == num]
            if len(matching) != 1:
                return None
            lands.append(matching[0])
        return [(lands[0][k] + lands[1][k])/2 for k in ("x", "y")]

    offsets = []
    for issue in issues:
        if issue["kind"] not in ("corridor", "space"):
            continue
        stations = list(zip(*issue["pins"]))
        for here, there in (stations, stations[::-1]):
            if any(pin.split(".")[0] != ref for pin in here) or any(pin.split(".")[0] == ref for pin in there):
                continue
            a, b = center(here), center(there)
            if a is not None and b is not None:
                offsets.append([v-u for u,v in zip(a,b)])
    if len(offsets) == 2:
        return [round((pads[ref][k] + (a+b)/2) / MIL, 4)
                for k,a,b in zip(("x","y"), *offsets)]


def _variant(spec, ref, hint):
    data = json.loads(spec.input_json)
    data.setdefault("pcb", {}).setdefault("placement", {}).setdefault(ref, {}).update(hint)
    return DesignSpec.from_dict(data)


def _tap_positions(spec, ref, pads, issues):
    """端点支线受阻时，按实盘偏移试摆支线器件。主线端点和支线长度上限保持原值。"""
    blocked = {issue["pair"] for issue in issues if issue["kind"] == "tap"}
    for pair in spec.differential_pairs:
        tap = pair.tap
        if pair.name not in blocked or tap is None:
            continue
        owner, pin = tap.pin.split(".")
        host, num = tap.at.split(".")
        if owner != ref or host == ref:
            continue
        source = [p for p in pads[ref]["pads"] if str(p["num"]) == pin]
        target = [p for p in pads[host]["pads"] if str(p["num"]) == num]
        if len(source) != 1 or len(target) != 1:
            continue
        pos = [(pads[ref][k] + target[0][k] - source[0][k]) / MIL for k in ("x", "y")]
        for dx, dy in ((1,0), (-1,0), (0,1), (0,-1)):
            yield [round(pos[0] + dx*tap.max_mm, 4), round(pos[1] + dy*tap.max_mm, 4)]


def _next_moves(spec, fps, movable, pads, issues):
    """只调整受阻段的端点。对齐沿用上一步实测的焊盘中心。"""
    involved = {pin.split(".")[0] for issue in issues for side in issue["pins"] for pin in side}
    for ref in movable:
        if ref not in involved:
            continue
        angle = pads[ref]["rotation"]
        if not spec.board_auto and edge_kind(ref, fps[ref], spec.pcb_placement.get(ref, {})) is None:
            for xy in _tap_positions(spec, ref, pads, issues):
                yield ref, dict(atMm=xy, rotation=angle)
            target = _align(ref, issues, pads)
            if target is not None:
                x,y = (round(pads[ref][k]/MIL, 4) for k in ("x", "y"))
                for xy in (target, [target[0], y], [x, target[1]]):
                    if any(abs(a-b)*MIL > .05 for a,b in zip(xy, (x,y))):
                        yield ref, dict(atMm=xy, rotation=angle)
        for turn in (180, 90, 270):
            yield ref, dict(rotation=(angle+turn) % 360)


def _advance(previous, row):
    """按同一对的实际规划阶段决定下一轮起点，保留所有旁支结果供模型另选。"""
    if "errors" in row or row["placement"] or row["conditions"]:
        return False
    before = {f["pair"]: f for f in previous["blocked"]}
    after = {f["pair"]: f for f in row["blocked"]}
    if after.keys() - before.keys():
        return False
    advanced = len(after) < len(before)
    for name, issue in after.items():
        last = before[name]
        if issue["kind"] == "tap" and last["kind"] != "tap":
            advanced = True  # 此时两极主线都已排通
        elif (last["kind"] == "orientation" and issue["pins"] == last["pins"]
              and issue["kind"] in ("space", "corridor")):
            advanced = True  # 脚序冲突解除，尚需验证走廊空间
        elif (issue["kind"], issue["pins"]) != (last["kind"], last["pins"]):
            return False
    return advanced


def _iterate(spec, fps, pads, original, movable, budget, trial, cases):
    """局部 RSI 只在内存里累计实排有进展的变动，单次调用内记住已试动作。"""
    from .critical import critical_paths
    paths = critical_paths(spec)
    unresolved = [net for net,item in paths["usb"].items() if not item["declared"]]
    progress = dict(limit=budget, trials=0, steps=[], change={}, unassigned=unresolved,
                    pairConflicts=paths["pairConflicts"])
    current = original
    tested = [spec.pcb_placement]
    while current["blocked"]:
        for ref, hint in _next_moves(spec, fps, movable, pads, current["blocked"]):
            change = dict(progress["change"])
            change[ref] = {**change.get(ref, {}), **hint}
            candidate = _variant(spec, ref, hint)
            if candidate.pcb_placement in tested:
                continue
            if progress["trials"] == budget:
                progress["stop"] = "试排次数用完，差分仍受阻"
                return progress
            tested.append(candidate.pcb_placement)
            progress["trials"] += 1
            measured = trial(candidate, f"RSI {progress['trials']} · {ref}", change)
            row = cases[-1]
            if measured is None or measured[ref]["rotation"] != hint["rotation"]:
                continue
            if row["arrangement"] == 0 or not _advance(current, row):
                continue
            progress["steps"].append(len(cases)-1)
            progress["change"] = change
            spec, current, pads = candidate, row, measured
            break
        else:
            progress["stop"] = "可动端点未取得进一步进展，差分仍受阻"
            return progress
    if current["placement"]:
        progress["stop"] = "排布仍有冲突"
    elif not any(p.router == "planned" for p in spec.differential_pairs):
        progress["stop"] = "没有已声明的预布差分对"
    elif current["skipped"] or current["startConflicts"]:
        progress["stop"] = "差分已规划，仍有地孔待核"
    else:
        progress["stop"] = "预布差分规划完成"
    return progress


def compare_layouts(spec, fps, direction, *, candidates=(), explore=(), rsi=None, style="chamfer45", width=8.0):
    """默认独立比较。显式给出 RSI 预算时才让试排结果引导后续动作。"""
    movable = list(dict.fromkeys(explore))
    if rsi is not None and (rsi < 1 or not movable):
        raise SpecError(["--rsi 需要正整数试排次数及 --explore 指定的可动位号"])
    for ref in movable:
        if ref not in fps:
            raise SpecError([f"--explore 找不到器件 {ref}"])
    measured_trials = [] if rsi is not None else None
    original, plan, pads = _evaluate(spec, fps, direction, style, width, measured_trials)
    board, positions = _geometry(plan, pads)
    cases = []
    arrangements = [(board, positions)]

    def trial(candidate, label, change):
        row = dict(label=label, change=change, conditions=_changes(spec, candidate))
        cases.append(row)
        try:
            result, layout, measured = _evaluate(candidate, fps, direction, style, width,
                                                  measured_trials if change else None)
        except SpecError as error:
            row["errors"] = error.problems
            return
        geometry = _geometry(layout, measured)
        if geometry not in arrangements:
            arrangements.append(geometry)
        moved = sorted(ref for ref, pose in geometry[1].items() if pose != positions[ref])
        row.update(result, arrangement=arrangements.index(geometry), moved=moved)
        if geometry[0] != board:
            row["boardMm"] = [round(v/MIL, 3) for v in geometry[0]]
        row["actual"] = {ref:dict(atMm=[round(measured[ref][k]/MIL,4) for k in ("x","y")],
                                  rotation=measured[ref]["rotation"]) for ref in sorted(set(moved).union(change))}
        row["repeat"] = geometry == arrangements[0] and result == original
        return measured

    for path in candidates:
        try:
            candidate = DesignSpec.load(path)
        except SpecError as error:
            cases.append(dict(label=str(path), errors=error.problems))
            continue
        trial(candidate, str(path), {})

    def results():
        return dict(original=original, attempts=cases, arrangements=len(arrangements),
                    repeated=sum(1 for case in cases if case.get("repeat")))

    if rsi is not None:
        progress = _iterate(spec, fps, pads, original, movable, rsi, trial, cases)
        progress["uniquePlans"] = len(measured_trials) - 1
        return dict(results(), rsi=progress)

    # 单轮试排从原始规格出发，保留所有端点和指标。
    for ref in movable:
        hint = spec.pcb_placement.get(ref, {})
        on_edge = edge_kind(ref, fps[ref], hint) is not None
        angle = pads[ref]["rotation"]
        for turn in (0, 180, 90, 270):
            rotation = (angle+turn) % 360
            override = {"rotation": rotation}
            if turn:
                measured = trial(_variant(spec, ref, override), f"{ref} {rotation}°", {ref:override})
                result = cases[-1]
                if measured is None or measured[ref]["rotation"] != rotation:
                    continue
            else:
                result, measured = original, pads
            if spec.board_auto or on_edge or result["placement"]:
                continue
            xy = _align(ref, result["blocked"], measured)
            if xy is not None and any(abs(x*MIL-measured[ref][k]) > .05 for x,k in zip(xy, ("x","y"))):
                shift = dict(override, atMm=xy)
                trial(_variant(spec, ref, shift), f"{ref} {rotation}° 对齐", {ref:shift})

    return results()


def _summary(row):
    if "errors" in row:
        return " / ".join(row["errors"])
    notes = []
    for rule in row["placement"]:
        detail = rule["detail"]
        if isinstance(detail, list) and detail:
            detail = f"{detail[0]}（共 {len(detail)} 项）"
        notes.append(f"{rule['id']} {detail}")
    kinds = {"orientation":"脚序或方向", "space":"扇出空间", "tap":"端点支线"}
    for failure in row["blocked"]:
        name = failure["pair"]
        kind = failure["kind"]
        if kind == "corridor":
            notes.append(f"{name} {failure['obstacle']}")
        elif kind in kinds:
            pins = "、".join("/".join(station) for station in zip(*failure["pins"]))
            notes.append(f"{name} {kinds[kind]} {pins}")
        else:
            notes.append(failure["message"])
    if "toEngine" in row:
        notes.append(f"完成规划，另交引擎 {row['toEngine']} 条")
        if row["skipped"]:
            notes.append(f"待核地孔 {row['skipped']}")
        if row["startConflicts"]:
            notes.append(f"同封装出线冲突 {row['startConflicts']}")
    if row["native"]:
        notes.append(f"原生差分待量 {row['native']}")
    return " / ".join(notes)


def render_comparison(data):
    rows, original = data["attempts"], data["original"]
    lines = [f"起始方案及 {len(rows)} 个候选 · {data['arrangements']} 种实排 · 离线比较，实铜另验",
             "起始 " + _summary(original)[:225]]
    if "rsi" in data:
        feedback = data["rsi"]
        lines.append(f"RSI 试排 {feedback['trials']}/{feedback['limit']} · {feedback['stop']} · 原板未变")
        if feedback["uniquePlans"] < feedback["trials"]:
            lines.append(f"按实际几何新增 {feedback['uniquePlans']} 次布线计算，详见 attempts")
        if "prior" in feedback:
            prior = feedback["prior"]
            lines.append(f"同规格来源 {prior['run']} 曾失败 · {prior['issue']}")
            if "referenceVias" in prior:
                lines.append(prior["referenceVias"])
            if prior.get("differentialRecheckOk") is True:
                lines.append("原始铜线本次差分复量通过，核实与历史结论的差异")
        if feedback["unassigned"]:
            lines.append("未分配差分的 USB 候选，核对实际端点 " + "、".join(feedback["unassigned"]))
        lines.extend(feedback["pairConflicts"])
        if feedback["steps"]:
            last = rows[feedback["steps"][-1]]
            lines.append(f"推进 {len(feedback['steps'])} 轮 · " + _summary(last)[:225])
            lines.append("累计试排参数 " + json.dumps(feedback["change"], ensure_ascii=False))
            lines.append("实排变动 " + " ".join(last["moved"]))
        if feedback["trials"]:
            auto = rows[-feedback["trials"]:]
            conflicts = sorted({rule["id"] for row in auto for rule in row.get("placement", [])})
            if conflicts:
                lines.append("部分候选触发排布冲突 " + "、".join(conflicts))
            if len(auto) > len(feedback["steps"]):
                lines.append("其他试排结果可用 --out 查看")
            rows = rows[:-feedback["trials"]]
    if data["repeated"]:
        lines.append(f"其中 {data['repeated']} 个实排与所查结果重复。")
    groups = {}
    for row in rows:
        changes = row.get("conditions", [])
        note = "另核" + "、".join(changes) + " · " if changes else ""
        if row.get("repeat"):
            note += "同起始"
        else:
            if row.get("moved"):
                note += "变动 " + " ".join(row["moved"][:6]) + " · "
            note += _summary(row)
        groups.setdefault(note, []).append(row["label"])
    for note, names in list(groups.items())[:5]:
        count = f" 等 {len(names)} 个" if len(names)>1 else ""
        lines.append(f"{names[0]}{count} · {note[:175]}" + ("…" if len(note)>175 else ""))
    if len(groups)>5:
        lines.append(f"其余 {len(groups)-5} 组可用 --out 保存明细")
    repeated = [row for row in rows if row.get("blocked") == original["blocked"]]
    if repeated and any(b["kind"] == "orientation" for b in original["blocked"]):
        lines.append(f"{len(repeated)} 个候选的受阻段与脚序相同。核对相邻站点的相对朝向和通道，等长限值不改变脚序。")
    return "\n".join(lines)
