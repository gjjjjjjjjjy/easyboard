"""设计闭环流水线：规格 → 建工程 → 解析器件 → 放置 → 连线 → 回读核对 → 导入 PCB → 布局 → DRC。

每一步的输入、输出、耗时写入运行目录 runs/<时间>-<工程名>/，最后生成 report.json 与 report.md。
"""
from __future__ import annotations

import base64
import os
import tempfile
import shutil
import json
import math
import time
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .design.ascii_view import schematic_ascii
from .design.lint import lint, summarize as lint_summary
from .design.differential import check_board, plan_return_vias
from .design.sch_draw import plan_drawing
from .design.sch_pages import created_schematic_parts, plan_page_actions, summarize as summarize_pages
from .design.sch_layout import STUB as SCH_STUB
from .design.spec import DesignSpec
from .design.stackup import COPPER_LAYERS
from .eda.cli import EdaCli, EdaError, default_project_root, no_pour_ids, remember_no_pour
from .design.pcb_place import check_pcb, plan_pcb
from .design.pcb_render import render_png, render_routed_png, render_text
from .design.route_plan import plan_routing, render_routing_md, summarize as route_summary
from .design.route_shape import plan_cleanup, staircase_report, trace_review, trace_summary
from .design.direct_route import shift as shift_tracks, verify_kept
from .design.netclass import reference_ground
from .verify.layout import summarize_pcb_drc, summarize_sch_drc
from .verify.netlist import netlist_pins, verify_netlist
from .design.netclass import net_kind
from .verify.pins import pin_name_matches
from .design.stitching import NOPOUR_NAME

MM_TO_MIL = 1 / 0.0254


class StepFailed(RuntimeError):
    pass


class RunLog:
    VERBOSE = False   # False：每步只打印一行短摘要（完整内容在 report.md 与 steps/），减少调用方读取的输出
    WIDTH = 100

    def __init__(self, root: Path, name: str):
        self.dir = root / f"{datetime.now():%Y%m%d-%H%M%S}-{name}"
        (self.dir / "steps").mkdir(parents=True, exist_ok=True)
        self.steps: list[dict] = []

    def save(self, rel: str, data) -> Path:
        p = self.dir / rel
        if isinstance(data, str):
            p.write_text(data, encoding="utf-8")
        else:
            p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        return p

    @contextmanager
    def step(self, name: str, inputs=None):
        rec = {"name": name, "ok": False, "summary": ""}
        n = len(self.steps) + 1
        self.steps.append(rec)
        t0 = time.time()
        box: dict = {}
        try:
            yield box
            rec["ok"] = box.get("ok", True)
            rec["summary"] = box.get("summary", "")
        except (EdaError, StepFailed) as e:
            rec["error"] = str(e)
            raise
        except Exception as e:  # 程序自身的异常也记下类型与信息，不让 finally 里的 StepFailed 把它吞掉
            import traceback
            rec["error"] = f"{type(e).__name__}: {e}"
            box.setdefault("output", {"traceback": traceback.format_exc()[-2000:]})
            raise StepFailed(f"{name}: {rec['error']}") from e
        finally:
            rec["seconds"] = round(time.time() - t0, 2)
            self.save(f"steps/{n:02d}_{name}.json", {**rec, "input": inputs, "output": box.get("output")})
            advisory=rec["ok"] and box.get("advisory",False)
            mark = ("⚠" if advisory else "✓") if rec["ok"] else "✗"
            text = " ".join(str(rec.get("summary") or rec.get("error", "")).split())
            if not RunLog.VERBOSE:  # 简洁模式：通过的步骤只打步骤名（结果见最后的摘要），失败的打一行原因
                text = "" if rec["ok"] and not advisory else (text if len(text) <= RunLog.WIDTH * 2 else text[: RunLog.WIDTH * 2 - 1] + "…")
            print(f"[{n:02d}] {mark} {name:16} {text}".rstrip(), flush=True)
            if not rec["ok"] and "error" not in rec:
                raise StepFailed(f"{name}: {rec['summary']}")


def _slots_of(rp: dict) -> list[dict]:
    return [{**sh, "c": tuple(sh["c"])} if sh["kind"] == "circle" else {**sh, "pts": [tuple(q) for q in sh["pts"]]}
            for sh in rp.get("slots") or []]



def apply_local_zones(sess, result, rp, spec, pcb_uuid, root, pads, outline):
    """实走线完成后按板级图元 ID 更新区域。保留手工区域和内层参考地。"""
    from .design.physical_zones import routed_keepouts
    from .eda.cli import _island_file

    path = _island_file(root, pcb_uuid).with_name(f"local-regions-{pcb_uuid}.json")
    previous = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    windows = spec.routing.get("reviewWindows", [])
    if not previous and not rp["differentialPairs"] and not any(w.get("write") for w in windows):
        return
    masks = routed_keepouts(rp["differentialPairs"], windows, result["routed"], pads, outline,
                            rp["layerStack"]["copper"])
    response = sess.invoke("pcb_local_zones", dict(previous=previous, masks=masks, fills=result["fills"]), 180000)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as f:
        json.dump(response["records"], f, ensure_ascii=False)
    Path(f.name).replace(path)
    result["localRegions"] = response["records"]
    result.update({k: response[k] for k in ("drc", "fills", "saved")})



def clean_route_shape(sess, result: dict, rp: dict, pads: dict, board_mil, origin=(0, 0), before=None) -> str:
    change = _clean_staircases(sess, result, rp, pads, board_mil, origin)
    actual = trace_review(result["routed"], pads, origin, net_props=rp.get("netProps"))
    result["traceReview"] = actual
    old = trace_review(before, before["pads"], net_props=rp.get("netProps")) if before is not None else None
    return change + "；" + trace_summary(actual, old)


def _clean_staircases(sess, result: dict, rp: dict, pads: dict, board_mil, origin) -> str:
    """合并补线引擎留下的台阶，再用编辑器回读结果作为图纸和验收数据。"""
    if rp["style"] not in ("chamfer45", "free45"):
        return ""
    excluded = {rp["groundNet"]} | {q[k] for q in rp["differentialPairs"] for k in ("positive", "negative")}
    routed = result["routed"]
    before = staircase_report(routed["lines"], excluded)
    shape = result["shape"] = {"found": len(before), "rewritten": 0, "remaining": before}
    if not before:
        return "；短台阶 0"
    if result["drc"]:
        shape["reason"] = "先解决布线 DRC 错误"
    else:
        edits = plan_cleanup(routed, pads, tuple(board_mil), _slots_of(rp), excluded, rp["direct"]["tracks"], origin)
        if edits:
            r = sess.invoke("pcb_shape", {"edits": edits, "layers": rp["layerStack"]["copper"], "fills": result["fills"]}, 180000)
            routed["lines"] = r["lines"]
            result.update({k: r[k] for k in ("drc", "fills", "saved")})
            if r["applied"]:
                shape["rewritten"] = len(edits)
                shape["remaining"] = staircase_report(routed["lines"], excluded)
                signal = [l for l in routed["lines"] if l["net"] and l["net"] != rp["groundNet"]]
                lengths = [0.0, 0.0]
                for l in signal:
                    dx, dy = abs(l["x1"] - l["x0"]), abs(l["y1"] - l["y0"])
                    lengths[int(min(dx, dy) >= 0.5)] += math.hypot(dx, dy)
                result["stats"].update(segments=len(signal), orthoMil=lengths[0], diagMil=lengths[1],
                                       orthoRatio=round(lengths[0] / max(1, sum(lengths)), 3))
            else:
                shape["rejected"] = r["rejected"]
                shape["reason"] = "改写违反编辑器 DRC 或覆铜规则，已恢复原线"
        if shape["remaining"] and "reason" not in shape:
            shape["reason"] = "可用转接受间距或同网连接约束"
    return f"；短台阶 {shape['found']} 处，合并 {shape['rewritten']} 处，待复核 {len(shape['remaining'])} 处"


from .design.slots import routing_exclusions


def run_fp_slots(sess, log: RunLog, pcb_uuid: str, pads: dict, data=None) -> list[dict]:
    """读封装里的槽孔 / 定位孔（design/slots.py），换算到 pads 的坐标系；读不到时不阻塞，写明原因。"""
    from .design.slots import board_slots
    with log.step("fp_slots") as s:
        if data is None:
            data = sess.invoke("fp_slots", {"pcbUuid": pcb_uuid}, 180000)
        slots, notes = board_slots(pads, data)
        s["output"] = {"slots": slots, "notes": notes, "errors": data.get("errors")}
        by = {}
        for sh in slots:
            by[sh["ref"]] = by.get(sh["ref"], 0) + 1
        # 只数封装里的槽孔区域（多层 FILL，常是非金属化定位孔）：它们不是焊盘，布线引擎看不到。
        # 金属化插件孔 / 插件槽是焊盘，已在焊盘里参与布线避让；这里另外列出，免得把「槽孔 2 个」读成「只有 2 个孔」
        tht = {}
        for ref, c in pads.items():
            n = sum(1 for q in c.get("pads", []) if q.get("tht"))
            if n:
                tht[ref] = n
        s["summary"] = (("封装槽孔 / 定位孔（非焊盘，布线引擎看不到）" + "、".join(f"{r} {n} 个" for r, n in sorted(by.items())))
                        if slots else "封装里没有槽孔区域")
        if tht:
            s["summary"] += "；插件焊盘（金属化孔，按焊盘避让）" + "、".join(f"{r} {n} 个" for r, n in sorted(tht.items()))
        s["summary"] += "".join(f"；{n}" for n in notes + (data.get("errors") or []))
        s["output"]["thtPads"] = tht
        return slots


def run_stackup(sess, log: RunLog, report: dict, spec: DesignSpec, pcb_uuid: str, configure: bool) -> None:
    with log.step("pcb_stackup", {"copperLayers": spec.copper_layers, "configure": configure}) as s:
        args = {"pcbUuid": pcb_uuid, "expected": COPPER_LAYERS[spec.copper_layers], "configure": configure}
        actual = sess.invoke("pcb_stackup", args)
        report["stackup"] = s["output"] = actual
        s["summary"] = f"{len(actual['copper'])} 层，EDA 铜层 ID（顶到底）{actual['copper']}"


def read_native_networks(sess, spec, pcb, pcb_uuid, planned):
    from .design.critical import actual_nets
    nets = actual_nets(spec, pcb)
    pcb["plannedPours"] = planned
    pcb["nativeNetworks"] = sess.invoke("pcb_networks", {"pcbUuid": pcb_uuid, "nets": nets}, 180000)


def run_differential_check(sess, log: RunLog, report: dict, spec: DesignSpec, pcb_uuid: str) -> None:
    from .design.critical import inspect_copper
    pcb = sess.invoke("pcb_pads", {"pcbUuid": pcb_uuid, "signalIntegrity": bool(spec.differential_pairs),
                                   "critical": True}, 120000)
    from .design.assembly import body_boxes
    source = sess.invoke("fp_slots", {"pcbUuid": pcb_uuid}, 180000)
    if "rotationDirection" in report:
        pcb["rotationDirection"] = report["rotationDirection"]
    pcb["bodies"] = body_boxes(source)
    pcb["bodyReadErrors"] = source["errors"]
    island_ids = set(no_pour_ids(pcb_uuid, log.dir.parent))
    for region in pcb.get("regions", []):
        if region["id"] in island_ids and region["layer"] == 1 and region["rules"] == [7]:
            from .design.stitching import NOPOUR_NAME
            region["name"] = NOPOUR_NAME
    if "previousPours" in report:
        pcb["previousPours"] = report["previousPours"]
    read_native_networks(sess, spec, pcb, pcb_uuid, report.get("plannedPours", []))
    if "nativePairNotes" in report:
        pcb["nativePairNotes"] = report["nativePairNotes"]
    log.save("critical-copper.json", pcb)
    from .design.bypass import placement_intent
    report["critical"] = inspect_copper(spec, pcb, placement_intent(log.dir))
    log.save("critical.json", report["critical"])
    pending = report["critical"]["pending"]
    if pending:
        from .design.physical_zones import zone_summary
        print(f"专项待核 {len(pending)} 项 · {zone_summary(report['critical']['zones'])} · easyboard review {log.dir} --brief")
    if not spec.differential_pairs:
        return
    with log.step("differential_check", {"stackup": spec.stackup_name}) as s:
        result = check_board(spec, pcb)
        report["signalIntegrity"] = s["output"] = result
        s["ok"] = result["ok"]
        failures = result["problems"] + [f"{p['name']}：{why}" for p in result["pairs"] for why in p["problems"]]
        s["summary"] = "；".join(failures) if failures else f"{len(result['pairs'])} 个已声明区段的线宽、线距、等长、参考地和换层回流通过（端点见本步 endpoints）"


