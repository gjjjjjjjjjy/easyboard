"""只读整理设计和回读证据，供独立评审使用。"""
from __future__ import annotations

from collections import Counter
import json
from collections.abc import Callable
from fnmatch import fnmatch
from pathlib import Path

from .design.lint import CONNECTOR, MUST_CONNECT, connector_pinout, floating_pins, lint
from .design.spec import DesignSpec
from .digest import schematic_images
from .verify.netlist import netlist_pins

REVIEW_STEPS = {
    "pin_names", "verify_netlist", "derating", "pcb_pads", "symbol_geometry", "floating_pins", "schematic_check", "datasheet_pins", "simulate",
    "pcb_stackup", "pcb_prepare", "pcb_apply", "check_pcb", "pcb_route", "pcb_reroute",
    "pcb_repour", "pcb_stitch", "pcb_silk", "pcb_inspect", "via_in_pad", "differential_check",
}
REVIEW_FILES = ("assembly.json", "critical.json", "critical-copper.json", "netlist.enet", "schematic_preview.md", "pcb_routed.png", "routing.md",
                "pcb_rules.json", "sim/sim.cir", "sim/sim.log", "sim/sim.md")


def read_json(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}：{exc}") from exc
    if not isinstance(doc, dict):
        raise ValueError(f"{path}：需要 JSON 对象")
    return doc


def release_evidence(folder: Path, run: Path, ids: dict, report: dict) -> dict:
    """用现有发版记录核对选中的构建，支持历史记录中的相对运行路径。"""
    metadata = folder / "release.json"
    files = [str(p) for p in sorted(folder.iterdir()) if p.is_file()
             and (p.suffix in (".zip", ".csv", ".356a") or p.name == "impedance.json")]
    names = [Path(p).name for p in files]
    expected = {"Gerber": "*_gerber.zip", "BOM": "*_BOM*.csv", "坐标": "*_CPL*.csv", "IPC 网表": "*.356a"}
    missing = [kind for kind, pattern in expected.items() if not any(fnmatch(p, pattern) for p in names)]
    result = {"directory": str(folder), "files": files, "missing": missing,
              "state": "unverified", "reason": "缺少可核对的发版来源"}
    if not metadata.is_file():
        return result
    data = read_json(metadata)
    source = data.get("provenance", {})
    result["metadata"] = str(metadata)
    if not source.get("buildRun") or not ids.get("pcbUuid") or not report.get("specSha256"):
        return result
    if (source.get("pcbUuid") != ids["pcbUuid"] or Path(source["buildRun"]).name != run.name
            or source.get("buildSpecSha256") != report["specSha256"]
            or source.get("specMatchesBuild") is False):
        result.update(state="different", reason="发版来源的 PCB、构建运行或规格与本次评审不一致")
    elif (source.get("specMatchesBuild") is True and source.get("buildOk") is True
          and report.get("ok") is True
          and source.get("specSha256") == report["specSha256"]):
        result.update(state="matched", reason="PCB、构建记录和规格匹配")
    else:
        result["reason"] = "构建未通过或发版未核对规格版本"
    result["errors"] = [item for item in data.get("items", []) if item.get("level") == "error"]
    return result


def observed_pins(netlist: dict, spec: DesignSpec | None) -> tuple[dict, list[dict], list[str], list[str]]:
    pin_nets, part_ids = netlist_pins(netlist)
    pin_names = {}
    for comp in netlist.get("components", {}).values():
        ref = comp.get("props", {}).get("Designator")
        pin_names[ref] = {str(p["number"]): p.get("name", "") for p in comp.get("pinInfoMap", {}).values()
                          if "number" in p}
    expected = spec.pins_by_ref() if spec is not None else {}
    devices, opens, unwired, absent = {}, [], [], []
    for ref, nets in sorted(pin_nets.items()):
        if nets and not any(nets.values()):
            unwired.append(ref)
        pins = []
        for pin, net in connector_pinout(nets):
            name = pin_names[ref].get(pin, "")
            row = {"pin": f"{ref}.{pin}", "name": name, "net": net}
            if spec is not None:
                end = row["pin"]
                row["expectedNet"] = expected.get(ref, {}).get(pin, "")
                row["intentionalOpen"] = end in spec.no_connect
            if not net:
                row["priority"] = len(nets) == 2 or bool(MUST_CONNECT.fullmatch(name))
                opens.append(row)
            pins.append(row)
        devices[ref] = {"lcsc": part_ids[ref], "pins": pins}
    if spec is not None:
        absent = sorted(pin for pin in spec.no_connect if pin.split(".", 1)[1]
                        not in pin_nets.get(pin.split(".", 1)[0], {}))
    return devices, opens, unwired, absent


def draft_symbols(spec: DesignSpec, refs: list[str], symbols: dict, sources: list[str]) -> dict:
    geom = {p.ref: symbols[p.lcsc] for p in spec.parts if symbols.get(p.lcsc, {}).get("pins")}
    names = {
        ref: connector_pinout({str(p["pinNumber"]): p["pinName"] for p in geom[ref]["pins"]})
        for ref in geom if ref in refs or ref.upper().startswith(CONNECTOR)
    }
    return {"sources": sources, "checked": sorted(geom), "unchecked": [p.ref for p in spec.parts if p.ref not in geom],
            "items": floating_pins(spec, geom), "pins": names}


def review_context(spec_path: Path | None, run: Path | None, release: Path | None, refs: list[str],
                   read_symbols: Callable[[DesignSpec], tuple[dict, list[str]]] | None = None,
                   *, all_pins: bool = False) -> dict:
    if spec_path is None and run is None:
        raise ValueError("请指定 --spec 或运行目录")
    if release is not None and run is None:
        raise ValueError("--release 需要指定相应的构建运行目录")
    if read_symbols is not None and run is not None:
        raise ValueError("草案符号核对需要 --spec，评审运行时直接使用构建回读")

    result = {}
    spec = None
    if spec_path is not None:
        spec_path = spec_path.resolve()
        spec = DesignSpec.from_dict(read_json(spec_path))
        result["spec"] = {"path": str(spec_path), "state": "draft",
                          "items": [item for item in lint(spec) if item["level"] != "info"],
                          "layers": spec.copper_layers, "stackup": spec.stackup_name}
        from .design.critical import critical_paths
        result["paths"] = critical_paths(spec)
    if run is None:
        result["interfaces"] = {ref: connector_pinout(nets) for ref, nets in spec.pins_by_ref().items()
                                if ref.upper().startswith(CONNECTOR) or ref in refs}
        if read_symbols is not None:
            symbols, sources = read_symbols(spec)
            result["symbols"] = draft_symbols(spec, refs, symbols, sources)
        return result

    run = run.resolve()
    report = read_json(run / "report.json")
    if "schematicOverlaps" in report:
        result["schematicOverlaps"] = report["schematicOverlaps"]
    ids = report.get("ids", {})
    result.update(run=str(run), stage=report.get("stage", "board"), project=report.get("project"), buildOk=report.get("ok"),
                  board=ids.get("boardName") if "boardName" in ids else report.get("board"),
                  pcbUuid=ids.get("pcbUuid"))
    if spec is not None:
        state = "unverified"
        if report.get("specSha256"):
            state = "matched" if report["specSha256"] == spec.fingerprint else "different"
        result["spec"]["state"] = state
        if state != "matched":
            spec = None
            result.pop("paths")

    paths = {name: str(run / name) for name in REVIEW_FILES if (run / name).is_file()}
    steps = {p.stem.partition("_")[2]: str(p) for p in sorted((run / "steps").glob("*.json"))
             if p.stem.partition("_")[2] in REVIEW_STEPS}
    result.update(files=paths, steps=steps, schematics=[str(p) for p, _, _ in schematic_images(run)])
    netlist = run / "netlist.enet"
    if netlist.is_file():
        devices, opens, unwired, absent = observed_pins(read_json(netlist), spec)
        result["netlistState"] = "observed" if devices else "empty"
        result.update(openPins=opens, entirelyOpen=unwired, unknownNoConnect=absent,
                      pins=devices if all_pins else {ref: devices.get(ref) for ref in refs})
    if release is None and (run / "release").is_dir():
        release = run / "release"
    if release is not None:
        result["release"] = release_evidence(release.resolve(), run, ids, report)
        if result["release"]["state"] == "matched":
            snapshot = release.resolve().parent / "critical.json"
            if snapshot.is_file():
                result["releaseCritical"] = read_json(snapshot)
    if "assembly.json" in paths:
        from .design.assembly import messages
        result["assemblyNotes"] = list(messages(read_json(Path(paths["assembly.json"]))))
    if "critical" in report:
        result["critical"] = report["critical"]
    if "loadCoverage" in report.get("simulation", {}):
        result["loadCoverage"] = report["simulation"]["loadCoverage"]
    if result["pcbUuid"]:
        result["findings"] = review_history(run, result["pcbUuid"])
    return result