def route_job_budgets(layers: int, jobs: int, seconds: int | None = None) -> tuple[int, int]:
    """每个 EDA 作业的时间以及包含所有作业、重铺铜和保存的 CLI 请求预算（毫秒）。"""
    per_job = seconds * 1000 if seconds is not None else (900_000 if layers > 2 else 300_000)
    return per_job, jobs * per_job + 120_000


def run_pcb(sess, log: RunLog, report: dict, spec: DesignSpec, ids: dict, pcb_mode: str = "rules", route: bool = True,
            route_style: str = "chamfer45", signal_width: float | None = None, stitch: bool = True, *,
            import_schematic: bool = True) -> None:
    """PCB：读焊盘 → 规则排布 → 写入坐标与板框 → 规则检查 → 分区铺铜、地过孔与布线。"""
    fixed_mil = [round(spec.board_mm[0] * MM_TO_MIL), round(spec.board_mm[1] * MM_TO_MIL)]
    pcb_in = {"pcbUuid": ids["pcbUuid"]}
    if import_schematic:
        pcb_in["schematicUuid"] = ids["schematicUuid"]
    with log.step("pcb_prepare", pcb_in) as s:
        prep = sess.invoke("pcb_prepare", pcb_in, 300000)
        from .design.assembly import body_boxes
        source = sess.invoke("fp_slots", {"pcbUuid": ids["pcbUuid"]}, 180000)
        bodies = body_boxes(source)
        for ref, fp in prep["footprints"].items():
            if ref in bodies:
                fp["body"] = bodies[ref]
        missing = sorted(r for r in prep["footprints"] if "bounds" not in bodies.get(r, {}))
        prep["missingBodies"] = missing
        report["rotationDirection"] = prep["rotation"]
        prep["bodyReadErrors"] = source["errors"]
        s["output"] = prep
        from .design.route_plan import footprint_mismatches
        mismatch = footprint_mismatches(spec, prep["footprints"]) + pin_pad_mismatch(spec, prep["footprints"])
        s["ok"] = bool(prep["footprints"]) and prep["rotation"] in ("ccw", "cw") and not mismatch
        s["summary"] = (f"读取 {len(prep['footprints'])} 个器件焊盘；编辑器旋转方向 {prep['rotation']}"
                        + ("；核对料号和封装焊盘 " + "；".join(mismatch) if mismatch else ""))

    with log.step("plan_pcb", {"mode": pcb_mode, "hints": spec.pcb_placement, "autoBoard": spec.board_auto}) as s:
        pplan = plan_pcb(spec, prep["footprints"], tuple(fixed_mil), prep["rotation"])
        if missing:
            pplan["notes"].append("第 48 层缺外形，须核实壳体 " + "、".join(missing))
        s["output"] = pplan
        log.save("pcb_plan.json", pplan)
        s["summary"] = (f"规则排布 {len(pplan['placements'])} 个器件；去耦配对 "
                        + ", ".join(f"{c}→{p['vdd']}/{p['vss']}" for c, p in pplan["decapPairs"].items())
                        + (f"；{'；'.join(pplan['notes'])}" if pplan["notes"] else ""))
    board_mil = pplan["boardMil"]
    report["boardMm"] = [round(v / MM_TO_MIL, 1) for v in board_mil]

    if pcb_mode == "autolayout":  # 对照组：先画同尺寸板框，再调用编辑器自带自动布局
        with log.step("pcb_outline") as s:
            r = sess.invoke("pcb_apply", {"placements": [], "boardMil": board_mil}, 300000)
            s["output"] = {"outline": r.get("outline")}
            s["ok"] = bool(r.get("outline"))
            s["summary"] = f"板框 {report['boardMm']} mm"
        with log.step("pcb_autolayout") as s:
            r = sess.invoke("pcb_autolayout", {}, 420000)
            s["output"] = r
            s["ok"] = str((r.get("status") or {}).get("state", "")).lower() == "completed"
            s["summary"] = f"作业状态 {(r.get('status') or {}).get('state')}"
        apply_in = {"placements": []}
    else:
        apply_in = {"placements": pplan["placements"], "boardMil": board_mil}
    with log.step("pcb_apply", apply_in) as s:
        r = sess.invoke("pcb_apply", apply_in, 300000)
        s["output"] = r
        bad = [x["ref"] for x in r["applied"] if not x["ok"]]
        s["ok"] = not bad and r["saved"]
        s["summary"] = (f"写入坐标 {len(r['applied']) - len(bad)}/{len(r['applied'])}"
                        + (f"，板框 {report['boardMm'][0]}×{report['boardMm'][1]} mm" if apply_in.get("boardMil") else "")
                        + f"，读回焊盘，保存 {r['saved']}")
    pads = r["pads"]
    report["pcbDrc"] = summarize_pcb_drc(r.get("drc"))

    with log.step("check_pcb") as s:
        chk = check_pcb(pads, tuple(board_mil), spec, pplan)
        png = render_png(pads, tuple(board_mil), chk, log.dir / "pcb_preview.png", f"{spec.name} [{pcb_mode}]")
        log.save("pcb_preview.md", render_text(pads, tuple(board_mil), chk, pplan if pcb_mode == "rules" else None))
        out = {k: v for k, v in chk.items() if k not in ("ratsEdges", "rects")}
        out["png"] = str(png) if png else None
        s["output"] = out
        failed = [f"{x['id']} {x['rule']}（{x['detail']}）" for x in chk["rules"] if not x["ok"]]
        s["ok"] = chk["ok"] or pcb_mode == "autolayout"
        if "assembly" in chk:
            from .design.layout_quality import layout_quality
            log.save("assembly.json", chk["assembly"])
            if pcb_mode == "rules":
                report["layoutQuality"] = layout_quality(spec,pplan,pads,chk["assembly"])
                log.save("layout-quality.json",report["layoutQuality"])
        s["summary"] = (f"规则 {len(chk['rules']) - len(failed)}/{len(chk['rules'])} 通过；飞线 {chk['ratsnestMm']} mm"
                        + (f"；不通过 {failed}" if failed else ""))
        if chk["filterSpans"]:
            from .design.pcb_place import filter_summary
            s["summary"] += " · " + filter_summary(chk["filterSpans"])
    report["pcbCheck"] = out

    if route:
        slots = run_fp_slots(sess, log, ids["pcbUuid"], pads, source)
        with log.step("plan_routing", {"style": route_style, "signalWidthMil": signal_width}) as s:
            rp = plan_routing(spec, pads, tuple(board_mil), route_style, signal_width, slots=slots,
                              placement=pplan if pcb_mode == "rules" else None)
            log.save("routing_plan.json", rp)
            log.save("pcb_rules.json", {"netProps": rp["netProps"], "widthClasses": rp["widthClasses"], "pours": rp["pours"]})
            s["output"] = {"direct": rp["direct"]["stats"], "left": rp["direct"]["left"], "groundVias": len(rp["groundVias"]["vias"])}
            s["summary"] = route_summary(rp)
        pour, gv, classes, engine, pplan_pour = rp["groundNet"], rp["groundVias"], rp["widthClasses"], rp["engine"], rp["pours"]
        report["direct"] = rp["direct"]["stats"]
        route_in = {"slotExclusions": routing_exclusions(slots), "boardMil": board_mil, "pourNet": pour, "pours": pplan_pour["pours"], "vias": gv["vias"], "holeMil": gv.get("holeMil"),
                    "diameterMil": gv.get("diameterMil"), "trackMil": gv.get("trackMil"), "engine": engine,
                    "fallbackEngine": rp["fallbackEngine"], "layerStack": rp["layerStack"],
                    "tracks": [{k: tr[k] for k in ("net", "layer", "width", "points")} for tr in rp["direct"]["tracks"]],
                    "signalVias": rp["direct"].get("vias", []), "teardrops": rp.get("teardrops", [])}
        with log.step("pcb_route", route_in) as s:
            per_job, request_ms = route_job_budgets(spec.copper_layers, 2 if route_in["fallbackEngine"] else 1, spec.routing.get("engineTimeoutSeconds"))
            route_in["timeoutMs"] = per_job
            r = sess.invoke("pcb_route", route_in, request_ms)
            if engine.get("nativePairs"):
                from .design.native_checks import native_pair_notes
                report["nativePairNotes"] = list(native_pair_notes(r["steps"]))
            shape_summary = clean_route_shape(sess, r, rp, pads, board_mil)
            apply_local_zones(sess, r, rp, spec, ids["pcbUuid"], log.dir.parent, pads, (0,0,*board_mil))
            report["pcbDrc"] = summarize_pcb_drc(r.get("drc"))
            s["output"] = {**r, "drcSummary": report["pcbDrc"]}
            cats = report["pcbDrc"].get("byCategory") or {}
            state = (r.get("status") or {}).get("state")
            empty = [f"{f['net']}/L{f['layer']}" for f in r.get("fills", []) if not f.get("fillCount")]
            report["plannedPours"] = r["fills"]
            with_stitch = stitch and (pcb_mode != "autolayout" or spec.differential_pairs)
            ground_pending = bool(with_stitch and ground_opens_before_stitch(r.get("drc"),pour))
            if ground_pending:
                s["output"]["groundConnectionsPendingStitch"] = cats["Connection Error"]
            s["ok"] = (str(state).lower() == "completed" and (not cats or ground_pending) and not empty) or (
                pcb_mode == "autolayout" and spec.copper_layers == 2)
            st_ = r.get("stats") or {}
            kept = verify_kept(rp["direct"]["tracks"], (r.get("routed") or {}).get("lines", []))
            png = render_routed_png(pads, tuple(board_mil), r.get("routed") or {}, pplan_pour["pours"], log.dir / "pcb_routed.png",
                                    f"{spec.name} routed [{route_style}]  direct {kept['kept']}/{kept['segments']} kept",
                                    rp["direct"]["tracks"], copper=COPPER_LAYERS[spec.copper_layers])
            s["output"]["directKept"] = kept
            s["ok"] = s["ok"] and not kept["missing"]
            log.save("routing.md", render_routing_md(rp, r, kept))
            report["routing"] = {"style": route_style, "stats": st_, "widthClasses": classes, "directKept": kept,
                                 "fills": r["fills"],
                                 "pours": [{k: q[k] for k in ("net", "layer", "role")} for q in pplan_pour["pours"]],
                                 "pourNotes": pplan_pour["notes"], "png": str(png) if png else None}
            if "shape" in r:
                report["routing"]["shape"] = r["shape"]
            s["summary"] = (f"风格 {route_style}；线宽 " + "、".join(f"{c['width']:g} mil {c['nets']}" for c in classes)
                            + f"；铺铜 {len(pplan_pour['pours'])} 块（" + "、".join(f"{q['net']}/L{q['layer']}" for q in pplan_pour['pours']) + "）"
                            + f"；直连 {rp['direct']['stats']['direct']} 条（直线 {rp['direct']['stats']['straight']}），线段保留 {kept['kept']}/{kept['segments']}"
                            + (f"；电源 {rp['powerByPour']} " + ("由覆铜连通" if r.get("powerByPour") else "覆铜未连通，已由引擎补线") if rp["powerByPour"] else "")
                            + f"；横竖走线占 {st_.get('orthoRatio')}，信号过孔 {st_.get('vias')}；"
                            f"{pour} 地覆铜，地焊盘过孔 {len(gv['vias'])} 个"
                            + (f"（未能打孔 {gv['skipped']}）" if gv["skipped"] else "")
                            + (f"；未铺出铜的覆铜 {empty}" if empty else "；每块覆铜均已铺出")
                            + (f"；泪滴 {r['teardropLoop']['created']} 个" + (f"，DRC 验收删去 {r['teardropLoop']['removedByDrc']} 个" if r['teardropLoop'].get('removedByDrc') else "")
                               if (r.get("teardropLoop") or {}).get("created") else "")
                            + f"，其余网络自动布线（{state}），DRC "
                            + ("0 个错误" if not cats else str(cats)) + shape_summary + f"，保存 {r.get('saved')}")
        if stitch and (pcb_mode != "autolayout" or spec.differential_pairs):
            run_stitch(sess, log, report, spec, pads, board_mil, rp, r.get("routed") or {}, (0, 0), f"{spec.name} [{route_style}]", ids["pcbUuid"])
        run_differential_check(sess, log, report, spec, ids["pcbUuid"])



ISLAND_ROUNDS = 3          # 去孤岛最多几轮（每轮：补过孔 / 放禁止覆铜区 → 重新铺铜 → 复查）


def ground_opens_before_stitch(drc, ground):
    """Only verified, main-ground open terminals can be completed by thermal and stitching vias."""
    if ground is None or not isinstance(drc,list) or len(drc) != 1:
        return False
    category=drc[0]
    if category.get("name")!="Connection Error" or not category.get("list"):
        return False
    for group in category["list"]:
        if group.get("name") != ground or not group.get("list"):
            return False
        for item in group["list"]:
            detail=item.get("explanation",{}).get("errData",{})
            if item.get("net")!=ground or detail.get("errorType")!="No Connection":
                return False
    return True


def final_stitch_drc(drc):
    if not isinstance(drc,dict) or not isinstance(drc.get("groups"),list) or drc.get("error"):
        return {"error":drc.get("error","缝合后未取得有效原生 DRC 分组") if isinstance(drc,dict) else "缝合后未取得有效原生 DRC 分组"}
    groups={g["name"]:g["count"] for g in drc["groups"]}
    count=drc.get("violationCount")
    if (type(count) is not int or count < 0 or any(type(n) is not int or n <= 0 for n in groups.values())
            or sum(groups.values()) != count):
        return {"error":"缝合后原生 DRC 分组与违规数量不完整或不相符"}
    return {"byCategory":groups}


def run_stitch(sess, log: RunLog, report: dict, spec: DesignSpec | None, pads: dict, board_mil, rp: dict, routed: dict,
               origin: tuple[float, float] = (0, 0), title: str = "", pcb_uuid: str | None = None) -> None:
    """布线后加过孔（V1 地缝合、V2 孤岛补孔、V3 散热），见 design/stitching.py。pads 为板框坐标；routed 与 rp 的铺铜为编辑器坐标。"""
    from .design.stitching import NOPOUR_NAME, Copper, _hulls, classify_islands, island_info, parse_rings, plan_islands, plan_stitching
    ox, oy = origin
    ground = rp["groundNet"]
    lines = [{**l, "x0": l["x0"] - ox, "y0": l["y0"] - oy, "x1": l["x1"] - ox, "y1": l["y1"] - oy} for l in routed.get("lines", [])]
    vias = [{**v, "x": v["x"] - ox, "y": v["y"] - oy} for v in routed.get("vias", [])]
    pours = [{**q, "rect": [q["rect"][0] - ox, q["rect"][1] - oy, q["rect"][2] - ox, q["rect"][3] - oy]} for q in rp["pours"]["pours"]]
    gv = rp["groundVias"]
    via_args = {"net": ground, "holeMil": gv.get("holeMil") or 11.81, "diameterMil": gv.get("diameterMil") or 23.62, "noPourName": NOPOUR_NAME}
    final_vias: list[dict] = []
    with log.step("pcb_stitch") as s:
        returns = []
        if spec is not None and spec.differential_pairs:
            returns = plan_return_vias(rp["differentialPairs"], {"lines": lines, "vias": vias},
                                       ground, pads, tuple(board_mil), _slots_of(rp))
        planned_vias = vias + [{**v, "net": ground, "d": gv["diameterMil"]} for v in returns]
        plan = plan_stitching(pads, tuple(board_mil), ground, lines, planned_vias, pours, _slots_of(rp))
        first = returns + plan["thermal"] + plan["stitch"]
        r1 = sess.invoke("pcb_stitch", {**via_args, "vias": [{"x": v["x"] + ox, "y": v["y"] + oy} for v in first], "drc": False,
                                        "clearNoPour": True, "noPourIds": no_pour_ids(pcb_uuid, log.dir.parent)}, 300000)   # 先删上次去孤岛的禁止覆铜区
        to_board = lambda rings: [[(x - ox, y - oy) for x, y in ring] for ring in rings]
        remember_no_pour(pcb_uuid, [], log.dir.parent)
        top = [to_board(parse_rings(f["polygon"])) for f in r1["fills"] if f["layer"] == 1]
        gnd_pads = [(q["x"], q["y"]) for c in pads.values() for q in c["pads"] if q["net"] == ground]
        anchors = [(v["x"] - ox, v["y"] - oy) for v in r1["vias"] if v["net"] == ground] + gnd_pads
        # V2（design/stitching.py）：缺地过孔的铜皮补过孔；补不进去、又不碰任何地铜的孤岛用禁止覆铜区去掉。
        # 多轮：去掉孤岛后重新铺铜，可能在别处切断细颈、冒出新孤岛（2026-12-07 ch340-3v3-mini：去掉 2 块后又冒出 1 块），
        # 所以复查到没有新的可处理孤岛为止，最多 ISLAND_ROUNDS 轮；最后一轮带 DRC。
        cur_vias = [{**v, "x": v["x"] - ox, "y": v["y"] - oy} for v in r1["vias"]]
        lonely, made, dropped, region_ids, readback, errors, regions = None, [], 0, [], [], [], 0
        r2, rounds = None, 0
        for _ in range(ISLAND_ROUNDS):
            cu = Copper(pads, lines, cur_vias, _hulls(pads), _slots_of(rp))
            isl = plan_islands(top, anchors, pads, lines, cu, ground)
            if lonely is None:
                lonely = isl["need"]
            if not isl["vias"] and not isl["noPour"]:
                break
            rounds += 1
            r2 = sess.invoke("pcb_stitch", {**via_args, "vias": [{"x": v["x"] + ox, "y": v["y"] + oy} for v in isl["vias"]], "drc": True,
                                            "noPour": [[[x + ox, y + oy] for x, y in ring] for ring in isl["noPour"]]}, 300000)
            made += isl["vias"]
            dropped += len(isl["dropped"])
            regions += r2.get("regions") or 0
            region_ids.extend(r2["regionIds"])
            remember_no_pour(pcb_uuid, region_ids, log.dir.parent)
            readback += r2.get("regionReadback") or []
            errors += r2.get("regionErrors") or []
            top = [to_board(parse_rings(f["polygon"])) for f in r2["fills"] if f["layer"] == 1]
            cur_vias = [{**v, "x": v["x"] - ox, "y": v["y"] - oy} for v in r2["vias"]]
            anchors = [(v["x"], v["y"]) for v in cur_vias if v["net"] == ground] + gnd_pads
        if r2 is None:                       # 没有要处理的铜皮：只做 DRC
            r2 = sess.invoke("pcb_stitch", {**via_args, "vias": [], "drc": True}, 300000)
        lonely = lonely or []
        isl = {"dropped": [None] * dropped}
        top2 = [to_board(parse_rings(f["polygon"])) for f in r2["fills"] if f["layer"] == 1]
        anchors2 = [(v["x"] - ox, v["y"] - oy) for v in r2["vias"] if v["net"] == ground] + gnd_pads
        track_only, still = classify_islands(top2, anchors2, pads, lines, ground)
        drc = r2.get("drc") or {}
        final_vias = [{**v, "x": v["x"] - ox, "y": v["y"] - oy} for v in r2["vias"]]
        out = {"thermal": plan["thermal"], "stitch": plan["stitch"], "islandVias": made, "islandsBefore": len(lonely),
               "trackOnly": len(track_only), "islandsRemoved": len(isl["dropped"]), "noPourRegions": regions, "noPourCleared": r1.get("regionsCleared"), "noPourErrors": errors, "noPourReadback": readback, "islandRounds": rounds, "islandsLeft": len(still), "islandsLeftAt": [island_info(top2[k]) for k in still], "topPieces": len(top2), "notes": plan["notes"], "rules": plan["rules"], "drc": drc}
        if returns:
            out["differentialReturnVias"] = returns
        s["output"] = out
        report["pcbDrc"] = final_stitch_drc(drc)
        s["ok"] = report["pcbDrc"].get("byCategory") == {}
        if "error" in report["pcbDrc"]:
            s["error"] = report["pcbDrc"]["error"]
        report["stitching"] = {k: (len(v) if isinstance(v, list) and k in ("thermal", "stitch", "islandVias") else v)
                               for k, v in out.items() if k not in ("rules",)}
        s["summary"] = ("；".join(plan["notes"])
                        + (f"；顶层地铜皮 {len(top2)} 块，缺地过孔 {len(lonely)} 块、补孔 {len(made)} 个" if top2 else "")
                        + (f"、孤岛放不下过孔用禁止覆铜区去掉 {len(isl['dropped'])} 块" if isl["dropped"] else "")
                        + (f"、剩余孤岛 {len(still)} 块" if top2 else "")
                        + (f"、只经地走线连上且放不下过孔 {len(track_only)} 块" if track_only else "")
                        + ("（中心 " + "、".join(f"({i['center'][0]}, {i['center'][1]})" for i in out["islandsLeftAt"]) + " mil，板框坐标）" if still else "")
                        + f"；DRC " + ("0 个错误" if s["ok"] else str(report["pcbDrc"])))
        fills = [(f["layer"], to_board(parse_rings(f["polygon"]))) for f in r2["fills"]]
        routed2 = {"lines": routed.get("lines", []), "vias": r2["vias"]}
        png = render_routed_png(pads if origin == (0, 0) else {r_: {**c, "pads": [{**q, "x": q["x"] + ox, "y": q["y"] + oy} for q in c["pads"]]} for r_, c in pads.items()},
                                tuple(board_mil), routed2, rp["pours"]["pours"], log.dir / "pcb_routed.png",
                                title + f"  vias: ground {len(gv['vias'])} + stitch {len(plan['stitch'])} + island {len(made)} + thermal {len(plan['thermal'])}",
                                rp["direct"]["tracks"], origin=origin,
                                fills=[(ly, [[(x + ox, y + oy) for x, y in ring] for ring in rings]) for ly, rings in fills],
                                copper=(report.get("stackup") or {}).get("copper") or (COPPER_LAYERS[spec.copper_layers] if spec else None))
        md = log.dir / "routing.md"
        if md.exists():
            md.write_text(md.read_text(encoding="utf-8") + "\n## 布线后过孔（地缝合 / 散热）\n\n" + "\n".join(f"- {n}" for n in plan["notes"])
                          + (f"\n- 顶层地铜皮 {len(top2)} 块；缺地过孔 {len(lonely)} 块，补孔 {len(made)} 个" if top2 else "")
                          + (f"；孤岛放不下过孔、用禁止覆铜区去掉 {len(isl['dropped'])} 块" if isl["dropped"] else "")
                          + (f"；剩余孤岛（不碰任何地铜）{len(still)} 块" if top2 else "")
                          + (f"；只经地走线连上、放不下过孔 {len(track_only)} 块" if track_only else "")
                          + f"\n- DRC：" + ("0 个错误" if s["ok"] else str(report["pcbDrc"])) + "\n", encoding="utf-8")
    if report.get("stage") != "route":
        run_silk(sess, log, report, pads, final_vias, board_mil, origin)
    run_via_in_pad(log, report, pads, final_vias)