def reference_sites(result: dict, run: Path | None = None, *, copper=None) -> list[dict]:
    """同层同网按回读毫米坐标合并，区分提交的过孔和原生布线完成时已有的孔。"""
    from .design.stitching import MM
    by_location = {}
    for pair in result.get("pairs", []):
        paths = pair["orientations"].values() if "orientations" in pair else [pair]
        for path in paths:
            for item in path.get("referenceVoids", []):
                for via in item["viasInVoid"]:
                    key = (item["layer"], via["net"], *via["xyMm"])
                    by_location[key] = max(by_location.get(key, 0), item["centerSamples"])
    sites = [dict(layer=layer, net=net, xyMm=[x, y], centerSamples=n)
             for (layer, net, x, y), n in sorted(by_location.items())]
    if not sites:
        return sites
    if copper is not None:
        # 只取同网且线端与孔心重合的实铜。相邻网络、经过孔旁的线都不归给此孔。
        ends = {}
        for line in copper["lines"]:
            for i in ("0","1"):
                end = (line["net"], round(line["x"+i]/MM, 3), round(line["y"+i]/MM, 3))
                ends.setdefault(end, set()).add(line["layer"])
        for site in sites:
            site["endpointLayers"] = sorted(ends.get((site["net"], *site["xyMm"]), set()))
    if run is None:
        return sites

    # 用布线调用自己的输入和输出。保留旧走线的重布也可能读到原有过孔，故只说明观测阶段。
    steps = [p for name in ("pcb_route", "pcb_reroute") for p in (run/"steps").glob(f"*_{name}.json")]
    if len(steps) != 1:
        return sites
    step = read_json(steps[0])
    out = step.get("output")
    if not isinstance(out, dict) or not isinstance(out.get("status"), dict):
        return sites
    if out["status"].get("state") != "completed" or out["status"].get("partial"):
        return sites
    if not isinstance(out.get("routed"), dict) or "vias" not in out["routed"]:
        return sites

    def key(net, via):
        return net, round(via["x"] / MM, 3), round(via["y"] / MM, 3)

    observed = {key(v["net"], v) for v in out["routed"]["vias"]}
    request = step.get("input")
    known = isinstance(request, dict) and {"vias", "pourNet", "signalVias"} <= request.keys()
    if known:
        planned = {key(v["net"], v) for v in request["signalVias"]}
        planned.update(key(request["pourNet"], v) for v in request["vias"])
    for site in sites:
        loc = (site["net"], *site["xyMm"])
        site["seenAfterRouting"] = loc in observed
        if known:
            site["inRouteRequest"] = loc in planned
    return sites