def pin_pad_mismatch(spec: DesignSpec, fps: dict) -> list[str]:
    """规格用到的引脚号是否都在封装焊盘里。符号引脚号与封装焊盘号不对应的料号（如某些 6P Type-C：符号 A5 / A9 / 13，
    焊盘 1–8）会让排布按引脚找不到焊盘，这里提前说清楚是哪个器件、哪些脚。"""
    out = []
    for ref, pins in spec.pins_by_ref().items():
        fp = fps.get(ref)
        if not fp:
            continue
        nums = {str(q["num"]) for q in fp.get("pads") or []}
        missing = sorted(str(x) for x in pins if str(x) not in nums)
        if missing:
            out.append(f"{ref} 规格用到 {missing}，封装焊盘只有 {sorted(nums)[:12]}")
    return out


def run_silk(sess, log: RunLog, report: dict, pads: dict, vias: list[dict], board_mil, origin: tuple[float, float] = (0, 0)) -> None:
    """丝印位号（实物板）：每个器件的位号放在自己旁边，不上焊盘、不被别的器件盖住，字高线宽按嘉立创工艺（design/silk.py）。
    pads、vias 为板框坐标；编辑器里加上 origin。"""
    from .design.silk import check_designators, plan_designators
    ox, oy = origin
    with log.step("pcb_silk") as s:
        plan = plan_designators(pads, vias, tuple(board_mil))
        items = [{**it, "x": round(it["x"] + ox, 2), "y": round(it["y"] + oy, 2)} for it in plan["items"]]
        r = sess.invoke("pcb_silk", {"items": items}, 180000)
        # 读回逐个比对：每个计划里的位号都要读回，位置、字号、线宽、旋转、显隐与计划一致；之后的 SK3 核对用读回的实际值
        done = {d.get("ref"): d for d in r.get("done", [])}
        back, problems = [], []
        num = lambda v: v if isinstance(v, (int, float)) else None
        for it in plan["items"]:
            d = done.get(it["ref"])
            if d is None or num(d.get("x")) is None or num(d.get("y")) is None:
                problems.append(f"{it['ref']} 位号没有读回")
                continue
            got = {"x": d["x"] - ox, "y": d["y"] - oy, "fontSize": num(d.get("fontSize")), "lineWidth": num(d.get("lineWidth")),
                   "rotation": num(d.get("rotation")), "visible": d.get("visible")}
            diff = [k for k, tol in (("x", 0.5), ("y", 0.5), ("fontSize", 0.1), ("lineWidth", 0.1))
                    if got[k] is None or abs(got[k] - it[k]) > tol]
            if got["rotation"] is None or round(got["rotation"]) % 360 != it["rotation"] % 360:
                diff.append("rotation")
            if bool(got["visible"]) != bool(it["visible"]):
                diff.append("显隐")
            if diff:
                problems.append(f"{it['ref']} 读回与计划不符：{'、'.join(diff)}")
            back.append({**it, **{k: v for k, v in got.items() if v is not None}})
        problems += check_designators(back, pads, vias, tuple(board_mil))
        where: dict[str, int] = {}
        for it in plan["items"]:
            where[it["where"]] = where.get(it["where"], 0) + 1
        s["output"] = {"plan": plan, "editor": r, "problems": problems}
        s["ok"] = not r.get("errors") and not r.get("missing") and not problems and bool(r.get("saved"))
        s["summary"] = (f"位号 {len(plan['items'])} 个（字高 {plan['rules']['textHeightMm']} mm、线宽 {plan['rules']['lineWidthMm']} mm）："
                        + "、".join(f"{k} {v}" for k, v in where.items())
                        + (f"；放不下而隐藏 {plan['hidden']}（装配以坐标文件为准）" if plan["hidden"] else "")
                        + (f"；未找到位号 {r['missing']}" if r.get("missing") else "") + (f"；出错 {r['errors']}" if r.get("errors") else "")
                        + ("；读回核对：" + "；".join(problems) if problems else "；读回核对通过"))
        report["silk"] = {"hidden": plan["hidden"], "problems": problems, "where": where}


def run_via_in_pad(log: RunLog, report: dict, pads: dict, vias: list[dict]) -> None:
    """布线后核对过孔压焊盘（任何网络；散热焊盘内有意打的单独计数），见 design/via_check.py。只提示，不阻塞。pads 与 vias 同一坐标系。"""
    from .design.via_check import summarize, via_in_pad
    with log.step("via_in_pad") as s:
        res = via_in_pad(pads, vias)
        s["output"] = res
        s["summary"] = summarize(res)
        report["viaInPad"] = {"overlaps": res["overlaps"], "thermal": len(res["thermal"]), "vias": res["vias"]}


def run_release(sess, log: RunLog, report: dict, spec: DesignSpec | None, ids: dict, parts: dict | None = None) -> None:
    """发版核对：在编辑器里导出 Gerber / BOM / 坐标文件 / IPC 网表，核对后把下单文件写到运行目录 release/（design 见 release.py）。
    有错误时本步骤不通过（下单文件有问题）；只有提示时通过。spec 为空（单独的 release 命令不给规格）时只做不依赖规格的核对。"""
    from . import release
    name = ids.get("boardName") or (spec.board_name if spec else "") or (spec.name if spec else "board")
    if spec is not None and "critical" not in report:
        run_differential_check(sess, log, report, spec, ids["pcbUuid"])
    with log.step("release", {"board": name}) as s:
        read_args = {"pcbUuid": ids["pcbUuid"]}
        if spec and any(prop.get("topOnly") for prop in spec.net_props.values()):
            read_args["readArcLayers"] = True
        pcb = sess.invoke("pcb_pads", read_args, 120000)
        r = sess.invoke("pcb_export", {"pcbUuid": ids["pcbUuid"], "name": name}, 300000)
        files = {k: base64.b64decode(f["base64"]) for k, f in r["files"].items() if "base64" in f}
        failed = {k: str(f.get("error") or "接口返回空") for k, f in r["files"].items() if "base64" not in f}
        part_class = {c: v.get("partClass") or "" for c, v in (parts or {}).items() if isinstance(v, dict)}
        if "bom" in files:   # BOM 里有、前面没解析过的料号补查一次，用来判断基础库 / 扩展库
            need = sorted({b["lcsc"] for b in release.parse_bom(release.decode_text(files["bom"])) if release.LCSC_RE.fullmatch(b["lcsc"])} - set(part_class))
            if need:
                for c, v in sess.invoke("resolve_parts", {"lcsc": need}).items():
                    part_class[c] = (v.get("partClass") or "") if isinstance(v, dict) else ""
        res = release.check(files, spec, pcb, part_class, failed)
        for message in report.get("critical", {}).get("pending", []):
            res["items"].append(release.err("warn", "PHY", message))
        res["provenance"], more = release.provenance(log.dir, report, ids["pcbUuid"], name, spec.fingerprint if spec else None)
        res["items"] += more
        res["ok"] = not any(i["level"] == "error" for i in res["items"])
        written = release.write_files(log.dir / "release", name, files)
        if "signalIntegrity" in report:
            from .fab import profile
            si = report["signalIntegrity"]
            res["items"].extend(release.err("warn", "SI01", message) for message in si["warnings"])
            if "thicknessComparison" in si:
                res["stats"]["physicalStackup"] = {"reference":si["stackup"],"nominalMm":si["thicknessMm"],
                                                   "matches":si["editorThicknessMatches"],"rows":si["thicknessComparison"]}
            si_file = log.save("release/impedance.json", {**si, "jlcStackup": profile(len(si["layers"]))["stackups"][si["stackup"]],
                                                          "geometryModel": "outer-coated-noncoplanar-90ohm"})
            written.append(si_file.name)
        log.save("release/release.md", release.render_md(name, res, written))
        log.save("release/release.json", {"items": res["items"], "stats": res["stats"], "extended": res["extended"], "files": written,
                                          "provenance": res["provenance"]})
        s["output"] = {"items": res["items"], "stats": res["stats"], "extended": res["extended"], "files": written}
        s["ok"] = res["ok"]
        s["summary"] = release.summarize(res) + f"；下单文件 {log.dir / 'release'}"
    report["release"] = {"ok": res["ok"], "dir": str(log.dir / "release"), "files": written, "provenance": res["provenance"],
                         "errors": [i for i in res["items"] if i["level"] == "error"], "warnings": [i for i in res["items"] if i["level"] == "warn"],
                         "extendedKinds": len(res["extended"].get("extended", [])) if res["extended"] else None}


def run_datasheet(log: RunLog, report: dict, spec: DesignSpec, parts: dict, geom: dict) -> None:
    """读数据手册（本地解析）核对芯片引脚：手册与符号、手册与规格 pinNames。下载或解析失败只记录，不阻塞。"""
    from .datasheet import package_hint, read
    from .verify.pins import datasheet_covers
    with log.step("datasheet_pins") as s:
        out, lines, failed = {}, [], []
        pins = spec.pins_by_ref()
        for p in spec.parts:
            g = geom.get(p.ref) or {}
            if len(g.get("pins", [])) < 3 or p.ref.upper().startswith(("J", "H", "CN", "USB", "K", "SW")):
                continue
            sym = {str(q["pinNumber"]): q["pinName"] for q in g["pins"]}
            info = parts.get(p.lcsc) or {}
            try:
                r = read(p.lcsc, package_hint(info.get("footprint")), len(sym), sym, info.get("manufacturerPart"))
            except Exception as e:  # noqa: BLE001 —— 网络或解析失败不影响后续步骤
                lines.append(f"{p.ref} 读手册失败：{e}")
                continue
            sc = r["symbol"]
            if not r.get("reliable", True):
                out[p.ref] = {"lcsc": p.lcsc, "reliable": False, "coverage": r.get("coverage")}
                from .datasheet import cache_dir
                lines.append(f"{p.ref} 手册中没有可识别的引脚表（常是图片），需人工核对：手册在 {cache_dir() / (p.lcsc + '.pdf')}，"
                             "找「引脚」「Pin」表，核对后把用到的引脚名写进规格 pinNames")
                continue
            want = spec.pin_names.get(p.ref, {})
            bad = [k for k, v in want.items() if k.upper() in r["pins"] and not datasheet_covers(r["pins"][k.upper()]["name"], v, r["pins"][k.upper()].get("function", ""))]
            # 已接线的引脚：手册与符号名称不一致、或手册里没有，要核对（未接线的只计数）。手册可能把同系列多个型号列在一张表里，
            # 解析可能取错列，所以这里提示不拦截；规格 pinNames 明写的名称与手册不符则拦截（规格是模型写的，必须与手册一致）
            wired = set(pins.get(p.ref, {}))
            wired_diff = [f"{d['pin']} 手册 {d['datasheet']} / 符号 {d['symbol']}" for d in sc.get("diff", []) if d["pin"] in wired]
            wired_missing = [m for m in sc.get("missing", []) if m in wired]
            out[p.ref] = {"lcsc": p.lcsc, "symbol": sc, "specMismatch": bad, "wiredDiff": wired_diff, "wiredMissing": wired_missing,
                          "method": r["method"]}
            if bad:
                failed.append(p.ref)
            lines.append(f"{p.ref} 手册与符号 {sc['same']}/{sc['checked']}" + (f"，规格 pinNames 与手册不符 {bad}" if bad else "")
                         + (f"，已接线引脚需核对 {wired_diff}" if wired_diff else "")
                         + (f"，已接线引脚手册里没有 {wired_missing}" if wired_missing else ""))
        # 规格 pinNames 里机器没能对上手册的器件（手册读不到、没有引脚表）：这些引脚名只是设计者自述，交给评审核对
        unverified = {ref: len(names) for ref, names in spec.pin_names.items()
                      if names and (ref not in out or out[ref].get("reliable") is False)}
        if unverified:
            lines.append("规格 pinNames 中 " + "、".join(f"{r}（{n} 脚）" for r, n in sorted(unverified.items()))
                         + " 没有机器读到的手册证据，需人工按手册核对")
        s["output"] = out
        s["ok"] = not failed
        s["summary"] = "；".join(lines) or "没有需要核对的芯片"
        report["datasheet"] = out
        if unverified:
            report["pinNamesUnverified"] = unverified