def recheck_copper(run: Path) -> dict:
    """用本次构建自己的几何和规格重新量测，原报告与下单包保持原样。"""
    from .design.critical import inspect_copper

    spec = DesignSpec.load(run / "spec.json")
    report = read_json(run / "report.json")
    if report.get("specSha256") != spec.fingerprint:
        raise ValueError("无法确认构建与规格同版，请核对原运行目录")
    copper = read_json(run / "critical-copper.json")
    from .design.bypass import placement_intent
    result = inspect_copper(spec, copper, placement_intent(run))
    if spec.differential_pairs:
        from .design.differential import check_board
        if "physicalStackup" not in copper:
            result["pending"].append("缺本版编辑器叠层读回，差分专项需补测")
        else:
            actual = check_board(spec, copper)
            actual["referenceSites"] = reference_sites(actual, run, copper=copper)
            result["differentialRecheck"] = actual
            issues = actual["problems"] + [f"{p['name']} {msg}" for p in actual["pairs"] for msg in p["problems"]]
            result["pending"][:0] = ["差分复量 " + msg for msg in issues + actual["warnings"]]
    return result


def drc_groups(drc, source):
    """按错误类型和网络归并原生 DRC，保留所有焊盘与位置。"""
    import re
    rows = {}
    def visit(node, category, group):
        if "errorType" not in node:
            if not isinstance(node.get("list"), list):
                raise ValueError(f"{source} 的 DRC 分组格式未知")
            for child in node["list"]:
                visit(child, category, node["name"])
            return
        nets, pads = set(), set()
        if node.get("net"):
            nets.add(node["net"])
        for side in ("obj1", "obj2"):
            obj = node.get(side)
            if not isinstance(obj, dict):
                continue
            suffix = obj.get("suffix", "")
            match = re.match(r"^\(([^)]+)\):\s*(.*)$", suffix)
            if match:
                nets.add(match[1])
                if obj.get("typeName", "").endswith("Pad"):
                    pads.add(match[2])
        key = (category, tuple(sorted(nets)), group if not nets else "")
        rows.setdefault(key, []).append({"pads":sorted(pads), "editorPosition":node.get("pos")})
    for c in drc:
        visit(c, c["name"], c["name"])
    return rows


def compare_routing(previous: Path, current: Path, *, automatic=False) -> dict | None:
    """只比较原生布线结束时的 DRC。无可比测量时，交接保持各轮原始诊断。"""
    def snapshot(run):
        files = [p for name in ("pcb_route", "pcb_reroute")
                 for p in (run / "steps").glob(f"*_{name}.json")]
        if len(files) != 1:
            return
        raw = read_json(files[0]).get("output")
        if (not isinstance(raw, dict) or not isinstance(raw.get("drc"), list)
                or not isinstance(raw.get("status"), dict) or raw["status"].get("state") != "completed"
                or raw["status"].get("partial") is True):
            return
        return str(files[0]), drc_groups(raw["drc"], files[0])

    first, second = snapshot(previous), snapshot(current)
    if first is None or second is None:
        if automatic:
            return
        missing = previous if first is None else current
        raise ValueError(f"{missing} 需要一次已结束的原生布线和 DRC 明细")
    old, new = (read_json(p/"report.json") for p in (previous, current))
    old_id = old.get("ids", {}).get("pcbUuid")
    if not old_id or old_id != new.get("ids", {}).get("pcbUuid") or old.get("project") != new.get("project"):
        raise ValueError("需指定同一工程、同一 PCB 的两次原生运行")
    a, before = first
    b, after = second
    rows=[]
    for key in sorted(before.keys() | after.keys()):
        cat, nets, group = key
        rows.append({"category":cat, "nets":list(nets), "group":group,
                     "before":before.get(key, []), "after":after.get(key, [])})
    return {"beforeFile":a, "afterFile":b, "scope":"原生布线结束时的 DRC，后续补地与最终发版另核", "rows":rows}


def render_review(data: dict) -> str:
    states = {"draft": "待评审的草案", "matched": "同版", "different": "版本不符", "unverified": "来源待核"}
    lines = []
    if "spec" in data:
        s = data["spec"]
        lines.append(f"规格 {s['path']}（{states[s['state']]}，{s['layers']} 层）")
        if s["state"] in ("draft", "matched"):
            lines.extend(f"  {i['code']} {i['message']}" for i in s["items"])
    if "paths" in data:
        paths = data["paths"]
        for group in paths["clocks"]:
            lines.append(f"振荡回路 {group['ref']} → {group['owner']} · {group['legs']}")
        for net, side in paths["usb"].items():
            lines.append(f"USB {net} {side['sign']} {side['pins']} · " + ("已声明，复核整链" if side["declared"] else "待核差分声明与两种插向"))
        for net, rail in paths["power"].items():
            lines.append(f"电源 {net} {rail['currentMa']} mA · 入口 {rail['source']} · {len(rail['pins'])} 个端点，核实满载与回流")
        lines.extend("待辨识 " + text for text in paths["unclassified"])
    lines.extend("装配复核 " + note for note in data.get("assemblyNotes", []))
    if "schematicOverlaps" in data:
        check = data["schematicOverlaps"]
        lines.append(f"原理图包围盒 {check['pages']} 页 {check['checked']} 件，待核 {len(check['pending'])} 项")
        lines.extend("  " + note for note in check["pending"])
    if "loadCoverage" in data:
        from .sim import coverage_summary
        lines.append(coverage_summary(data["loadCoverage"]))
    for key in ("critical", "releaseCritical"):
        if key in data:
            if key == "releaseCritical" and data[key] == data.get("critical"):
                lines.append("releaseCritical 与构建专项记录完全相同，待核项及量值见上。")
                continue
            if "crosstalk" in data[key]:
                lines.append("串扰估算 " + data[key]["crosstalk"]["summary"])
            zones = data[key].get("zones", {})
            if "observedPower" in zones:
                from .design.physical_zones import zone_summary
                lines.append(f"{key} {zone_summary(zones)}")
            for message, count in Counter(data[key]["pending"]).items():
                suffix = f" ×{count}" if count > 1 else ""
                lines.append(f"{key} 待核 {message}{suffix}")
            for span in data[key]["usbSpans"]:
                lines.append(f"  {span['port']} {span['face']} 面 → {span['candidate']} 平面差 {span['planarSkewMm']} mm，核对端点和过孔")
            for gap in data[key]["edgeGaps"]:
                lines.append(f"  {gap['ref']} 最近 {gap['other']} 焊盘框间距 {gap['padBoxGapMm']} mm，另量壳体与操作空间")
            for net, m in data[key]["nets"].items():
                lines.append(f"  {net} 直段 {m['totalMm']} mm · {m['viaCount']} 孔 · 层 {m['layers']} · 最窄 {m['minWidthMil']} mil")
    for key, issue in data.get("findings", {}).items():
        lines.append(f"  {issue['state']} {key} · {issue['issue']} · {issue.get('evidence','')} · {issue['run']}")
    if "run" not in data:
        lines.extend(f"  {ref} " + "、".join(f"{p}={net}" for p, net in pins)
                     for ref, pins in data["interfaces"].items())
        if "symbols" in data:
            sym = data["symbols"]
            lines.append(f"符号脚号已核对 {len(sym['checked'])} 个器件 · " + "、".join(sym["sources"]))
            lines.extend(f"  {i['code']} {i['message']}" for i in sym["items"])
            if sym["unchecked"]:
                lines.append("  符号脚号待核 " + "、".join(sym["unchecked"]))
            lines.extend(f"  符号 {ref} " + "、".join(f"{p}={name}" for p, name in pins)
                         for ref, pins in sym["pins"].items())
        else:
            lines.append("符号脚号待核，可用 --read-symbols 或 --symbols")
        return "\n".join(lines)

    lines.append(f"阶段 {data.get('stage', 'board')} · 电气评审请核对同版网表、引脚、降额和仿真覆盖")
    lines.append(f"运行 {data['run']} · {data['project']} / {data['board']} · PCB {data['pcbUuid']}")
    if "routingComparison" in data:
        comp = data["routingComparison"]
        lines.extend([comp["scope"], f"  {comp['beforeFile']} → {comp['afterFile']}"])
        if not comp["rows"]:
            lines.append("  两次布线的原生 DRC 均为零")
        for row in comp["rows"]:
            detail = "、".join(row["nets"]) if row["nets"] else row["group"]
            pads = sorted({pad for issue in row["after"] for pad in issue["pads"]})
            pins = f"（本次焊盘 {', '.join(pads)}）" if pads else ""
            lines.append(f"  {row['category']} {detail}：{len(row['before'])} → {len(row['after'])}{pins}")
    if data["buildOk"] is not True:
        lines.append("构建未通过，按已有产物评审")
    netlist = data["files"].get("netlist.enet")
    if data.get("netlistState") == "observed":
        lines.append(f"原理图回读 {netlist}")
        lines.append(f"实际悬空 {len(data['openPins'])} 脚（含有意悬空）")
        for pin in data["openPins"]:
            label = f"{pin['pin']} {pin['name']}".strip()
            if pin["priority"]:
                label += " [优先核对]"
            if pin.get("intentionalOpen"):
                label += " [规格声明悬空]"
            if pin.get("expectedNet"):
                label += f" [规格要求 {pin['expectedNet']}]"
            lines.append(f"  {label}")
        if data["entirelyOpen"]:
            lines.append("所有脚均悬空的器件 " + "、".join(data["entirelyOpen"]))
        if data["unknownNoConnect"]:
            lines.append("noConnect 中未在网表找到的引脚 " + "、".join(data["unknownNoConnect"]))
        for ref, device in data["pins"].items():
            if device is None:
                lines.append(f"  网表没有位号 {ref}")
                continue
            lines.append(f"  {ref} {device['lcsc']}")
            lines.extend(f"    {p['pin']} {p['name']} = {p['net'] or '悬空'}" for p in device["pins"])
    elif netlist:
        lines.append(f"原理图回读没有器件引脚 {netlist}")
    else:
        lines.append("本次运行缺少原理图回读网表")
    for group in ("files", "schematics", "steps"):
        paths = data[group] if group == "schematics" else data[group].values()
        if paths:
            names = [str(Path(path).relative_to(data["run"])) for path in paths]
            lines.append(f"  {group}（运行目录内） " + "、".join(names))
    if "release" in data:
        r = data["release"]
        lines.append(f"制造文件 {r['directory']}（{states[r['state']]}，{r['reason']}）")
        if r["missing"]:
            lines.append("  缺少 " + "、".join(r["missing"]))
        lines.extend(f"  {i['code']} {i['message']}" for i in r.get("errors", []))
    else:
        lines.append("制造文件待核")
    return "\n".join(lines)