def _norm_pin(x: str) -> str:
    import re as _re
    return _re.sub(r"[\s_\-#\.()]", "", str(x)).upper()


def run_derating(log: RunLog, report: dict, spec: DesignSpec, parts: dict) -> None:
    """器件降额核对（立创参数 + 规格里的电压 / 电流），不需要 ngspice。不通过只在摘要中标出，不阻塞后续步骤。"""
    from .design.derating import check, summarize
    with log.step("derating") as s:
        res = check(spec, parts)
        bad = [i for i in res["items"] if i["level"] in ("error", "warn")]
        s["output"] = res
        s["advisory"] = bool(bad)
        s["summary"] = ("⚠ " if bad else "") + summarize(res)
        report["derating"] = {"ok": not any(i["level"] == "error" for i in bad), "checked": res["checked"], "passed": res["passed"],
                              "issues": bad, "skipped": res["skipped"]}


def run_floating_pins(log: RunLog, report: dict, spec: DesignSpec, geom: dict) -> None:
    """画图前按符号引脚核对未接引脚（design/lint.py floating_pins）：必须接的未接（L15）即停止；其余列出（L16），不阻塞。
    网表核对只比对规格里写了的连接，规格漏写的引脚要靠这一步发现。"""
    from .design.lint import floating_pins
    with log.step("floating_pins", {"noConnect": sorted(spec.no_connect)}) as s:
        items = floating_pins(spec, geom)
        report["floatingPins"] = s["output"] = items
        s["ok"] = not any(i["level"] == "error" for i in items)
        s["summary"] = "；".join(f"{'✗' if i['level'] == 'error' else '⚠'} {i['code']} {i['message']}" for i in items) or \
            f"符号上的引脚都已接线或写进 noConnect（有意不接 {len(spec.no_connect)} 个）"


def run_sim(log: RunLog, report: dict, spec: DesignSpec, parts: dict, symbols: dict | None = None) -> None:
    """电源网络仿真（ngspice）。没有 ngspice 时跳过；核对不通过只在摘要中标出，不阻塞 PCB 步骤。"""
    from .sim import brief, coverage_summary, find_ngspice, simulate
    with log.step("simulate") as s:
        if not find_ngspice():
            s["advisory"] = True
            s["summary"] = "未找到 ngspice，跳过（安装后自动启用）"
            return
        res = simulate(spec, parts, log.dir / "sim", symbols=symbols)
        lines = brief(res)
        bad = [x for x in lines if x.startswith("✗")]
        s["advisory"] = bool(res.get("error")) or bool(bad)
        s["output"] = res
        if res.get("error"):  # 仿真没跑成：0 项核对，不能写成通过
            s["summary"] = f"⚠ 仿真失败，没有核对任何一项：{res['error']}；模型 sim/sim.cir，输出 sim/sim.log"
        else:
            verdict = "⚠ " + "；".join(bad) if bad else f"全部通过（{len(res['checks'])} 项）"
            s["summary"] = f"{verdict} · {coverage_summary(res['loadCoverage'])} · 详见 sim/sim.md"
        report["simulation"] = {"ok": res.get("ok"), "failed": bad, "error": res.get("error")}
        if "loadCoverage" in res:
            report["simulation"]["loadCoverage"] = res["loadCoverage"]


def build(spec: DesignSpec, cli: EdaCli, run_root: Path, show: bool = False, keep_open: bool | None = None,
          pcb_mode: str = "rules", route: bool = True, target_mode: str = "new-project",
          route_style: str = "chamfer45", signal_width: float | None = None, *, stage: str = "board") -> dict:
    if stage not in ("board", "schematic"):
        raise ValueError("布局和布线使用已有板子的 modify")
    log = RunLog(run_root, spec.name if stage == "board" else f"{spec.name}-{stage}")
    if spec.input_json:
        log.save("spec.json", spec.input_json)
    report: dict = {"stage": stage, "routeRequested": stage == "route" or (stage == "board" and route),
                    "project": spec.name, "runDir": str(log.dir), "ok": False, "pcbMode": pcb_mode, "specSha256": spec.fingerprint}
    keep_open = show if keep_open is None else keep_open
    try:
        with log.step("lint") as s:
            items = lint(spec)
            s["output"], s["ok"] = items, not any(i["level"] == "error" for i in items)
            s["summary"] = lint_summary(items) + "".join(f"；{i['code']} {i['message']}" for i in items if i["level"] != "info")
        report["lint"] = items
        with log.step("environment") as s:
            root = default_project_root()
            target = root / spec.name if root else None
            out = {"executable": cli.executable, "version": cli.version(), "doctor": cli.doctor(),
                   "mode": cli.run(["mode", "query"]), "projectRoot": str(root) if root else None}
            s["output"] = out
            exists = bool(target and (target / f"{spec.name}.eprj3").exists())
            report["targetMode"] = target_mode
            run_mode = str((out.get("mode") or {}).get("mode", "")).upper()
            if run_mode != "HALF_OFFLINE" and not os.environ.get("EASYBOARD_ALLOW_OFFLINE"):
                s["ok"] = False
                s["summary"] = (f"运行模式为 {run_mode or '未知'}：全离线用本地离线器件库，原理图符号与封装可能出错；在线模式工程在云端。"
                                "运行 easyboard doctor --fix 切到半离线后重试")
                raise StepFailed(s["summary"])
            if target_mode == "new-project" and exists:
                s["ok"] = False
                s["summary"] = f"工程已存在：{target}。请与用户确认：新建工程（换名字）、在该工程里新建板子、还是原位修改"
            elif target_mode != "new-project" and not exists:
                s["ok"] = False
                s["summary"] = f"工程不存在：{target}，无法{'新建板子' if target_mode == 'new-board' else '原位修改'}"
            else:
                s["summary"] = f"{out['version']}，模式 {out['mode'].get('mode')}；目标：{ {'new-project': '新建工程', 'new-board': '在已有工程中新建板子'}[target_mode] }"

        path = str(target / f"{spec.name}.eprj3") if target_mode == "new-board" else None
        with log.step("claim_session", {"path": path}) as s:   # 复用用户窗口；清理本程序遗留的僵尸会话；工程被别的运行占用时报 PROJECT_BUSY
            reuse = cli.claim(path)
            s["summary"] = "复用用户打开的编辑器窗口" if reuse else "新开无头会话"
        with cli.session(path=path, headless=not show, keep_open=keep_open or bool(reuse), reuse_id=reuse) as sess:
            report["sessionId"] = sess.id
            lcsc = sorted({p.lcsc for p in spec.parts})
            with log.step("resolve_parts", {"lcsc": lcsc}) as s:
                parts = sess.invoke("resolve_parts", {"lcsc": lcsc})
                s["output"] = parts
                bad = [c for c, v in parts.items() if "error" in v]
                s["ok"] = not bad
                s["summary"] = f"{len(lcsc) - len(bad)}/{len(lcsc)} 个料号解析成功" + (f"，失败 {bad}" if bad else "")
            report["parts"] = {c: {k: v.get(k) for k in ("manufacturerPart", "footprint", "partClass")} for c, v in parts.items()}

            with log.step("symbol_geometry", {"lcsc": lcsc}) as s:
                sym = sess.invoke("symbol_geometry", {"lcsc": lcsc})
                s["output"] = sym
                bad = [c for c, v in sym.items() if "error" in v]
                s["ok"] = not bad
                s["summary"] = f"{len(sym) - len(bad)}/{len(sym)} 个符号几何读取成功"
            geom = {p.ref: sym[p.lcsc] for p in spec.parts}
            run_floating_pins(log, report, spec, geom)
            check_symbol_names(log, report, spec, geom)

            # 在任何工程写入前完成装箱。工作页先用逻辑页名，创建后再绑定编辑器实际首页。
            with log.step("plan_schematic", {"layout": spec.layout, "blocks": spec.blocks}) as s:
                if spec.layout == "manual":
                    pos = spec.schematic_positions()
                    plan = {"mode": "manual", "blocks": [], "pages": [{"name": "P1", "zones": [], "parts": [
                        {"ref": p.ref, "x": pos[p.ref][0], "y": pos[p.ref][1], "rotation": p.rotation} for p in spec.parts]}]}
                else:
                    plan = plan_drawing(spec, geom, spec.layout, spec.blocks or None)
                s["output"] = plan
                over = [b for pg in plan["pages"] for b in pg.get("overflow", [])]
                metrics = [pg.get("metrics") for pg in plan["pages"] if pg.get("metrics")]
                s["summary"] = (f"{plan['mode']}：{len(plan['blocks'])} 个功能块，{len(plan['pages'])} 页"
                                + (f"；超出图框 {over}" if over else "")
                                + (f"；可读性 {metrics[0]}" if len(metrics) == 1 else "") + "；文字示意图 schematic_preview.md")

            with log.step("create_project", {"name": spec.name, "target": target_mode}) as s:
                if path:
                    ids = sess.invoke("add_board", {"name": spec.board_name or spec.name}, 240000)
                else:
                    ids = sess.invoke("create_project", {"friendlyName": spec.name, "projectName": spec.name,
                                                         "description": spec.description}, 180000)
                s["output"] = ids
                s["summary"] = f"{ids['boardName']} = {ids['schematicName']}/{ids['pageName']} + PCB"
                if spec.board_name != ids["boardName"]:
                    s["summary"] += f" · 原板续跑用 project.board={ids['boardName']}"
            report["ids"] = ids
            if stage == "board" and spec.copper_layers > 2:
                run_stackup(sess, log, report, spec, ids["pcbUuid"], configure=True)
            loc = {"projectId": ids["projectUuid"], "schematicName": ids["schematicName"], "pageName": ids["pageName"]}

            if spec.layout in ("manual", "zones"):
                plan["pages"][0]["name"] = ids["pageName"]
            log.save("schematic_plan.json", plan)
            log.save("schematic_preview.md", "\n".join(schematic_ascii(pg, geom, spec.pins_by_ref()) for pg in plan["pages"]))
            report["schematicPlan"] = {"mode": plan["mode"], "blocks": plan["blocks"], "pages": [pg["name"] for pg in plan["pages"]],
                                       "readability": [pg.get("metrics") for pg in plan["pages"]]}

            names = [pg["name"] for pg in plan["pages"]]
            with log.step("prepare_pages", {"names": names}) as s:
                r = sess.invoke("prepare_pages", {"projectId": ids["projectUuid"], "schematicUuid": ids["schematicUuid"], "names": names}, 180000)
                s["output"] = r
                got = [p["name"] for p in r["pages"]][:len(names)]
                page_uuids = {p["name"]: p["uuid"] for p in r["pages"]}
                s["ok"] = len(got) == len(names)
                for pg, actual in zip(plan["pages"], got):   # 改名接口在 CLI 会话中可能不生效：按顺序沿用实际图页名，功能块名在分区框标题上
                    pg["name"] = actual
                s["summary"] = f"图页 {got}" + (f"（改名未生效，规划名 {names} 保留在分区框标题）" if got != names else "")

            page_of = {p["ref"]: pg["name"] for pg in plan["pages"] for p in pg["parts"]}
            at = {p["ref"]: p for pg in plan["pages"] for p in pg["parts"]}
            place_in = {**loc, "parts": [{"ref": p.ref, "libraryUuid": parts[p.lcsc]["libraryUuid"], "name": parts[p.lcsc]["name"],
                                          "x": at[p.ref]["x"], "y": at[p.ref]["y"], "rotation": at[p.ref]["rotation"],
                                          "pageName": page_of[p.ref]} for p in spec.parts]}
            with log.step("place_parts", place_in) as s:
                r = sess.invoke("place_parts", place_in, 180000)
                s["output"] = r
                bad = [p for p in r["placed"] if "error" in p]
                s["ok"] = not bad and r["persisted"].get("ok")
                s["summary"] = f"放置 {len(r['placed']) - len(bad)}/{len(r['placed'])}，落盘 {r['persisted'].get('ok')}"
            prim = {p["ref"]: p["primitiveId"] for p in r["placed"]}

            zones = [{**z, "pageName": pg["name"]} for pg in plan["pages"] for z in pg["zones"]]
            if zones:
                with log.step("draw_zones", {"zones": zones}) as s:
                    r = sess.invoke("draw_zones", {"projectId": ids["projectUuid"], "schematicName": ids["schematicName"], "zones": zones})
                    s["output"] = r
                    bad = [z["title"] for z in r["zones"] if not z["ok"]]
                    s["ok"] = not bad
                    s["summary"] = f"分区框 {len(zones) - len(bad)}/{len(zones)}"

            pins = spec.pins_by_ref()
            named = set(spec.nets)
            if spec.layout != "manual":
                items = {"projectId": ids["projectUuid"], "schematicName": ids["schematicName"], "pageUuids": page_uuids,
                         "wires": [{**w, "pageName": pg["name"]} for pg in plan["pages"] for w in pg["wires"]],
                         "flags": [{**f, "pageName": pg["name"]} for pg in plan["pages"] for f in pg["flags"]]}
                named = {w["net"] for w in items["wires"] if w.get("net")} | {f["net"] for f in items["flags"]}
                with log.step("draw_wires", items) as s:
                    r = sess.invoke("draw_items", items, 300000)
                    s["output"] = r
                    s["ok"] = not r["wires"]["failed"] and not r["flags"]["failed"] and r["persisted"].get("ok")
                    s["summary"] = (f"导线 {r['wires']['total'] - len(r['wires']['failed'])}/{r['wires']['total']}"
                                    f"（其中网络标签 {sum(1 for w in items['wires'] if w.get('net'))}），"
                                    f"电源/地符号 {r['flags']['total'] - len(r['flags']['failed'])}/{r['flags']['total']}")
            wire_in = {**loc, "stub": SCH_STUB, "components": {
                ref: {"primitiveId": prim[ref], "pageName": page_of[ref], "pins": pins[ref],
                      **({"expectNames": spec.pin_names[ref]} if ref in spec.pin_names else {})}
                for ref in pins if pins[ref]}}
            if spec.layout == "manual":
                with log.step("wire_nets", wire_in) as s:
                    r = sess.invoke("wire_nets", wire_in, 240000)
                    s["output"] = r
                    bad = [w for w in r["wires"] if not w.get("ok")]
                    s["ok"] = not bad
                    s["summary"] = f"引出线 {len(r['wires']) - len(bad)}/{len(r['wires'])}"

            run_electrical(sess, log, report, spec, ids, parts, geom, sym, named)
            if stage == "board":
                run_pcb(sess, log, report, spec, ids, pcb_mode, route, route_style, signal_width)

            with log.step("project_tree") as s:
                v = project_tree(target)
                expect = ids.get("boardsBefore", 0) + 1  # 新建工程：1 块；在已有工程中新建板子：原有数量 + 1
                v["expectBoards"] = expect
                v["newBoardPresent"] = ids["boardName"] in v.get("boardNames", [])
                s["output"] = v
                s["ok"] = v.get("boards") == expect and v["newBoardPresent"]
                s["summary"] = (f"磁盘上的工程含 Board {v.get('boards')} 个（应为 {expect}）、原理图 {v.get('schematics')} 个、"
                                f"PCB {v.get('pcbs')} 个；新板子「{ids['boardName']}」{'已在' if v['newBoardPresent'] else '不在'}工程中")
            if stage == "board" and route and pcb_mode != "autolayout":   # 最后一步：导出下单文件并核对（布线完成、过孔打完之后）
                run_release(sess, log, report, spec, ids, parts)
            report["ok"] = True
    except (EdaError, StepFailed) as e:
        report["error"] = str(e)
    finally:
        report["steps"] = log.steps
        log.save("report.json", report)
        log.save("report.md", render_markdown(report))
        from .iteration import save_handoff
        save_handoff(log.dir, announce=True)
    return report