def review_history(run: Path, uuid: str) -> dict:
    """每个运行仅保存本轮评审记录，按 PCB 汇总。旧版解决结论在下一版恢复待复测。"""
    issues = {}
    for path in sorted(run.parent.glob("*/findings.json")):
        if path.parent.name > run.name:
            continue
        notes = read_json(path)
        if notes["pcbUuid"] != uuid:
            continue
        for key, item in notes["items"].items():
            state = "待修复"
            if "evidence" in item:
                state = "本版已复测" if path.parent == run else "改版待复测"
            issues[key] = dict(item, run=path.parent.name, state=state)
    return issues


def record_findings(context: dict, new: list, resolved: list) -> dict:
    uuid = context.get("pcbUuid")
    if not uuid:
        raise ValueError("记录问题需要有 PCB 编号的运行目录")
    run = Path(context["run"])
    path = run / "findings.json"
    notes = read_json(path) if path.is_file() else {"pcbUuid": uuid, "items": {}}
    if notes["pcbUuid"] != uuid:
        raise ValueError("评审记录与当前 PCB 编号不符")
    items = notes["items"]
    for key, issue in new:
        if not key.strip() or not issue.strip():
            raise ValueError("需要问题编号和具体故障")
        items[key] = {"issue": issue}
    for key, evidence in resolved:
        if key not in context["findings"] or not evidence.strip():
            raise ValueError("请提供已记录的问题编号和本版复测依据")
        if context.get("spec", {}).get("state") == "different":
            raise ValueError("复测规格与本版不一致")
        if any(i == key for i, _ in new):
            raise ValueError("同一次记录请区分新问题与已复测项")
        items[key] = {"issue": context["findings"][key]["issue"], "evidence": evidence}
    temp = path.with_suffix(".tmp")
    try:
        temp.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return review_history(run, uuid)