def schematic_check(sess, run_dir: Path, page: str, name: str) -> dict:
    """保留原图分辨率，使用编辑器原生文件传输，避开 CLI JSON 的 8 MiB 上限。"""
    with tempfile.TemporaryDirectory(dir=run_dir) as tmp:
        source = Path(tmp).resolve() / "schematic-export"
        result = sess.invoke("schematic_check", {"pageUuid": page, "netlistName": name,
                                                "imagePath": source.as_posix()}, 180000)
        expected = result.pop("image")["size"]
        if not source.is_file() or source.stat().st_size != expected or expected <= 0:
            raise EdaError("SCHEMATIC_EXPORT", "编辑器返回的原理图文件长度与实际文件不符")
        result["imageFiles"] = unpack_schematic(source, run_dir)
        return result


def unpack_schematic(source: Path, run_dir: Path) -> list[str]:
    if zipfile.is_zipfile(source):
        out = run_dir / "schematic_png"
        out.mkdir(exist_ok=True)
        with zipfile.ZipFile(source) as z:
            members = [i for i in z.infolist() if i.filename.lower().endswith(".png")]
            names = [Path(i.filename).name for i in members]
            if not names or len(set(names)) != len(names):
                raise EdaError("SCHEMATIC_EXPORT", "编辑器导出包中缺少 PNG 或图页名重复")
            for member, name in zip(members, names):
                with z.open(member) as src, (out / name).open("wb") as dest:
                    shutil.copyfileobj(src, dest)
        return [str(out / n) for n in names]
    with source.open("rb") as f:
        if f.read(8) != b"\x89PNG\r\n\x1a\n":
            raise EdaError("SCHEMATIC_EXPORT", "编辑器导出的原理图不是 PNG 或 ZIP")
    dest = run_dir / "schematic.png"
    source.replace(dest)
    return [str(dest)]


def project_tree(project_dir: Path | None) -> dict:
    """读磁盘上的 .eprj3 清单，统计 Board / 原理图 / PCB 数量，用于发现重复建档。"""
    if not project_dir:
        return {"error": "未知工程目录"}
    f = project_dir / f"{project_dir.name}.eprj3"
    try:
        prof = json.loads(f.read_text(encoding="utf-8")).get("profile", {})
    except (OSError, ValueError) as e:
        return {"error": str(e)}
    return {"file": str(f), "boards": len(prof.get("boards", {})),
            "boardNames": [b.get("title") for b in prof.get("boards", {}).values()],
            "schematics": len(prof.get("schematics", {})), "pcbs": len(prof.get("pcbs", {}))}


def render_markdown(r: dict) -> str:
    lines = [f"# {r['project']} · {r.get('stage', 'board')} 运行报告", "",
             f"结果：{'通过' if r.get('ok') else '未完成'}" + (f"（{r['error']}）" if r.get("error") else ""), "",
             "| # | 步骤 | 结果 | 耗时 (s) | 说明 |", "| --- | --- | --- | --- | --- |"]
    for i, s in enumerate(r.get("steps", []), 1):
        lines.append(f"| {i} | {s['name']} | {'✓' if s['ok'] else '✗'} | {s.get('seconds', '')} | "
                     f"{(s.get('summary') or s.get('error', '')).replace('|', '/')} |")
    if r.get("layout", {}).get("decoupling"):
        lines += ["", "去耦电容到芯片中心距离：", ""]
        lines += [f"- {d['cap']} → {d['ic']}（{d['net']}）：{d['centerDistanceMm']} mm{'' if d['ok'] else '，超过限值'}"
                  for d in r["layout"]["decoupling"]]
    lines += ["", f"各步骤的完整输入输出见 `steps/`，网表见 `netlist.enet`。"]
    return "\n".join(lines) + "\n"


def check_symbol_names(log, report, spec, geom):
    # 按手册核对符号引脚名（符号几何里已有引脚名，画图前即可核对）
    with log.step("pin_names", spec.pin_names) as s:
        checks = []
        for ref, names in spec.pin_names.items():
            by_num = {str(q["pinNumber"]): q["pinName"] for q in geom[ref]["pins"]}
            for num, want in names.items():
                got = by_num.get(str(num), "")
                checks.append({"pin": f"{ref}.{num}", "datasheet": want, "symbol": got,
                               "ok": pin_name_matches(got, want)})
        bad = [c for c in checks if not c["ok"]]
        s["output"] = checks
        s["ok"] = not bad
        # pinNames 是设计者（模型）照手册填写的，这里只比对它与符号，不是机器读手册的证据（那在 datasheet_pins）
        s["summary"] = (f"符号引脚名与规格 pinNames 一致 {len(checks) - len(bad)}/{len(checks)}" + (f"；不一致 {bad}" if bad else "")
                        + "（pinNames 由设计者填写，手册证据见 datasheet_pins）")
    report["pinNameCheck"] = {"checked": len(checks), "mismatch": bad}


def run_electrical(sess, log, report, spec, ids, parts, geom, sym, named):
    """所有阶段从原理图实读网表，复用同一套电气核对与仿真。"""
    with log.step("schematic_check") as s:
        r = schematic_check(sess, log.dir, ids["pageUuid"], spec.name)
        raw = r.pop("netlistText")
        if not raw:
            raise EdaError("SCHEMATIC_EXPORT", "原理图网表为空")
        netlist = json.loads(raw)
        log.save("netlist.enet", netlist)
        r["drcSummary"] = summarize_sch_drc(r.pop("drc"))
        from .design.native_checks import schematic_notes
        pages = r["componentChecks"]
        notes = schematic_notes(pages)
        report["schematicOverlaps"] = {"pages": len(pages), "checked": sum(p["checkedCount"] for p in pages),
                                        "pending": notes}
        s["output"] = r
        s["ok"] = bool(netlist) and r["consistent"]["ok"]
        drc = r["drcSummary"]
        if "raw" in drc:
            s["advisory"] = True
            s["summary"] = f"原理图 DRC 未返回明细 {drc['raw']}"
        else:
            s["advisory"] = drc["errors"] > 0
            s["summary"] = f"网表已导出，原理图 DRC {drc['byTypeRule']}"
        s["summary"] += f"，包围盒检查 {len(pages)} 页 {report['schematicOverlaps']['checked']} 件"
        if notes:
            s["advisory"] = True
            s["summary"] = "、".join(notes) + "。 " + s["summary"]
    report["schematicDrc"] = r["drcSummary"]

    with log.step("verify_netlist") as s:
        v = verify_netlist(netlist, spec, named)
        s["output"] = v
        s["ok"] = v["ok"]
        s["summary"] = (f"连接 {v['matched']}/{v['connections']} 一致（按连通关系；核对网络名 {len(named)} 个），"
                        f"多连 {len(v['unexpected'])}，料号不符 {len(v['wrongPart'])}，多余器件 {len(v['unexpectedParts'])}"
                        + (f"，重复位号 {v['duplicateParts']}" if v["duplicateParts"] else "")
                        + (f"；问题 {v['mismatch']}" if v["mismatch"] else ""))
    report["netlist"] = v
    run_datasheet(log, report, spec, parts, geom)
    run_derating(log, report, spec, parts)
    run_sim(log, report, spec, parts, sym)
    return netlist


def pcb_mismatches(pcb, netlist):
    """布线前逐个核对实际料号和每个接网焊盘，包含编辑器局部网络名。"""
    pins, parts = netlist_pins(netlist)
    errors = []
    for ref in sorted(set(pcb["pads"]) ^ set(parts)):
        errors.append(f"{ref} 只存在于一侧")
    for ref in sorted(set(pcb["pads"]) & set(parts)):
        component = pcb["pads"][ref]
        if component["lcsc"] != parts[ref]:
            errors.append(f"{ref} 料号 {component['lcsc']} 与 {parts[ref]} 不符")
        seen = set()
        for pad in component["pads"]:
            num = pad["num"]
            seen.add(num)
            if pad["net"] != pins[ref].get(num, ""):
                errors.append(f"{ref}.{num} 网络 {pad['net']} 与 {pins[ref].get(num)} 不符")
        for num, net in pins[ref].items():
            if net and num not in seen:
                errors.append(f"{ref}.{num} 缺少焊盘")
    return errors


def refresh_schematic(sess, log, report, spec, ids, parts, geom, wanted, created):
    with log.step("sch_scan") as s:   # 只读：全部图页与每页上的器件
        scan = sess.invoke("sch_scan", {"schematicUuid": ids["schematicUuid"]}, 240000)["pages"]
        s["output"] = scan
        s["summary"] = "；".join(f"{q['name']} {len(q['parts'])} 个器件" for q in scan)
    with log.step("plan_schematic", {"layout": spec.layout}) as s:
        if spec.layout == "manual":
            pos = spec.schematic_positions()
            plan = {"mode": "manual", "blocks": [], "pages": [{"name": "P1", "zones": [], "wires": [], "flags": [], "parts": [
                {"ref": q.ref, "x": pos[q.ref][0], "y": pos[q.ref][1], "rotation": q.rotation} for q in spec.parts]}]}
        else:
            plan = plan_drawing(spec, geom, spec.layout, spec.blocks or None)
        actions = plan_page_actions(scan, plan["pages"], single=spec.layout != "pages",
                                    want_lcsc=wanted, created_parts=created)
        s["output"] = {"plan": plan, "actions": actions}
        log.save("schematic_plan.json", plan)
        log.save("schematic_preview.md", "\n".join(schematic_ascii(q, geom, spec.pins_by_ref()) for q in plan["pages"]))
        metrics = [q.get("metrics") for q in plan["pages"] if q.get("metrics")]
        s["summary"] = (f"{plan['mode']}：{len(plan['pages'])} 页；" + summarize_pages(actions)
                        + (f"；可读性 { {k: metrics[0][k] for k in ('labels', 'flags', 'crossings', 'wiresThroughParts', 'overlaps')} }" if len(metrics) == 1 else ""))
    report["readability"] = metrics[0] if len(metrics) == 1 else metrics
    lib = {q.ref: parts[q.lcsc] for q in spec.parts}
    refresh_in = {"projectId": ids["projectUuid"], "schematicUuid": ids["schematicUuid"], "schematicName": ids["schematicName"],
                  "pages": actions["pages"], "perPage": actions["perPage"],
                  "add": [{**q, "libraryUuid": lib[q["ref"]]["libraryUuid"], "name": lib[q["ref"]]["name"],
                           "lcsc": wanted[q["ref"]]} for q in actions["add"]]}
    with log.step("sch_refresh", refresh_in) as s:
        timeout = 300000 + 1500 * len(refresh_in["add"])  # 源数据逐次落盘
        r = sess.invoke("sch_refresh", refresh_in, timeout)
        bad = ([q for q in r["placed"] if "error" in q] + [{"ref": d, "error": "器件引用丢失"} for d in r["lostDevice"]]
               + [q for q in r["pageLog"] if not q.get("ok")] + r["writeErrors"])
        if not r["persisted"]["ok"]:
            bad.append({"error": "原理图未完成落盘", "detail": r["persisted"]})
        kept_name = [f"{q['name']}→{q['actual']}" for q in r["pageLog"] if q.get("ok") and not q.get("renamed")]
        s["output"], s["ok"] = r, not bad
        cnt = {k: sum(1 for q in r["placed"] if q.get("action") == k) for k in ("moved", "added", "repaged", "readded", "replaced")}
        s["summary"] = ("器件 " + "、".join(f"{ {'moved': '就地移动', 'added': '新增', 'repaged': '换页', 'readded': '重放', 'replaced': '换料'}[k]} {v}" for k, v in cnt.items() if v)
                        + (f"；页面上有但规格中没有、保留不动：{actions['keptNotInSpec']}" if actions["keptNotInSpec"] else "")
                        + (f"；图页改名未生效、沿用实际名 {kept_name}" if kept_name else "")
                        + (f"；失败 {bad}" if bad else ""))
        if cnt["added"] + cnt["repaged"] + cnt["readded"] + cnt["replaced"]:
            s["summary"] += "；新增 / 换页 / 重放 / 换料的器件在 PCB 中按新器件导入、位置未定，需要时加 --relayout 重新排布"
    report["pages"] = r["pages"]
    new_in_pcb = [q["ref"] for q in r["placed"] if q.get("action") in ("added", "repaged", "readded", "replaced") and "error" not in q]
    name_of = r.get("nameOf") or {}
    page_uuids = {name_of.get(q["name"], q["name"]): r["uuidOf"].get(q["name"]) or q["uuid"] for q in actions["pages"]}
    for q in plan["pages"]:            # 改名不生效时按图页实际名继续（功能块名保留在分区框标题上）
        q["name"] = name_of.get(q["name"], q["name"])
    zones = [{**z, "pageName": q["name"]} for q in plan["pages"] for z in q.get("zones", [])]
    if zones:
        with log.step("draw_zones") as s:
            z = sess.invoke("draw_zones", {"projectId": ids["projectUuid"], "schematicName": ids["schematicName"], "zones": zones})
            s["output"], s["ok"] = z, all(q["ok"] for q in z["zones"])
            s["summary"] = f"分区框 {len(z['zones'])}"
    named = set(spec.nets)
    if spec.layout != "manual":
        items = {"projectId": ids["projectUuid"], "schematicName": ids["schematicName"], "pageUuids": page_uuids,
                 "wires": [{**w, "pageName": q["name"]} for q in plan["pages"] for w in q["wires"]],
                 "flags": [{**f, "pageName": q["name"]} for q in plan["pages"] for f in q["flags"]]}
        named = {w["net"] for w in items["wires"] if w.get("net")} | {f["net"] for f in items["flags"]}
        with log.step("draw_wires") as s:
            r2 = sess.invoke("draw_items", items, 300000)
            s["output"], s["ok"] = r2, not r2["wires"]["failed"] and not r2["flags"]["failed"]
            s["summary"] = f"导线 {r2['wires']['total']}，电源/地符号 {r2['flags']['total']}"
    else:
        prim = {q["ref"]: q["primitiveId"] for q in r["placed"] if q.get("primitiveId")}
        page_of = {q["ref"]: q["pageName"] for q in r["placed"] if q.get("pageName")}
        pins = spec.pins_by_ref()
        wire_in = {"projectId": ids["projectUuid"], "schematicName": ids["schematicName"], "pageName": actions["pages"][0]["name"],
                   "stub": SCH_STUB, "components": {
                       ref: {"primitiveId": prim[ref], "pageName": page_of[ref], "pins": pins[ref],
                             **({"expectNames": spec.pin_names[ref]} if ref in spec.pin_names else {})}
                       for ref in pins if pins[ref] and ref in prim}}
        with log.step("wire_nets", wire_in) as s:
            r2 = sess.invoke("wire_nets", wire_in, 240000)
            bad = [w for w in r2["wires"] if not w.get("ok")]
            s["output"], s["ok"] = r2, not bad
            s["summary"] = f"引出线 {len(r2['wires']) - len(bad)}/{len(r2['wires'])}"
    return named, new_in_pcb


def sync_pcb(sess, log, ids, wanted, retired):
    with log.step("pcb_import", {"retiredRefs": retired}) as s:
        r = sess.invoke("pcb_import", {"pcbUuid": ids["pcbUuid"], "schematicUuid": ids["schematicUuid"]}, 180000)
        actual = {}
        for part in r["components"]:
            actual.setdefault(part["ref"], []).append(part["lcsc"])
        mismatched = [{"ref": ref, "want": lcsc, "got": actual.get(ref, [])}
                      for ref, lcsc in wanted.items() if actual.get(ref) != [lcsc]]
        residual = [part for part in r["components"] if part["ref"] in retired]
        s["output"] = {**r, "mismatched": mismatched, "residual": residual}
        s["ok"] = r["imported"] and not mismatched and not residual
        s["summary"] = (f"导入原理图变更 {r['imported']}，规格器件 {len(wanted) - len(mismatched)}/{len(wanted)}"
                        + (f"；器件不符 {mismatched}" if mismatched else "")
                        + (f"；仍有旧器件 {residual}" if residual else ""))


def clear_pcb(sess, log, ids):
    with log.step("pcb_clear") as s:
        r = sess.invoke("pcb_clear", {"pcbUuid": ids["pcbUuid"], "noPourName": NOPOUR_NAME, "noPourIds": no_pour_ids(ids["pcbUuid"], log.dir.parent)}, 180000)   # 连同去孤岛的禁止覆铜区
        remember_no_pour(ids["pcbUuid"], [], log.dir.parent)
        s["output"], s["summary"] = r, f"删除 {r['removed']}，保留器件 {r['components']} 个"


def modify(spec: DesignSpec, cli: EdaCli, run_root: Path, show: bool = False, route_style: str | None = None,
           signal_width: float | None = None, relayout: bool = False, *, route: bool = True, stage: str = "board") -> dict:
    """按阶段原位操作。布局和布线只读原理图，布线沿用编辑器的器件坐标。"""
    if stage not in ("board", "schematic", "layout", "route"):
        raise ValueError(f"未知设计阶段 {stage}")
    if stage == "route":
        if relayout or not route:
            raise ValueError("仅布线需要保留布局并启用布线")
        if route_style is None:
            route_style = "chamfer45"
    log = RunLog(run_root, spec.name + ("-modify" if stage == "board" else "-" + stage))
    if spec.input_json:
        log.save("spec.json", spec.input_json)
    report: dict = {"stage": stage, "routeRequested": stage == "route" or (stage == "board" and route),
                    "project": spec.name, "board": spec.board_name, "runDir": str(log.dir), "ok": False, "targetMode": "modify",
                    "specSha256": spec.fingerprint}
    root = default_project_root()
    path = str(root / spec.name / f"{spec.name}.eprj3") if root else None
    try:
        with log.step("lint") as s:
            items = lint(spec)
            s["output"], s["ok"] = items, not any(i["level"] == "error" for i in items)
            s["summary"] = lint_summary(items) + "".join(f"；{i['code']} {i['message']}" for i in items if i["level"] != "info")
        report["lint"] = items
        with log.step("environment") as s:
            exists = bool(path and Path(path).exists())
            s["ok"] = exists and bool(spec.board_name)
            s["summary"] = (f"原位修改 {path} 中的板子「{spec.board_name}」" if s["ok"]
                            else "需要已存在的工程和规格中的 project.board")
        with log.step("claim_session", {"path": path}) as s:   # 复用用户窗口；清理本程序遗留的僵尸会话；工程被别的运行占用时报 PROJECT_BUSY
            reuse = cli.claim(path)
            s["summary"] = "复用用户打开的编辑器窗口" if reuse else "新开无头会话"
        with cli.session(path=path, headless=not show, keep_open=show or bool(reuse), reuse_id=reuse) as sess:
            with log.step("find_board", {"board": spec.board_name}) as s:
                ids = sess.invoke("find_board", {"board": spec.board_name}, 120000)
                s["output"] = ids
                s["summary"] = f"{ids['boardName']} = {ids['schematicName']}/{ids['pageName']} + PCB"
            report["ids"] = ids
            if stage in ("board", "route"):
                run_stackup(sess, log, report, spec, ids["pcbUuid"], configure=False)
            lcsc = sorted({p.lcsc for p in spec.parts})
            with log.step("resolve_parts", {"lcsc": lcsc}) as s:
                parts = sess.invoke("resolve_parts", {"lcsc": lcsc})
                bad = [c for c, v in parts.items() if "error" in v]
                s["output"], s["ok"] = parts, not bad
                s["summary"] = f"{len(lcsc) - len(bad)}/{len(lcsc)} 个料号解析成功"
            with log.step("symbol_geometry", {"lcsc": lcsc}) as s:
                sym = sess.invoke("symbol_geometry", {"lcsc": lcsc})
                s["output"], s["ok"] = sym, not [c for c, v in sym.items() if "error" in v]
                s["summary"] = "符号几何读取完成"
            geom = {p.ref: sym[p.lcsc] for p in spec.parts}
            run_floating_pins(log, report, spec, geom)
            check_symbol_names(log, report, spec, geom)
            wanted = {q.ref: q.lcsc for q in spec.parts}
            created = created_schematic_parts(run_root, ids) if stage != "route" else set()
            retired = sorted({ref for ref, _ in created if ref not in wanted})
            if stage in ("board", "schematic"):
                named, new_in_pcb = refresh_schematic(sess, log, report, spec, ids, parts, geom, wanted, created)
            else:
                # 局部短线可用编辑器自动名。参与供电、差分或显式规则的网络须能按名找到。
                named = spec.differential_nets | set(spec.net_props) | {
                    net for net in spec.nets if net_kind(net, spec.net_props) in ("ground", "power")}
            netlist = run_electrical(sess, log, report, spec, ids, parts, geom, sym, named)
            if stage == "schematic":
                report["ok"] = True
                return report
            if stage == "layout":
                with log.step("pcb_inventory") as s:
                    state = sess.invoke("pcb_pads", {"pcbUuid": ids["pcbUuid"], "inventory": True}, 120000)
                    occupied = bool(state["pads"] or state["outline"] or state["lines"] or state["vias"] or state["graphics"])
                    s["output"] = {"occupied": occupied, "outline": state["outline"], "parts": len(state["pads"])}
                    s["ok"] = relayout or not occupied
                    s["summary"] = ("已有布局，确认允许清除板框、走线、过孔和覆铜后用 --relayout" if not s["ok"]
                                    else f"已有器件 {len(state['pads'])} 个")
                run_stackup(sess, log, report, spec, ids["pcbUuid"], configure=not occupied)
            if stage in ("board", "layout"):
                sync_pcb(sess, log, ids, wanted, retired)
                if relayout:
                    clear_pcb(sess, log, ids)
                if relayout or stage == "layout":
                    run_pcb(sess, log, report, spec, ids, "rules", stage == "board" and route,
                            route_style or "chamfer45", signal_width, import_schematic=False)
                    report["ok"] = True
                    return report
            if stage == "board" and new_in_pcb:   # 新增 / 换页 / 重放的器件在 PCB 中是新器件，没有排布位置；不加 --relayout 时到此为止，给出明确的处理办法
                with log.step("pcb_new_parts", {"refs": new_in_pcb}) as s:
                    s["ok"] = False
                    s["summary"] = (f"原理图已完成并核对；PCB 中新导入的器件 {new_in_pcb} 还没有排布位置。"
                                    "征得用户同意后加 --relayout 重新排布和布线（会清除工作板上的走线、过孔和覆铜，包含人工绘制的铜），"
                                    "或在编辑器里摆好这些器件后再运行一次 modify")
            with log.step("pcb_pads") as s:
                pp = sess.invoke("pcb_pads", {"pcbUuid": ids["pcbUuid"], "inventory": stage == "route"}, 120000)
                s["output"] = {"outline": pp["outline"], "parts": len(pp["pads"]), "pads": pp["pads"]}
                s["ok"] = bool(pp["outline"])
                s["summary"] = f"读回 {len(pp['pads'])} 个器件焊盘，板框 {pp['outline']}"
                if stage == "route":
                    if "previousPours" in pp:
                        report["previousPours"] = s["output"]["previousPours"] = pp["previousPours"]
                    problems = pcb_mismatches(pp, netlist)
                    s["output"]["mismatches"] = problems
                    if problems:
                        s["ok"] = False
                        s["summary"] = f"PCB 与原理图不一致，先同步上游设计 {problems}"
            box = pp["outline"]
            board_mil = (box[2] - box[0], box[3] - box[1])
            report["boardMm"] = [round(v / MM_TO_MIL, 1) for v in board_mil]
            if not route:
                report["ok"] = True
                return report
            pads = {r_: {**c, "x": c["x"] - box[0], "y": c["y"] - box[1],
                         "pads": [{**q, "x": q["x"] - box[0], "y": q["y"] - box[1]} for q in c["pads"]]} for r_, c in pp["pads"].items()}
            pour = reference_ground(spec)
            sh = lambda x, y: (x - box[0], y - box[1])
            old_lines = [{**l, "x0": sh(l["x0"], l["y0"])[0], "y0": sh(l["x0"], l["y0"])[1], "x1": sh(l["x1"], l["y1"])[0],
                          "y1": sh(l["x1"], l["y1"])[1]} for l in pp.get("lines", []) if l["net"] == pour]
            old_vias = [{**v, "x": v["x"] - box[0], "y": v["y"] - box[1]} for v in pp.get("vias", []) if v["net"] == pour]
            slots = run_fp_slots(sess, log, ids["pcbUuid"], pads)   # 槽孔换算到板框坐标系（pads 已平移到板框原点）
            first_ground = stage == "route" and not old_lines and not old_vias
            with log.step("plan_routing", {"style": route_style, "keptGround": {"lines": len(old_lines), "vias": len(old_vias)}}) as s:
                rp = plan_routing(spec, pads, board_mil, route_style or "chamfer45", signal_width, make_ground=first_ground, slots=slots,
                                  existing_lines=old_lines, existing_vias=old_vias)
                for q in rp["pours"]["pours"]:  # 规划在板框坐标系内完成，写回时平移到编辑器坐标
                    q["rect"] = [q["rect"][0] + box[0], q["rect"][1] + box[1], q["rect"][2] + box[0], q["rect"][3] + box[1]]
                shift_tracks(rp["direct"], box[0], box[1])
                log.save("routing_plan.json", rp)
                log.save("pcb_rules.json", {"netProps": rp["netProps"], "widthClasses": rp["widthClasses"], "pours": rp["pours"]})
                s["output"] = {"direct": rp["direct"]["stats"], "left": rp["direct"]["left"]}
                s["summary"] = route_summary(rp) + ("（首次布地）" if first_ground else "（保留已有地过孔）")
            pplan = rp["pours"]
            with log.step("pcb_repour", pplan) as s:
                r = sess.invoke("pcb_repour", {"pours": pplan["pours"]}, 240000)
                report["pcbDrc"] = summarize_pcb_drc(r.get("drc"))
                empty = [f"{f['net']}/L{f['layer']}" for f in r["fills"] if not f["fillCount"]]
                cats = report["pcbDrc"].get("byCategory") or {}
                s["output"], s["ok"] = {**r, "drcSummary": report["pcbDrc"]}, not empty and (not cats or bool(route_style))
                s["summary"] = (f"删除旧覆铜 {r['deleted']} 块，重建 " + "、".join(f"{f['net']}/L{f['layer']}(铜皮 {f['fillCount']})" for f in r["fills"])
                                + f"；DRC {'0 个错误' if not cats else cats}" + (f"；未铺出 {empty}" if empty else ""))
            report["pours"] = r["fills"]
            report["plannedPours"] = r["fills"]
            if route_style:  # 按固定方案重布信号线：先直连，再由引擎布剩余连接；地过孔、器件位置不动
                classes = rp["widthClasses"]
                tracks = [{k: tr[k] for k in ("net", "layer", "width", "points")} for tr in rp["direct"]["tracks"]]
                gv = rp["groundVias"]
                ground = [{**v, "x": v["x"] + box[0], "fromX": v["fromX"] + box[0],
                           "y": v["y"] + box[1], "fromY": v["fromY"] + box[1]} for v in gv["vias"]] if first_ground else []
                with log.step("pcb_reroute", {"style": route_style, "classes": classes, "tracks": tracks}) as s:
                    per_job, request_ms = route_job_budgets(spec.copper_layers, 2 if rp["fallbackEngine"] else 1, spec.routing.get("engineTimeoutSeconds"))
                    r = sess.invoke("pcb_route", {"timeoutMs":per_job, "slotExclusions": routing_exclusions(slots, box[:2]), "pourNet": pour, "createGround": False, "clearSignal": True,
                                                  "vias": ground, "trackMil": gv.get("trackMil"),
                                                  "engine": rp["engine"], "fallbackEngine": rp["fallbackEngine"], "layerStack": rp["layerStack"], "tracks": tracks,
                                                  "signalVias": [{**v, "x": v["x"] + box[0], "y": v["y"] + box[1]} for v in rp["direct"].get("vias", [])],
                                                  "teardrops": [{**t, "poly": [[x + box[0], y + box[1]] for x, y in t["poly"]]} for t in rp.get("teardrops", [])],
                                                  "holeMil": rp["groundVias"].get("holeMil"), "diameterMil": rp["groundVias"].get("diameterMil")}, request_ms)
                    if rp["engine"].get("nativePairs"):
                        from .design.native_checks import native_pair_notes
                        report["nativePairNotes"] = list(native_pair_notes(r["steps"]))
                    shape_summary = clean_route_shape(sess, r, rp, pads, board_mil, (box[0], box[1]), before=pp)
                    apply_local_zones(sess, r, rp, spec, ids["pcbUuid"], log.dir.parent, pp["pads"], box)
                    report["pours"] = r["fills"]
                    report["pcbDrc"] = summarize_pcb_drc(r.get("drc"))
                    cats = report["pcbDrc"].get("byCategory") or {}
                    st_ = r.get("stats") or {}
                    s["output"], s["ok"] = {**r, "drcSummary": report["pcbDrc"]}, (not cats or ground_opens_before_stitch(r.get("drc"),rp["groundNet"])) and str((r.get("status") or {}).get("state")).lower() == "completed"
                    kept = verify_kept(rp["direct"]["tracks"], (r.get("routed") or {}).get("lines", []))
                    png = render_routed_png(pp["pads"], board_mil, r.get("routed") or {}, pplan["pours"], log.dir / "pcb_routed.png",
                                            f"{spec.board_name} rerouted [{route_style}]  direct {kept['kept']}/{kept['segments']} kept",
                                            rp["direct"]["tracks"], origin=(box[0], box[1]), copper=COPPER_LAYERS[spec.copper_layers])
                    s["output"]["directKept"] = kept
                    s["ok"] = s["ok"] and not kept["missing"]
                    log.save("routing.md", render_routing_md(rp, r, kept))
                    s["summary"] = (f"风格 {route_style}；线宽 " + "、".join(f"{c['width']:g} mil {c['nets']}" for c in classes)
                                    + f"；直连 {rp['direct']['stats']['direct']} 条（直线 {rp['direct']['stats']['straight']}），线段保留 {kept['kept']}/{kept['segments']}"
                                    + f"；横竖走线占 {st_.get('orthoRatio')}，信号过孔 {st_.get('vias')}"
                                    + (f"；泪滴 {r['teardropLoop']['created']} 个" + (f"，DRC 验收删去 {r['teardropLoop']['removedByDrc']} 个" if r['teardropLoop'].get('removedByDrc') else "")
                                       if (r.get("teardropLoop") or {}).get("created") else "")
                                    + f"；DRC {'0 个错误' if not cats else cats}" + shape_summary)
                report["routing"] = {"style": route_style, "widthClasses": classes, "stats": r.get("stats")}
                if "shape" in r:
                    report["routing"]["shape"] = r["shape"]
                report["direct"] = rp["direct"]["stats"]
                run_stitch(sess, log, report, spec, pads, board_mil, rp, r.get("routed") or {}, (box[0], box[1]), f"{spec.board_name} [{route_style}]", ids["pcbUuid"])
            run_differential_check(sess, log, report, spec, ids["pcbUuid"])
            report["ok"] = True
    except (EdaError, StepFailed) as e:
        report["error"] = str(e)
    finally:
        report["steps"] = log.steps
        log.save("report.json", report)
        log.save("report.md", render_markdown(report))
        from .iteration import save_handoff
        save_handoff(log.dir, announce=True)
    return report
