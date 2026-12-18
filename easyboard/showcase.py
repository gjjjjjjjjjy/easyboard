"""展示页：把一次运行（运行目录）和一段说明（许愿原话、用的模型、对话统计）生成静态网页，放进 docs/，由 GitHub Pages 托管。

  easyboard showcase RUN_DIR --meta meta.json [--site docs]

  · 每个展示一页：docs/showcase/<slug>/index.html，图片与下单文件复制到同一目录；首页 docs/index.html 列出全部展示。
  · 内容全部取自运行目录（report.json、各步摘要、原理图 / PCB 图、release/ 下单文件），不手写结果；同一运行生成同样的页面。
  · 公开前去掉本机信息：本机用户目录换成 ~，运行目录前缀去掉。
  · meta.json：{slug, title, wish, dialog?（原话之后、结果之前的确认问答：[{role: user|agent, text}]）, releaseRun?（下单文件由另一次 release 运行导出时给出其运行目录）, wishLabel?（默认「用户」；不是用户原话时写明出处，如「需求（取自设计规格）」）, model, effort?, host?, date?,
                stats?: {turns, steps, tokens, cacheHit, tokPerSec, minutes | duration}, order?（Demo 按编号升序，同题版本和未编号项目按 order 从大到小排列）,
                placementRun?（沿用摆位的原排布运行目录）, automaticPlacement?（确认无人工摆放的展示）, nativeViews?（使用同次运行目录下的 pcb-3d.png 和 pcb-native.png）, review?（复核说明及专题页）, showProcess?（默认展示运行步骤与改线对照，设为 false 时只列最终结果和发版提示）, showRoutedFirst?（首图与首页缩略图使用运行导出的布线图）, design?: {rows, pins?, sourceDir, layoutReferenceRun, layoutNote}, notes?: [..], screenshots?: [{path, caption}]}；路径相对 meta.json 所在目录。
"""
from __future__ import annotations

import html
import json
import re
import shutil
from tempfile import TemporaryDirectory
from pathlib import Path

REPO = "https://github.com/gjjjjjjjjjy/easyboard"
TAGS = ["#嘉立创EDA AI生态热身赛", "#嘉立创EDA CLI API AI硬件开发工具生态热身赛"]

STEP_LABELS = {
    "native_local_revision": "原板局部修订", "native_assembly": "装配方向与间距",
    "lint": "规格检查", "environment": "运行环境", "claim_session": "占用编辑器会话", "create_project": "新建工程",
    "find_board": "定位板子", "project_tree": "读取工程结构", "resolve_parts": "解析料号", "symbol_geometry": "读取符号几何",
    "pin_names": "引脚名核对", "prepare_pages": "准备图页", "sch_scan": "扫描原理图", "plan_schematic": "规划原理图",
    "place_parts": "摆放器件", "sch_refresh": "摆放器件", "draw_zones": "绘制功能分区", "draw_wires": "绘制导线",
    "wire_nets": "连接网络", "schematic_check": "原理图 DRC", "verify_netlist": "网表逐脚核对", "datasheet_pins": "数据手册引脚核对",
    "derating": "器件降额核对", "simulate": "电源仿真（ngspice）", "pcb_clear": "清理旧 PCB", "pcb_import": "导入 PCB",
    "pcb_prepare": "导入器件与焊盘", "pcb_pads": "读取焊盘", "pcb_new_parts": "新增器件", "plan_pcb": "规则排布",
    "pcb_autolayout": "自动布局（对照）", "pcb_apply": "写入排布", "pcb_outline": "板框", "check_pcb": "排布规则检查",
    "fp_slots": "读取槽孔 / 定位孔", "plan_routing": "布线规划", "pcb_route": "布线与铺铜", "pcb_reroute": "重新布线",
    "pcb_stackup": "回读叠层", "floating_pins": "未连接引脚核对", "pcb_inspect": "原生 PCB 检查", "differential_check": "差分走线核对",
    "pcb_repour": "重新铺铜", "pcb_stitch": "缝合过孔与 DRC", "pcb_silk": "丝印位号", "via_in_pad": "过孔压焊盘检查", "release": "发版核对（Gerber / BOM / 坐标）",
}
IMAGES = [("pcb_preview.png", "PCB 排布（规则排布，不用编辑器自动布局）"),
          ("pcb_routed.png", "PCB 布线（{routed}）")]
LAYERS_ZH = {2: "两层板", 4: "四层板", 6: "六层板", 8: "八层板"}


def layer_count(report: dict) -> int:
    """铜层数：多层板的构建与原位修改都记录了编辑器读回的叠层（report.stackup.copper）；没有记录的是两层板。"""
    return len((report.get("stackup") or {}).get("copper") or []) or 2


def layers_zh(n: int) -> str:
    return LAYERS_ZH.get(n, f"{n} 层板")


def tidy(text: str) -> str:
    """摘要里的 Python 字典 / 列表写法换成人读的样子：{'pours': 2, 'lines': 127} → pours 2、lines 127；['a', 'b'] → a、b。"""
    import ast

    def one(m):
        try:
            v = ast.literal_eval(m.group(0))
        except (ValueError, SyntaxError):
            return m.group(0)
        if isinstance(v, dict):
            return "、".join(f"{k} {w}" for k, w in v.items()) or "无"
        if isinstance(v, (list, tuple)):
            return "、".join(str(w) for w in v) or "无"
        return m.group(0)
    return re.sub(r"\{[^{}]*\}|\[[^\[\]]*\]", one, text)


def sanitize(text: str, run_dir: Path | None = None) -> str:
    """去掉本机信息：用户目录 → ~，运行目录前缀去掉。"""
    s = str(text)
    home = str(Path.home())
    if run_dir is not None:
        s = s.replace(str(run_dir) + "/", "").replace(f"runs/{run_dir.name}/", "")
    s = s.replace(home, "~")
    s = re.sub(r"手册在 ~/.cache/easyboard/datasheets/(C\d+)[.]pdf，找「引脚」「Pin」表，核对后把用到的引脚名写进规格 pinNames", r"\1 引脚表", s)
    return re.sub(r"runs/\d{8}-\d{6}-[\w.-]+/", "", s)


def _e(s) -> str:
    return html.escape(str(s), quote=True)


def load_run(run_dir: Path, release_run: Path | None = None, placement_run: Path | None = None) -> dict:
    """release_run：下单文件由另一次 `easyboard release` 运行导出时，给出那次的运行目录（发版步骤与文件从那里取）。"""
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    mk = lambda s, rd, suffix="": {"name": s["name"], "label": STEP_LABELS.get(s["name"], s["name"]) + suffix, "ok": bool(s.get("ok")),
                                   "seconds": s.get("seconds") or 0, "summary": tidy(sanitize(s.get("summary") or "", rd))}
    steps = [mk(s, run_dir) for s in report.get("steps", [])]
    rel_dir = run_dir
    release_steps = []
    if release_run is not None:
        rr = json.loads((release_run / "report.json").read_text(encoding="utf-8"))
        if rr.get("release"):
            report = {**report, "release": rr["release"]}
            rel_dir = release_run
            release_steps = [mk(s, release_run, "（单独运行）") for s in rr.get("steps", []) if s["name"] == "release"]
    by = {s["name"]: s for s in steps}
    revision = "native_local_revision" in by
    if revision:
        # 原生局部修订用详细 DRC 总数，板框与层数取自导出前的实板回读。
        (step_path,) = (run_dir / "steps").glob("*_native_local_revision.json")
        output = json.loads(step_path.read_text(encoding="utf-8"))["output"]
        detail, drc = output["drc"], report["pcbDrc"]
        if (output["saved"] and detail["state"] == drc["state"] == "passed"
                and detail["totalCount"] == drc["totalCount"] == 0
                and detail["failedItems"] == 0 and detail["violations"] == []
                and detail["groups"] and all(g["count"] == 0 for g in detail["groups"])):
            drc["byCategory"] = {g["name"]: g["count"] for g in detail["groups"]}
        else:
            raise ValueError("原生局部修订未保存或 PCB DRC 明细未通过")
        copper = json.loads((run_dir / "critical-copper.json").read_text(encoding="utf-8"))
        report["stackup"] = {"copper": copper["copper"]}
        x0, y0, x1, y1 = copper["outline"]
        report["boardMm"] = [round(span * 0.0254, 1) for span in (x1 - x0, y1 - y0)]
    if "pcb_reroute" in by and "boardMm" not in report:
        from .pcb_svg import load_geometry
        geometry = load_geometry(run_dir)
        if geometry is not None:
            report["boardMm"] = [round(mil * 0.0254, 1) for mil in geometry["board"]]
    bom = []
    rel = report.get("release") or {}
    for f in (rel.get("files") or []):
        p = rel_dir / "release" / Path(f).name
        if p.suffix == ".csv" and "bom" in p.name.lower() and ".utf8." not in p.name and p.exists():
            from .release import decode_text, parse_bom
            bom = parse_bom(decode_text(p.read_bytes()))
    plan = (placement_run if placement_run is not None else run_dir) / "pcb_plan.json"
    placed = []
    if placement_run is not None or plan.is_file():
        placed = json.loads(plan.read_text(encoding="utf-8"))["placements"]
    pinned = sum(x["rule"] in ("P0 指定坐标", "P1 提示坐标") for x in placed)
    if revision:
        placements = json.loads((run_dir / "spec.json").read_text(encoding="utf-8"))["pcb"]["placement"]
        placed = list(copper["pads"])
        pinned = sum("atMm" in placements[ref] for ref in placed if ref in placements)
    return {"report": report, "steps": steps, "by": by, "bom": bom, "relDir": rel_dir, "releaseSteps": release_steps, "pinned": pinned,
            "placed": len(placed), "layers": layer_count(report)}


def _facts(run: dict, *, show_process: bool = True) -> list[tuple[str, str, str]]:
    """（标题，数值，说明）。"""
    r, by = run["report"], run["by"]
    steps = run["steps"]
    count = sum(1 for step in steps if step["ok"])
    seconds = sum(step["seconds"] for step in steps)
    scope = "局部修订验收" if "native_local_revision" in by else "本次运行"
    out = []
    if show_process:
        out.append(("闭环步骤", f"{count}/{len(steps)} 通过", f"{scope} · {seconds:.0f} 秒"))
    elif "schematicOverlaps" in r and "items" in r["schematicDrc"]:
        drc = r["schematicDrc"]
        out.append(("原理图", f'{r["schematicOverlaps"]["pages"]} 页',
                    f'原理图 DRC 共 {drc["items"]} 条记录，含 {drc["errors"]} 个错误'))
    mm = r.get("boardMm")
    if mm:
        out.append(("板框", f"{mm[0]:g} × {mm[1]:g} mm", "编辑器读回的 PCB 板框"))
    cats = (r.get("pcbDrc") or {}).get("byCategory")
    if isinstance(cats, dict):
        n = sum(cats.values())
        out.append(("PCB DRC", "0 个错误" if n == 0 else f"{n} 个", f"嘉立创{layers_zh(run.get('layers', 2))}工艺规则"))
    elif "pcbDrc" in r:
        out.append(("PCB DRC", "待核", "报告中缺少原生 DRC 分类计数"))
    if "verify_netlist" in by:
        m = re.search(r"连接 (\d+)/(\d+) 一致", by["verify_netlist"]["summary"])
        out.append(("网表核对", f"{m.group(1)}/{m.group(2)}" if m else ("通过" if by["verify_netlist"]["ok"] else "未通过"), "回读编辑器网表，逐脚与规格比对"))
    d = r.get("derating") or {}
    if d.get("checked"):
        detail = "电容耐压、稳压器、二极管等按规格电压电流核对"
        if d.get("skipped"):
            detail = f'已检查的项目通过数，另有 {len(d["skipped"])} 项缺少检查条件'
        out.append(("器件降额", f"{d.get('passed')}/{d.get('checked')}", detail))
    if "simulate" in by:
        summary = by["simulate"]["summary"]
        sim = r.get("simulation")
        verdict = "未取得结果"
        detail = summary.removesuffix(" · 详见 sim/sim.md")
        if sim is not None:
            if sim.get("error"):
                verdict = "仿真执行失败"
                detail = sanitize(sim["error"])
            elif sim.get("failed"):
                verdict = f"{len(sim['failed'])} 项未通过"
                detail = sanitize("；".join(sim["failed"]))
            elif sim.get("ok") is True:
                count = re.search(r"全部通过（([1-9]\d*) 项）", summary)
                if count:
                    verdict = count[0]
                    detail = detail.removeprefix(verdict + " · ")
                    loads = [f"{net} {c['externalMa']:g} mA" for net, c in sim.get("loadCoverage", {}).items()
                             if c.get("externalMa") is not None]
                    if loads:
                        detail = "直流工作点 · 外接负载 " + "、".join(loads)
        out.append(("电源仿真", verdict, detail))
    if run.get("placed"):
        out.append(("器件数量", f"{run['placed']} 件", ""))
    if "plan_routing" in by:
        m = re.search(r"直连 (\d+)/(\d+)", by["plan_routing"]["summary"])
        if m:
            out.append(("固定脚本直连", f"{m.group(1)}/{m.group(2)}", "其余连接交给编辑器布线引擎"))
    rel = r.get("release")
    if rel:
        detail = "Gerber / BOM / 坐标 / IPC 网表导出并核对"
        if rel.get("warnings"):
            detail += f'，保留 {len(rel["warnings"])} 条提示'
        out.append(("发版核对", "通过" if rel.get("ok") else "有问题", detail))
    return out


PHASES = [
    ("规格与选型", {"lint", "environment", "claim_session", "create_project", "find_board", "project_tree", "pcb_stackup", "resolve_parts", "symbol_geometry", "floating_pins", "pin_names"}),
    ("原理图", {"prepare_pages", "sch_scan", "plan_schematic", "place_parts", "sch_refresh", "draw_zones", "draw_wires", "wire_nets", "schematic_check"}),
    ("核对与仿真", {"verify_netlist", "datasheet_pins", "derating", "simulate"}),
    ("PCB 排布", {"pcb_clear", "pcb_import", "pcb_prepare", "pcb_pads", "pcb_new_parts", "plan_pcb", "pcb_autolayout", "pcb_apply", "pcb_outline",
                 "check_pcb", "fp_slots"}),
    ("布线与铺铜", {"plan_routing", "pcb_route", "pcb_reroute", "pcb_inspect", "differential_check", "pcb_repour", "pcb_stitch", "pcb_silk", "via_in_pad"}),
    ("发版", {"release"}),
]

FLOW = [("许愿", "说出想要的板子：功能、供电、接口、尺寸"), ("规格", "Agent 选型、写设计规格；常用电路由模板计算元件值"),
        ("原理图", "按功能块分区绘制，回读网表逐脚核对"), ("核对", "读数据手册比对引脚、器件降额、ngspice 电源仿真"),
        ("PCB", "规则排布、电源先布、固定脚本直连、铺铜与缝合过孔，DRC 为 0"), ("下单", "导出 Gerber / BOM / 坐标并逐项核对"),
        ("软件与固件", "开发中：按回读网表生成引脚、时钟与外设配置，编写软件、本地编译并烧录到目标板")]

CHECKS = [("规格检查", "悬空网络、缺电流、引脚名、接口线序与描述一致"), ("网表逐脚核对", "回读编辑器网表，与规格逐脚比对"),
          ("读数据手册", "下载立创手册本地解析引脚表，与符号比对"), ("电源仿真", "ngspice：电压、压差余量、功耗、LED 电流"),
          ("器件降额", "电容耐压、稳压器、二极管、TVS、MOSFET、保险丝"), ("PCB 规则", "电源先布、直连优先、槽孔避让、泪滴、孤岛处理，DRC 为 0"),
          ("发版核对", "Gerber / BOM / 坐标 / IPC 网表导出后逐项核对")]

# 走线纹理（首屏背景）：细线 + 过孔，低对比
_TRACE_BG = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='240' height='240' viewBox='0 0 240 240'%3E"
             "%3Cg fill='none' stroke='%23ffffff' stroke-opacity='.07' stroke-width='2'%3E"
             "%3Cpath d='M0 40h70l30 30h80l20-20h40'/%3E%3Cpath d='M0 150h40l25-25h60l40 40h75'/%3E"
             "%3Cpath d='M120 0v30l-20 20v40'/%3E%3Cpath d='M200 240v-50l-25-25v-30'/%3E%3C/g%3E"
             "%3Cg fill='%23ffffff' fill-opacity='.09'%3E%3Ccircle cx='100' cy='90' r='5'/%3E%3Ccircle cx='175' cy='135' r='5'/%3E"
             "%3Ccircle cx='70' cy='40' r='4'/%3E%3Ccircle cx='165' cy='165' r='4'/%3E%3C/g%3E%3C/svg%3E")

CSS = """
.model-picker{display:flex;align-items:center;flex-wrap:wrap;gap:.5em;margin:1rem 0 .25rem;color:#f4fff9}
.model-picker b{font-size:.85rem;margin-right:.4em}.model-picker a{padding:.36em .9em;border:1px solid #abcebf;border-radius:1.4em;color:inherit;text-decoration:none}
.model-picker a[aria-current="page"]{color:#0a432f;background:#f5fff9}.model-picker a:focus-visible{outline:3px solid #ffd066}

:root{--paper:#f5f3ec;--card:#fff;--ink:#15201a;--muted:#5d6a63;--line:#e3dfd3;--mask:#0d4a2f;--mask2:#12603d;--copper:#d2a64b;
--copper-ink:#3a2a06;--ok:#13804e;--ok-soft:#e2f2e9;--bad:#b5560b;--code:#efece2;--shadow:0 1px 2px rgba(20,32,26,.06),0 8px 24px rgba(20,32,26,.06)}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--paper:#0e1411;--card:#151d19;--ink:#e6ece8;--muted:#9aa9a1;--line:#24302a;
--ok:#4cc58a;--ok-soft:#173326;--bad:#e59a4e;--code:#1a231f;--shadow:0 1px 2px rgba(0,0,0,.3),0 8px 24px rgba(0,0,0,.25)}}
:root[data-theme="dark"]{--paper:#0e1411;--card:#151d19;--ink:#e6ece8;--muted:#9aa9a1;--line:#24302a;--ok:#4cc58a;--ok-soft:#173326;--bad:#e59a4e;
--code:#1a231f;--shadow:0 1px 2px rgba(0,0,0,.3),0 8px 24px rgba(0,0,0,.25)}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC","Source Han Sans SC",sans-serif;
-webkit-font-smoothing:antialiased}
a{color:var(--ok)}
img{max-width:100%}
.wrap{max-width:1120px;margin:0 auto;padding:0 20px}
.num,.mono{font-variant-numeric:tabular-nums}
code,pre{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}

/* 首屏（绿油） */
.hero{position:relative;color:#f1f5f2;background:radial-gradient(1200px 500px at 85% 10%,#1a7a4c 0,transparent 60%),
  url("TRACE_BG"),linear-gradient(160deg,var(--mask2),var(--mask) 55%,#0a3b25);overflow:hidden}
.hero a{color:#f1f5f2}
.nav{display:flex;align-items:center;justify-content:space-between;height:64px}
.brand{display:flex;align-items:center;gap:10px;font-weight:800;letter-spacing:.01em;text-decoration:none;font-size:18px}
.brand i{width:22px;height:22px;border-radius:6px;background:linear-gradient(135deg,#f3d98b,#c99a3a);box-shadow:inset 0 0 0 4px #0d4a2f,0 0 0 2px #e6c26a}
.nav nav a{margin-left:22px;text-decoration:none;opacity:.85;font-size:15px}
.nav nav a:hover{opacity:1}
.hero-grid{display:grid;grid-template-columns:1.05fr .95fr;gap:48px;align-items:center;padding:40px 0 88px}
.eyebrow{display:inline-flex;align-items:center;gap:8px;color:var(--copper);font-weight:700;font-size:14px;letter-spacing:.04em;margin:0 0 14px}
.eyebrow:before{content:"";width:18px;height:2px;background:var(--copper)}
.hero h1{font-size:44px;line-height:1.18;margin:0 0 18px;letter-spacing:-.01em}
.hero h1 em{font-style:normal;color:var(--copper)}
.hero p.lead{font-size:17px;color:#cfe0d6;margin:0 0 28px;max-width:560px}
.btns{display:flex;flex-wrap:wrap;gap:12px}
.btn{display:inline-flex;align-items:center;gap:8px;padding:11px 20px;border-radius:10px;font-weight:700;text-decoration:none;font-size:15px}
.btn.primary{background:linear-gradient(135deg,#f0d27e,#d2a64b);color:var(--copper-ink)!important;box-shadow:0 6px 18px rgba(210,166,75,.3)}
.btn.ghost{border:1.5px solid rgba(255,255,255,.35);color:#fff}
.btn.ghost:hover{border-color:#fff}
.board-stage{position:relative;perspective:1400px}
.board-stage img{display:block;width:100%;filter:drop-shadow(0 30px 40px rgba(0,0,0,.45));transform:rotateX(14deg) rotateY(-16deg) rotateZ(3deg);
  transition:transform .6s ease}
.board-stage:hover img{transform:rotateX(4deg) rotateY(-4deg) rotateZ(1deg)}
.board-stage img[src$=".png"],.board-stage:hover img[src$=".png"]{transform:none;border-radius:10px}
.board-tag{position:absolute;right:0;bottom:-6px;font-size:13px;color:#cfe0d6;background:rgba(0,0,0,.28);padding:4px 10px;border-radius:999px}

/* 首屏下的数字条 */
.band{margin-top:-46px;position:relative;z-index:2}
.band .grid{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;box-shadow:var(--shadow)}
.kpi .k{font-size:13px;color:var(--muted)}
.kpi .v{font-size:26px;font-weight:800;line-height:1.25;margin-top:2px}
.kpi .d{font-size:12.5px;color:var(--muted);line-height:1.5;margin-top:4px}
.kpi.good .v{color:var(--ok)}
.placement{margin-top:16px;padding:18px 20px;border-radius:14px;background:var(--card);border:1px solid var(--line)}
.placement .split{display:flex;flex-wrap:wrap;align-items:center;gap:6px 28px}
.placement .split b{color:var(--ok);font-size:19px;white-space:nowrap}
.placement p{font-size:14px;color:var(--muted);margin:6px 0 0}
.card .split{font-size:14px;margin-top:8px}
.card .split strong{color:var(--ok)}

main section.wrap{margin-top:76px}
main .band+section.wrap{margin-top:64px}
h2{font-size:26px;line-height:1.3;margin:0 0 8px;letter-spacing:-.005em}
.sub{color:var(--muted);margin:0 0 24px;max-width:720px}

/* 流程：铜线 + 过孔 */
.flow{display:grid;grid-template-columns:repeat(7,1fr);gap:0;position:relative;margin-top:8px}
.flow:before{content:"";position:absolute;left:8%;right:8%;top:23px;height:4px;border-radius:2px;background:linear-gradient(90deg,#d2a64b,#e9c977,#d2a64b)}
.node{position:relative;text-align:center;padding:0 8px}
.node .via{width:50px;height:50px;margin:0 auto 12px;border-radius:50%;background:radial-gradient(circle,#0d4a2f 0 9px,#e9c977 10px 18px,#b98a2e 19px 24px,transparent 25px);
  display:flex;align-items:center;justify-content:center}
.node b{display:block;font-size:17px}
.node span{display:block;font-size:13.5px;color:var(--muted);line-height:1.55;margin-top:4px}
.node.wip .via{background:radial-gradient(circle,#0d4a2f 0 9px,#e9c977 10px 18px,#b98a2e 19px 24px,transparent 25px);opacity:.45}
.wipchip{font-style:normal;font-size:11px;font-weight:700;color:#7a5512;background:#f6ead0;border-radius:999px;padding:1px 7px;margin-left:6px;vertical-align:2px}

/* 展示卡片 */
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,320px),1fr));gap:20px}
.card{display:flex;flex-direction:column;background:var(--card);border:1px solid var(--line);border-radius:16px;overflow:hidden;text-decoration:none;color:var(--ink);
  box-shadow:var(--shadow);transition:transform .2s ease,box-shadow .2s ease}
.card:hover{transform:translateY(-3px);box-shadow:0 2px 4px rgba(20,32,26,.08),0 18px 36px rgba(20,32,26,.12)}
.card .pic{background:linear-gradient(160deg,var(--mask2),var(--mask));padding:22px;display:flex;justify-content:center}
.card .pic img{height:210px;width:auto;filter:drop-shadow(0 12px 16px rgba(0,0,0,.35))}
.card .pic img[src$=".png"]{width:100%;object-fit:contain}
.card .pic.native{background:#000;position:relative;padding:4px 8px}
.card .pic.native img{filter:none;height:232px}
.show-head{display:flex;align-items:center;flex-wrap:wrap;justify-content:space-between;gap:10px;margin-bottom:12px}
.show-head h2{margin:0}.show-head .toggle{margin:0;background:var(--ok-soft)}
.show-head .toggle button{color:var(--ok)}
.show-head .toggle button[aria-pressed="true"]{background:var(--mask);color:#fff}
.show-head .toggle button:focus-visible{outline:3px solid var(--copper)}
.hero h1.entry{text-wrap:balance}
.card .t{text-wrap:pretty}
.card .pic.native:after{content:"";position:absolute;inset:auto 0 0;height:3px;background:linear-gradient(to right,var(--ok),var(--copper))}
.review-note{border:1px solid #ead8ae;border-left:4px solid #c99431;background:#fff8e8;color:#512e15;padding:16px 20px;border-radius:12px;margin-top:22px}
.review-note p{margin:.35rem 0}.review-note a{color:#0a6147;font-weight:650}
.hero .review-note{font-size:15px}.hero .review-note a{color:#0a6147}
.card .body{padding:16px 18px 18px}
.card .t{font-weight:800;font-size:18px;margin:8px 0 4px}
.card .m{font-size:14px;color:var(--muted)}
.card .w{font-size:14px;color:var(--muted);margin-top:8px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.chip{display:inline-block;font-size:12px;padding:2px 9px;border-radius:999px;background:var(--ok-soft);color:var(--ok);font-weight:700;margin-right:6px}
.chip.cu{background:#f6ead0;color:#7a5512}
.hero .chip{background:rgba(255,255,255,.12);color:#e9f2ec}
.hero .chip.cu{background:rgba(210,166,75,.22);color:#f3d98b}

/* 案例导航、接口与尺寸对照 */
.case-nav{display:flex;flex-wrap:wrap;gap:8px 20px;margin-bottom:18px}
.case-nav a{font-weight:700;text-underline-offset:4px}
.pinout{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px;margin:12px 0 4px;padding:0;list-style:none}
.pinout li{padding:8px 2px;text-align:center;background:var(--code);border:1px solid var(--line);border-radius:8px;font-size:13px}
.pinout small{display:block;color:var(--muted)}
.pinout li:last-child{border-color:var(--copper)}
.layout-compare{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.layout-compare figure{display:grid;grid-template-rows:1fr auto}
.outline-stage{display:flex;align-items:end;justify-content:center;padding:8px;max-width:190px;margin:auto;width:100%}
.layout-outline{display:block;background:var(--code);border:2px dashed var(--muted);border-radius:4px}
.layout-outline.compact{background:var(--ok-soft);border:2px solid var(--ok)}
.layout-compare figcaption b{display:block;color:var(--ink);font-size:16px}
.case-detail{margin:16px 0 0;color:var(--muted);max-width:800px}

/* 检查项 */
.checks{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:14px}
.check{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px}
.check b{display:flex;align-items:center;gap:8px;font-size:16px}
.check b:before{content:"";width:10px;height:10px;border-radius:50%;background:var(--copper);box-shadow:0 0 0 3px #f6ead0}
.check span{display:block;color:var(--muted);font-size:14px;margin-top:4px}

/* 展示页首屏：对话 + 板子 */
.crumb{font-size:14px;opacity:.8;margin:6px 0 18px}
.crumb a{text-decoration:none}
.hero h1.entry{font-size:36px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 22px}
.chat{display:flex;flex-direction:column;gap:12px;max-width:600px}
.msg{padding:14px 16px;border-radius:14px;font-size:15.5px;line-height:1.7}
.msg small{display:block;font-size:12px;opacity:.75;font-weight:700;margin-bottom:4px;letter-spacing:.02em}
.msg.user{background:#fff;color:#16221b;border-bottom-left-radius:4px;box-shadow:0 8px 20px rgba(0,0,0,.18)}
.msg.bot{background:rgba(255,255,255,.1);border:1px solid rgba(255,255,255,.16);border-bottom-right-radius:4px;align-self:flex-end;width:92%}
.viewer{text-align:center;min-width:0}
.viewer img{width:100%;max-width:520px;filter:drop-shadow(0 26px 34px rgba(0,0,0,.45))}
.viewer img[src$=".png"]{border-radius:10px}
.board-window:not(.is-zoomed) img{display:block;object-fit:contain;aspect-ratio:4/3;margin:auto}
.viewer .board-zoom{display:inline-block;text-decoration:none;font-size:13px;line-height:1.5}
.viewer a.board-zoom{margin-left:8px}
.viewer .toggle{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));max-width:460px;margin:14px auto 0;gap:3px}
.viewer .toggle button{padding:7px 2px;font-size:clamp(12px,2.9vw,14px)}
.viewer .toggle button:hover,.viewer .board-zoom:hover{box-shadow:inset 0 0 0 1px #cde1d0}
.viewer .toggle button:focus-visible,.board-zoom:focus-visible{outline:3px solid #ffd066}
.board-window.is-zoomed{overflow:auto;max-height:min(65vh,520px);text-align:left;background:#12382b;border-radius:12px}
.board-window.is-zoomed img{width:400%;max-width:none;display:block}
.toggle{display:inline-flex;flex-wrap:wrap;justify-content:center;background:rgba(0,0,0,.25);border-radius:16px;padding:4px;margin-top:16px}
.toggle button,.board-zoom{appearance:none;border:0;background:transparent;color:#d8e6dd;font:inherit;font-size:14px;padding:6px 12px;border-radius:999px;cursor:pointer}
.toggle button[aria-pressed="true"],.board-zoom[aria-pressed="true"]{background:#f1f5f2;color:#0d4a2f;font-weight:700}
.board-zoom{margin-top:8px;border:1px solid rgba(255,255,255,.28)}
.vnote{font-size:12.5px;color:#b9cfc2;margin-top:8px}

summary{cursor:pointer;padding:12px 16px;color:var(--ok);font-weight:650;background:var(--ok-soft);border-radius:12px;margin-bottom:14px}
.step details summary{margin:0;padding:4px 8px}
/* 图、表 */
figure{margin:0;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px;box-shadow:var(--shadow)}
figure img{display:block;width:100%;height:auto;border-radius:8px;background:#fff;cursor:zoom-in}
figcaption{font-size:14px;color:var(--muted);margin-top:10px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.agent{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:12px}
.agent .kpi:first-child{grid-column:span 2}
.notes{color:var(--muted);margin:14px 0 0;padding-left:20px}
.phases{display:grid;gap:16px}
.phase{background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden}
.phase>header{display:flex;justify-content:space-between;align-items:center;padding:12px 18px;background:var(--code);font-weight:800}
.phase>header span{font-weight:600;font-size:13.5px;color:var(--muted)}
.step{display:grid;grid-template-columns:28px 190px 64px 1fr;gap:10px;padding:10px 18px;border-top:1px solid var(--line);font-size:14.5px;align-items:start}
.step:first-of-type{border-top:0}
.step .ic{width:20px;height:20px;border-radius:50%;background:var(--ok);color:#fff;font-size:12px;display:flex;align-items:center;justify-content:center;margin-top:3px}
.step .ic.bad{background:var(--bad)}
.step .lb{font-weight:700}
.step .tm{color:var(--muted);text-align:right}
.step .sm{color:var(--muted);font-size:13.5px;word-break:break-word}
.scroll{overflow-x:auto;border-radius:14px;border:1px solid var(--line);background:var(--card)}
table{width:100%;border-collapse:collapse;font-size:14.5px}
th,td{text-align:left;padding:10px 14px;border-bottom:1px solid var(--line);vertical-align:top;white-space:nowrap}
td.wrap{white-space:normal}
th{font-weight:700;color:var(--muted);background:var(--code);font-size:13.5px}
tr:last-child td{border-bottom:0}
.files{display:flex;flex-wrap:wrap;gap:12px}
.file{display:flex;align-items:center;gap:12px;padding:12px 16px;background:var(--card);border:1px solid var(--line);border-radius:12px;text-decoration:none;color:var(--ink);min-width:220px}
.file i{width:34px;height:34px;border-radius:8px;background:var(--ok-soft);color:var(--ok);font-style:normal;font-weight:800;font-size:12px;display:flex;align-items:center;justify-content:center}
.file small{display:block;color:var(--muted);font-size:12.5px}
pre{background:#0f1714;color:#dbe7e0;border-radius:14px;padding:18px 20px;overflow-x:auto;font-size:13.5px;line-height:1.65;margin:0}
pre .c{color:#7f9a8b}

/* 布线案例的 Gerber 分层视图 */
.route-intro{color:#dbece4;margin:18px 0 24px;overflow-wrap:anywhere}
.route-study .viewer .toggle{grid-template-columns:repeat(4,minmax(0,1fr))}
.route-study .board-window:not(.is-zoomed){overflow:hidden;border-radius:14px;background:#000;max-width:520px;margin:auto}
.route-study .board-window:not(.is-zoomed) img{filter:none;aspect-ratio:1.5}
.route-study .board-window:not(.is-zoomed) img[src$="pcb-3d.png"]{object-fit:cover;transform:scale(1.14)}
.card[data-study="route"] .pic{overflow:hidden}
.card[data-study="route"] .pic img[src$="pcb-3d.png"]{transform:scale(1.2)}
#invoke pre{white-space:pre-wrap;overflow-wrap:anywhere}
.copper{display:grid;grid-template-columns:minmax(0,2fr) minmax(264px,1fr);gap:20px;align-items:start}
.copper figure{background:#102520;border:0;padding:14px 14px 0}
.copper img{aspect-ratio:73/53;background:#102520}
.copper figcaption{margin:0;padding:14px 4px;color:#d0e5d9;min-height:4.8em}
.copper-controls{display:grid;gap:8px;min-width:0}
.copper-controls button{display:flex;align-items:center;gap:12px;padding:14px 16px;background:var(--card);border:1px solid var(--line);color:var(--ink);font:inherit;border-radius:12px;cursor:pointer}
.copper-controls b{color:var(--ok);letter-spacing:.05em}
.copper-controls small{margin-left:auto;font-size:13px;opacity:.85}
.copper-controls button:hover{border-color:var(--ok)}
.copper-controls button:focus-visible{outline:3px solid var(--copper)}
.copper-controls button[aria-pressed="true"]{background:var(--mask);color:white;border-color:var(--mask)}
.copper-controls button[aria-pressed="true"] b{color:#ffdc83}
.copper-controls a{justify-self:center;font-size:14px;padding:8px}
.route-review td.wrap{overflow-wrap:anywhere}
@media(max-width:830px){
 .copper{grid-template-columns:1fr;gap:12px}
 .copper-controls{grid-template-columns:repeat(2,minmax(0,1fr))}
 .copper-controls button{padding:9px;gap:6px;font-size:14px}
 .copper-controls a{grid-column:1/-1}
}
@media(max-width:500px){
 .copper-controls small{display:none}
 .route-study .viewer .toggle{grid-template-columns:repeat(2,minmax(0,1fr))}
 .route-review td.wrap{padding:10px}
}

/* 放大看图 */
.lb-wrap{position:fixed;inset:0;background:rgba(6,12,9,.88);display:none;align-items:center;justify-content:center;padding:24px;z-index:50;cursor:zoom-out}
.lb-wrap.on{display:flex}
.lb-wrap img{max-width:100%;max-height:100%;border-radius:8px;background:#fff}

footer{margin-top:72px;background:#0b1510;color:#9fb3a8;padding:28px 0 44px;font-size:14px}
footer a{color:#cfe0d6}
footer .feedback{padding:0 0 18px;margin:0 0 18px;border-bottom:1px solid #294438}
footer .feedback h2{color:#f1f5f2;font-size:20px}
footer .feedback p{margin:0}
footer .feedback a{font-weight:700;text-underline-offset:4px}
footer .tags span{margin-right:14px;color:#cfe0d6}

@media (max-width:900px){
 .hero-grid{grid-template-columns:1fr;gap:28px;padding:24px 0 80px}
 .hero h1{font-size:32px}.hero h1.entry{font-size:28px}
 .board-stage img{transform:none}
 .board-tag{position:static;display:inline-block;margin-top:12px}
 .band .grid{grid-template-columns:1fr 1fr}
 .flow{grid-template-columns:1fr;gap:14px}
 .flow:before{left:24px;right:auto;top:10px;bottom:10px;width:4px;height:auto}
 .node{display:grid;grid-template-columns:50px 1fr;gap:14px;text-align:left;padding:0}
 .node .via{margin:0}
 .two{grid-template-columns:1fr}
 .step{grid-template-columns:24px 1fr 56px}
 .step .sm{grid-column:2 / 4}
 .nav nav a{margin-left:14px}
}
@media (max-width:420px){.kpi .v{font-size:20px}.hero h1{font-size:28px}.kpi{padding:14px}}
""".replace("TRACE_BG", _TRACE_BG)

JS = """
(function(){
  var modes=document.querySelectorAll('[data-gallery]');
  modes.forEach(function(button){button.addEventListener('click',function(){
    modes.forEach(function(other){other.setAttribute('aria-pressed',String(other===button))});
    document.querySelectorAll('.pic.native img').forEach(function(photo){
      photo.src=new URL(button.dataset.gallery,photo.src).href;
      photo.alt=photo.closest('.card').querySelector('.t').textContent+' · '+button.textContent;
    });
  });});
  var layers=document.querySelectorAll('[data-copper]');
  layers.forEach(function(button){button.addEventListener('click',function(){
    var image=document.getElementById('copper-image');
    image.src=button.dataset.copper;
    image.alt=button.dataset.label;
    document.getElementById('copper-source').href=image.src;
    document.getElementById('copper-note').textContent=button.dataset.note;
    layers.forEach(function(item){item.setAttribute('aria-pressed',String(item===button))});
  });});

  var t=document.querySelectorAll('[data-layer]');
  var img=document.getElementById('board'), view=document.getElementById('board-window'), zoom=document.getElementById('board-zoom');
  var source=document.getElementById('board-source');
  function centerBoard(){
    view.scrollLeft=(view.scrollWidth-view.clientWidth)/2;
    view.scrollTop=(view.scrollHeight-view.clientHeight)/2;
  }
  if(img)img.addEventListener('load',function(){if(view.classList.contains('is-zoomed'))centerBoard();});
  t.forEach(function(b){b.addEventListener('click',function(){
    img.src=b.getAttribute('data-layer');img.alt=b.textContent;
    source.href=img.src;
    t.forEach(function(x){x.setAttribute('aria-pressed',x===b?'true':'false')});
    var n=document.getElementById('vnote');if(n)n.textContent=b.getAttribute('data-note')||'';});});
  if(zoom)zoom.addEventListener('click',function(){
    var active=view.classList.toggle('is-zoomed');
    zoom.setAttribute('aria-pressed',String(active));
    zoom.textContent=active?'恢复原图':'放大 4×';
    view.tabIndex=active?0:-1;
    if(active){centerBoard();view.focus({preventScroll:true});}
  });
  var w=document.createElement('div');w.className='lb-wrap';w.innerHTML='<img alt="">';document.body.appendChild(w);
  document.querySelectorAll('figure img').forEach(function(i){i.addEventListener('click',function(){w.firstChild.src=i.src;w.firstChild.alt=i.alt;w.classList.add('on');});});
  w.addEventListener('click',function(){w.classList.remove('on');});
  document.addEventListener('keydown',function(e){if(e.key==='Escape')w.classList.remove('on');});
})();
"""


def _nav(up: str) -> str:
    return (f'<div class="nav"><a class="brand" href="{up}index.html"><i></i>EasyBoard</a>'
            f'<nav><a href="{up}index.html#showcase">展示</a><a href="{up}index.html#flow">怎么工作</a><a href="{REPO}">GitHub</a></nav></div>')


def _page(title: str, hero: str, body: str, depth: int, desc: str = "") -> str:
    up = "../" * depth
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)}</title>
<meta name="description" content="{_e(desc)}">
<link rel="stylesheet" href="{up}assets/site.css">
</head>
<body>
<header class="hero"><div class="wrap">{_nav(up)}{hero}</div></header>
<main>
{body}
</main>
<footer><div class="wrap">
  <section class="feedback" aria-labelledby="feedback-title">
    <h2 id="feedback-title">欢迎大家提出意见</h2>
    <p>欢迎分享想做的板卡、复现时遇到的问题和改进建议。<a href="{REPO}/issues">到 GitHub Issues 留言</a></p>
  </section>
  <div class="tags">{''.join(f'<span>{_e(t)}</span>' for t in TAGS)}</div>
  <p>EasyBoard 是第三方社区项目，只使用嘉立创 EDA 专业版内置的官方 CLI，非嘉立创官方产品。页面根据 EasyBoard 运行记录生成。嘉立创 3D 和 PCB 原图取自编辑器，分层图为辅助示意。制造前请复核工程和下单文件。
  源码：<a href="{REPO}">{REPO}</a></p>
</div></footer>
<script src="{up}assets/site.js"></script>
</body>
</html>
"""


def _reply(facts: list[tuple[str, str, str]], layers: int = 2) -> str:
    """Agent 的回复气泡：只用运行结果拼出来，不编造。"""
    f = {k: v for k, v, _ in facts}
    parts = []
    if f.get("板框"):
        parts.append(f"{layers_zh(layers)} {f['板框']}")
    if f.get("PCB DRC"):
        parts.append(f"DRC {f['PCB DRC']}")
    if f.get("网表核对"):
        parts.append(f"网表 {f['网表核对']} 一致")
    if f.get("电源仿真"):
        parts.append(f"电源仿真{f['电源仿真']}")
    if f.get("器件降额"):
        parts.append(f"器件降额 {f['器件降额']} 通过")
    if f.get("发版核对"):
        parts.append("下单文件已导出并核对" + ("" if f["发版核对"] == "通过" else "（有问题，见下）"))
    return "完成：" + "，".join(parts) + "。" if parts else "完成。"


def _ext(name: str) -> str:
    n = name.lower()
    return "ZIP" if n.endswith(".zip") else ("BOM" if "bom" in n else ("CPL" if "cpl" in n or "pick" in n else ("IPC" if n.endswith((".ipc", ".356a")) else "MD")))


def same_release(source_dir: Path, run_release: Path) -> bool:
    """示例目录的 release/ 与运行导出的下单文件是否同一版：示例里的每个下单文件都要在运行导出里有、且逐字节相同。"""
    import hashlib
    src = source_dir / "release"
    if not src.is_dir() or not run_release.is_dir():
        return False
    files = [f for f in src.iterdir() if f.suffix.lower() in (".zip", ".csv", ".356a", ".ipc")]
    digest = lambda f: hashlib.sha256(f.read_bytes()).hexdigest()
    return bool(files) and all((run_release / f.name).exists() and digest(f) == digest(run_release / f.name) for f in files)


def _design_sections(design: dict, board_mm: list[float], meta_dir: Path, run_dir: Path) -> str:
    rows = "".join(f'<div class="check"><b>{_e(label)}</b><span>{_e(detail)}</span></div>'
                   for label, detail in design["rows"])
    pinout = ""
    if "pins" in design:
        pins = "".join(f'<li><small>{_e(number)} 脚</small><b>{_e(signal)}</b></li>'
                       for number, signal in design["pins"])
        pinout = ('<p class="case-detail">顶面朝上、USB-C 在左时，排针从左到右如下。方焊盘标记 1 脚。</p>'
                  f'<ol class="pinout" aria-label="排针从左到右的针脚">{pins}</ol>')
    reference_run = (meta_dir / design["layoutReferenceRun"]).resolve() if design.get("layoutReferenceRun") else None
    compare = reference_run is not None and reference_run != run_dir.resolve()
    layout_link = '<a href="#layout">尺寸对照</a>' if compare else ""
    content = (f'<section class="wrap" id="design"><nav class="case-nav" aria-label="案例内容">{layout_link}'
               '<a href="#verification">验证记录</a><a href="#files">下单文件</a></nav>'
               f'<h2>设计与接口</h2><div class="checks">{rows}</div>{pinout}</section>')

    if not compare:
        return content
    reference_mm = json.loads((reference_run / "report.json").read_text(encoding="utf-8"))["boardMm"]
    max_dimension = max(*reference_mm, *board_mm)
    areas = []
    diagrams = []
    for title, dimensions, css in (("规则排布", reference_mm, ""), ("紧凑版", board_mm, " compact")):
        width, height = dimensions
        area = width * height
        areas.append(area)
        diagrams.append(f'<figure><div class="outline-stage"><span class="layout-outline{css}" aria-hidden="true" '
                        f'style="width:{width / max_dimension:.2%};aspect-ratio:{width:g}/{height:g}"></span></div>'
                        f'<figcaption>{title}<b class="num">{width:g} × {height:g} mm</b>{area:g} mm²</figcaption></figure>')
    reduction = (areas[0] - areas[1]) / areas[0]
    return (content + f'<section class="wrap" id="layout"><h2>板框面积缩小 {reduction:.0%}</h2>'
            '<p class="sub">同一设计的两次运行记录，板框按相同比例绘制。</p>'
            f'<div class="layout-compare">{"".join(diagrams)}</div>'
            f'<p class="case-detail">{_e(design["layoutNote"])}</p></section>')


def _placement_html(counts):
    model, script = counts["model"], counts["script"]
    return ('<div class="placement"><div class="split num">'
            f'<strong>自动布局 · 共 {model + script} 件</strong>'
            f'<span>模型在规格中给出坐标 <b>{model} 件</b></span>'
            f'<span>EasyBoard 排布脚本计算坐标 <b>{script} 件</b></span></div>'
            '<p>模型调用 EasyBoard 完成全部器件的摆放，过程中没有人工摆放。按排布时的坐标来源统计，'
            '模型写入规格的坐标也可以借助脚本计算。只指定板边或相邻关系的器件归入脚本计算。</p></div>')


def _placement_lines(variants):
    lines = []
    for v in variants:
        if "placement" in v:
            counts = v["placement"]
            model, script = counts["model"], counts["script"]
            lines.append(f'<div class="split num"><strong>{_e(v["model"])}</strong> · 共 {model + script} 件'
                         f' · 模型给定 {model} 件 · 脚本计算 {script} 件</div>')
    return "".join(lines)


def _passing_facts(facts):
    values = {title: value for title, value, _ in facts}
    return (values.get("PCB DRC") == "0 个错误"
            and re.fullmatch(r"全部通过（[1-9]\d* 项）", values.get("电源仿真", "")) is not None)


def _model_label(entry):
    label = _e(entry["model"])
    return f'{label} · {_e(entry["issue"])}' if "issue" in entry else label


def _model_choices(site, entries):
    """为同题的合格版本生成普通链接。整页跳转，同时切换几何、运行与制造资料。"""
    groups = {}
    for entry in entries:
        family = entry.get("family", entry["slug"])
        groups.setdefault(family, []).append(entry)
    for variants in groups.values():
        for current in variants:
            if "family" not in current:
                continue
            page = site / "showcase" / current["slug"] / "index.html"
            markup = re.sub(r"<!--model-picker-->.*?<!--/model-picker-->", "", page.read_text(encoding="utf-8"), flags=re.S)
            links = []
            for v in variants:
                active = ' aria-current="page"' if v is current else ''
                links.append(f'<a{active} href="../{_e(v["slug"])}/index.html">{_model_label(v)}</a>')
            nav = ('<!--model-picker--><nav class="model-picker" aria-label="选择设计模型"><b>设计模型</b>'
                   + "".join(links) + '</nav><!--/model-picker-->')
            anchor = '<div class="hero-grid">'
            if anchor not in markup:
                raise ValueError(f"模型选择器缺少页面位置 {current['slug']}")
            page.write_text(markup.replace(anchor, nav+anchor, 1),encoding="utf-8")
    return list(groups.values())


def _external_load_replay(run_dir, case, original_report):
    """用该次工程的器件、符号与原规格复算展示说明中承诺的外供电流。"""
    from .design.spec import DesignSpec
    from .sim import simulate
    spec = DesignSpec.load(run_dir / case["spec"])
    if spec.fingerprint != original_report["specSha256"]:
        raise ValueError("满载复算规格与原生 PCB 运行的规格版本不同")
    for net, ma in case["externalLoadMa"].items():
        if not isinstance(ma, (float, int)) or isinstance(ma, bool) or ma <= 0:
            raise ValueError(f"{net} 外供电流必须为正数")
        spec.net_props[net]["externalLoadMa"] = ma
    def output(step):
        (file,) = (run_dir / "steps").glob(f"*_{step}.json")
        return json.loads(file.read_text(encoding="utf-8"))["output"]
    with TemporaryDirectory() as folder:
        dest = Path(folder)
        result = simulate(spec, output("resolve_parts"), dest, symbols=output("symbol_geometry"))
        measured = {c["item"] for c in result["checks"] if c["ok"]}
        missing = [f"{n} 满载电流预算" for n in case["externalLoadMa"] if f"{n} 满载电流预算" not in measured]
        if not result["ok"] or missing:
            errors = [c["message"] for c in result["checks"] if not c["ok"]]
            if result.get("error"):
                errors.append(result["error"])
            raise ValueError("同版外部负载验证未通过：" + "；".join(errors + missing))
        return {name: (dest / name).read_bytes() for name in ("sim.md", "sim.cir", "sim.log")}


NATIVE_VIEWS = [
    ("pcb-3d.png", "嘉立创 3D", "嘉立创 EDA 专业版原生 3D 预览。器件外观取决于封装库中的模型。"),
    ("pcb-native.png", "PCB 原图", "嘉立创 EDA 专业版 PCB 编辑器原始画布，保留工程的图层颜色和丝印。"),
]
LAYER_VIEWS = [
    ("board_top.svg", "顶层示意", "顶层焊盘、走线与覆铜示意。丝印和外形为示意。"),
    ("board_bottom.svg", "底层示意", "从顶面透视的底层走线与覆铜示意。"),
    ("traces_top.svg", "顶层走线", "顶层走线中心线、焊盘和过孔。此视图隐藏铺铜。"),
    ("traces_bottom.svg", "底层走线", "底层走线中心线，从顶面透视。此视图隐藏铺铜。"),
]


def _viewer(views):
    """原生画布、3D 与分层示意图共用切换和缩放控件。"""
    if not views:
        return ""
    primary, primary_label, note = views[0]
    tabs = "".join(
        f'<button type="button" data-layer="{name}" data-note="{_e(caption)}" aria-pressed="{str(i == 0).lower()}">{label}</button>'
        for i, (name, label, caption) in enumerate(views)
    )
    return (f'<div class="viewer"><div class="board-window" id="board-window" tabindex="-1" role="region" aria-label="PCB 视图">'
            f'<img id="board" src="{primary}" alt="{primary_label}"></div>'
            f'<div><div class="toggle" role="group" aria-label="PCB 视图">{tabs}</div></div>'
            f'<button class="board-zoom" id="board-zoom" type="button" aria-controls="board-window" aria-pressed="false">放大 4×</button>'
            f'<a class="board-zoom" id="board-source" href="{primary}" target="_blank" rel="noopener">打开原图 ↗</a>'
            f'<div class="vnote" id="vnote" aria-live="polite">{_e(note)}</div></div>')


def _step_detail(step):
    text = _e(step["summary"].replace("详见 sim/sim.md", "详见电源仿真逐项结果"))
    if len(text) <= 600:
        return text
    return f'<details><summary>展开{_e(step["label"])}的明细和提示</summary>{text}</details>'


def _verification(run: dict, show_process: bool) -> str:
    if not show_process:
        warnings = run["report"]["release"]["warnings"]
        items = "".join(f'<li>{_e(sanitize(w["message"]))}</li>' for w in warnings)
        return (f'<section class="wrap" id="verification"><h2>发版提示</h2>'
                f'<details><summary>查看 {len(warnings)} 条核对提示</summary><ul class="notes">{items}</ul></details></section>')
    # 闭环步骤，按阶段分组（保持原顺序）
    groups: list[tuple[str, list]] = []
    for s in run["steps"] + run["releaseSteps"]:
        ph = next((p for p, names in PHASES if s["name"] in names), "其他")
        if groups and groups[-1][0] == ph:
            groups[-1][1].append(s)
        else:
            groups.append((ph, [s]))
    ph_html = ""
    for ph, ss in groups:
        ok = sum(1 for s in ss if s["ok"])
        rows = "".join(f'<div class="step"><div class="ic{"" if s["ok"] else " bad"}">{"✓" if s["ok"] else "✗"}</div><div class="lb">{_e(s["label"])}</div>'
                       f'<div class="tm num">{s["seconds"]:.1f} s</div><div class="sm">{_step_detail(s)}</div></div>' for s in ss)
        ph_html += f'<div class="phase"><header>{_e(ph)}<span>{ok}/{len(ss)} 通过 · {sum(s["seconds"] for s in ss):.1f} 秒</span></header>{rows}</div>'
    total = sum(s["seconds"] for s in run["steps"])
    release_note = "下单文件由一次独立的发版运行导出，记录附在各阶段之后。" if run["releaseSteps"] else ""
    return (f'<section class="wrap" id="verification"><h2>闭环验证</h2><p class="sub">{len(run["steps"])} 步，程序执行共 {total:.0f} 秒。'
            f'{release_note}</p><div class="phases">{ph_html}</div></section>')


def build_entry(run_dir: Path, meta_path: Path, site: Path) -> Path:
    from .pcb_svg import write_board_svgs
    run_dir, meta_path, site = Path(run_dir), Path(meta_path), Path(site)
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    slug = meta["slug"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise ValueError("slug 只能用小写字母、数字和中划线")
    rel_run = meta.get("releaseRun")
    if rel_run and not Path(rel_run).exists():          # 相对路径先按当前目录（仓库根），再按说明文件所在目录
        rel_run = meta_path.parent / rel_run
    placement_run = meta_path.parent / meta["placementRun"] if "placementRun" in meta else None
    run = load_run(run_dir, Path(rel_run) if rel_run else None, placement_run)
    placement = None
    if meta.get("automaticPlacement") and run["placed"]:
        placement = {"model": run["pinned"], "script": run["placed"] - run["pinned"]}
    show_process = meta.get("showProcess", True)
    facts = _facts(run, show_process=show_process)
    if run["report"].get("ok") is not True or not _passing_facts(facts):
        raise ValueError("公开展示需要本次设计成功、原生 PCB DRC 为零、同版电源仿真实际检查全部通过")
    load_evidence = None
    if "fullLoadCase" in meta:
        load_evidence = _external_load_replay(run_dir, meta["fullLoadCase"], run["report"])
    native = meta.get("nativeViews")
    if native:
        originals = {name: (run_dir / name).read_bytes() for name, _, _ in NATIVE_VIEWS}
    out = site / "showcase" / slug
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    boards = write_board_svgs(run_dir, out)
    from .digest import schematic_images
    schematics = []
    for src, name, caption in schematic_images(run_dir):
        shutil.copy2(src, out / name)
        schematics.append((name, caption))
    imgs = []
    from .design.pcb_render import routed_caption
    layers = run["layers"]
    for name, cap in IMAGES:
        if (run_dir / name).exists():
            shutil.copy2(run_dir / name, out / name)
            imgs.append((name, cap.format(routed=routed_caption(layers))))
    shots = []
    screenshots = meta.get("screenshots", []) if show_process else []
    for i, sh in enumerate(screenshots):
        src = (meta_path.parent / sh["path"]).resolve()
        if src.exists():
            dst = f"shot{i + 1}{src.suffix.lower()}"
            shutil.copy2(src, out / dst)
            shots.append((dst, sh.get("caption", "")))
    files = []
    rel = run["report"].get("release") or {}
    for f in rel.get("files") or []:
        p = run["relDir"] / "release" / Path(f).name
        if p.exists() and p.suffix.lower() in (".zip", ".csv", ".ipc", ".356a") and ".utf8." not in p.name:
            shutil.copy2(p, out / p.name)
            files.append((p.name, p.stat().st_size))
    r = run["report"]
    good = lambda v: bool(re.fullmatch(r"0 个错误|通过|全部通过(?:（\d+ 项）)?|(\d+)/\1(?: 通过)?", v))

    # 首屏：标题、对话、板子
    chips = "".join(f'<span class="chip{c}">{_e(t)}</span>' for t, c in [
        (meta.get("model", "") + (f" · {meta['effort']}" if meta.get("effort") else ""), " cu"), (layers_zh(layers), ""),
        (f"{r['boardMm'][0]:g} × {r['boardMm'][1]:g} mm" if r.get("boardMm") else "", ""), (meta.get("date", ""), "")] if t)
    views = []
    if native:
        for name, data in originals.items():
            (out / name).write_bytes(data)
        views.extend(NATIVE_VIEWS)
    if meta.get("showRoutedFirst"):
        routed_name = next(name for name, _ in imgs if name == "pcb_routed.png")
        views.append((routed_name, "布线总览", f"本次工程的布线图。{routed_caption(layers)}。"))
    if boards:
        views.extend(LAYER_VIEWS)
    viewer = _viewer(views)
    review = meta.get("review")
    summary = review["summary"] if review else _reply(facts, layers)
    hero = (f'<div class="hero-grid"><div><div class="crumb"><a href="../../index.html#showcase">全部展示</a> / {_e(meta["title"])}</div>'
            f'<h1 class="entry">{_e(meta["title"])}</h1><div class="chips">{chips}</div>'
            f'<div class="chat"><div class="msg user"><small>{_e(meta.get("wishLabel") or "用户")}</small>{_e(meta["wish"])}</div>'
            + "".join(f'<div class="msg {"user" if d.get("role") == "user" else "bot"}"><small>{_e("用户" if d.get("role") == "user" else (meta.get("model") or "Agent"))}</small>'
                      f'{_e(d["text"])}</div>' for d in meta.get("dialog") or [])
            + f'<div class="msg bot"><small>EasyBoard 运行摘要</small>{_e(summary)}</div></div></div>'
            f'{viewer}</div>')

    kpis = "".join(f'<div class="kpi{" good" if good(v) else ""}"><div class="k">{_e(k)}</div><div class="v num">{_e(v)}</div>'
                   f'<div class="d">{_e(d)}</div></div>' for k, v, d in facts[:8])
    placement_note = _placement_html(placement) if placement else ""
    body = f'<div class="wrap band"><div class="grid">{kpis}</div>{placement_note}</div>'

    if review:
        link = (f'<a href="../../assets/{slug}/index.html">查看改线前后对照与复核记录 →</a>'
                if show_process else '<a href="#verification">查看发版提示 →</a>')
        body += (f'<aside class="wrap review-note"><strong>{_e(review["title"])}</strong><p>{_e(review["detail"])}</p>'
                 f'{link}</aside>')

    sim_file = run_dir / "sim" / "sim.md"
    if sim_file.is_file():
        for name in ("sim.cir", "sim.log"):
            shutil.copy2(sim_file.parent / name, out / name)
        text = sim_file.read_text(encoding="utf-8").replace("模型见 sim.cir，ngspice 输出见 sim.log。",
                     "[SPICE 输入](sim.cir) · [ngspice 原始输出](sim.log)")
        text = re.sub(r"^引擎：.*/ngspice$", "引擎为 ngspice", text, flags=re.M)
        (out / "power-simulation.md").write_text(text, encoding="utf-8")
        body += '<section class="wrap"><h2>电源仿真</h2><p class="sub"><a href="power-simulation.md">查看这块板的 ngspice 逐项结果与建模假设</a> · <a href="sim.cir">SPICE 输入</a> · <a href="sim.log">求解器输出</a>。板级通信、温升与热插拔仍需样机验证。</p></section>'
    if load_evidence is not None:
        load_dir = out / "full-load"
        load_dir.mkdir()
        for name, data in load_evidence.items():
            (load_dir / name).write_bytes(data)
        body += '<section class="wrap"><h2>外部满载工况</h2><p><a href="full-load/sim.md">逐项复算</a> · <a href="full-load/sim.cir">SPICE 输入</a> · <a href="full-load/sim.log">求解器输出</a></p></section>'
    design = meta.get("design")
    if design is not None:
        body += _design_sections(design, r["boardMm"], meta_path.parent, run_dir)
    st = meta.get("stats") or {}
    arows = [("模型", (meta.get("model") or "") + (f"（{meta['effort']}）" if meta.get("effort") else "")), ("Agent 宿主", meta.get("host")),
             ("对话轮数", st.get("turns")), ("工具调用", f"{st['steps']} 步" if st.get("steps") else None), ("消耗 token", st.get("tokens")),
             ("缓存命中", st.get("cacheHit")), ("输出速度", f"{st['tokPerSec']} tok/s" if st.get("tokPerSec") else None),
             ("用时", st.get("duration") or (f"{st['minutes']} 分钟" if st.get("minutes") else None))]
    atiles = "".join(f'<div class="kpi"><div class="k">{_e(k)}</div><div class="v num" style="font-size:20px">{_e(v)}</div></div>'
                     for k, v in arows if v not in (None, ""))
    notes = "".join(f"<li>{_e(n)}</li>" for n in meta.get("notes") or [])
    if atiles:
        method = review["method"] if review else "模型理解需求、选型和编写设计规格，调用 EasyBoard 画图、仿真、排布布线、逐步核对和导出下单文件。"
        body += (f'<section class="wrap"><h2>Agent 怎么做的</h2><p class="sub">{_e(method)}</p><div class="agent">{atiles}</div>'
                 + (f'<ul class="notes">{notes}</ul>' if notes else "") + "</section>")
    if len(schematics) == 1:
        name, caption = schematics[0]
        body += (f'<section class="wrap"><h2>原理图</h2><p class="sub">原理图（按功能块分区绘制，回读网表逐脚核对）。点图放大。</p>'
                 f'<figure><img src="{name}" alt="{caption}" loading="lazy"></figure></section>')
    elif schematics:
        figures = "".join(f'<figure><img src="{n}" alt="{c}" loading="lazy"><figcaption>{c}</figcaption></figure>'
                          for n, c in schematics)
        gallery = f'<div class="two">{figures}</div>'
        if len(schematics) > 6:
            gallery = f'<details><summary>展开 {len(schematics)} 页原理图</summary>{gallery}</details>'
        body += ('<section class="wrap"><h2>原理图</h2><p class="sub">按功能块分区绘制，回读网表逐脚核对。点图放大。</p>'
                 f'{gallery}</section>')
    if imgs:
        body += ('<section class="wrap"><h2>工程视图</h2><p class="sub">程序生成的排布与布线检查图，与编辑器读回的数据一致。点图放大。</p><div class="two">'
                 + "".join(f'<figure><img src="{n}" alt="{_e(c)}" loading="lazy"><figcaption>{_e(c)}</figcaption></figure>' for n, c in imgs) + "</div></section>")
    if shots:
        body += ('<section class="wrap"><h2>过程截图</h2><div class="two">'
                 + "".join(f'<figure><img src="{n}" alt="{_e(c)}" loading="lazy"><figcaption>{_e(c)}</figcaption></figure>' for n, c in shots) + "</div></section>")
    body += _verification(run, show_process)
    if run["bom"]:
        rows = "".join(f"<tr><td class='wrap'>{_e(', '.join(b.get('refs') or []))}</td><td>{_e(b.get('value') or b.get('comment', ''))}</td>"
                       f"<td>{_e(b.get('footprint', ''))}</td><td class='mono'>{_e(b.get('lcsc', ''))}</td><td class='num'>{_e(b.get('quantity', ''))}</td></tr>"
                       for b in run["bom"])
        body += ('<section class="wrap"><h2>物料清单</h2><p class="sub">来自同版工程导出的 BOM，按立创编号汇总。</p><div class="scroll"><table><thead><tr>'
                 f'<th>位号</th><th>值 / 型号</th><th>封装</th><th>立创编号</th><th>数量</th></tr></thead><tbody>{rows}</tbody></table></div></section>')
    if files:
        heading = "工程复核文件" if review else "下单文件"
        notice = review["fileNote"] if review else "已核对铜层、BOM、坐标及 IPC 网表。"
        body += (f'<section class="wrap" id="files"><h2>{heading}</h2><p class="sub">{_e(notice)}</p><div class="files">'
                 + "".join(f'<a class="file" href="{_e(n)}" download><i>{_ext(n)}</i><div>{_e(n)}<small>{sz / 1024:.0f} KB</small></div></a>' for n, sz in files)
                 + "</div></section>")
    links = [f'<a href="{n}">{c} PNG</a>' for n, c in schematics]      # 本页自带的原理图各页：一定有效
    if design is not None and design.get("sourceDir"):
        src_dir = meta_path.parent / design["sourceDir"]
        src_dir = src_dir if src_dir.exists() else Path(design["sourceDir"])
        if same_release(src_dir, run["relDir"] / "release"):      # 示例目录与本次运行是同一版才链接
            source = _e(design["sourceDir"])
            links = [f'<a href="{REPO}/blob/main/{source}/README.md">设计说明、BOM 与复现命令</a>',
                     f'<a href="{REPO}/tree/main/{source}/release">下单文件目录</a>', *links,
                     f'<a href="{REPO}/tree/main/{source}/eda-project">可编辑 EDA 工程</a>']
        else:
            import sys
            print(f"警告：{design['sourceDir']}/release 与本次运行导出的下单文件不一致（不是同一版），不放该目录的链接", file=sys.stderr)
    if design is not None and links and not review:
        body += '<p class="wrap">' + " · ".join(links) + "</p>"
    body += ('<section class="wrap"><h2>自己试一下</h2><p class="sub">需要嘉立创 EDA 专业版桌面客户端（保持打开）与 Python 3.10+。</p><pre><code>'
             f'git clone {REPO}.git && cd easyboard\n'
             'python3 -m venv .venv && .venv/bin/pip install -e ".[preview]"\n'
             '.venv/bin/easyboard skills install --host all   <span class="c"># 安装到支持的 Agent 宿主</span>\n'
             '.venv/bin/easyboard doctor                      <span class="c"># 检查客户端、连接与窗口</span>\n'
             '<span class="c"># 然后对 Agent 说出你想要的板子</span></code></pre></section>')
    page = _page(f"{meta['title']} · EasyBoard", hero, body, 2, meta["wish"][:120])
    (out / "index.html").write_text(page, encoding="utf-8")
    entry = {"slug": slug, "title": meta["title"], "model": meta.get("model"), "date": meta.get("date"), "wish": meta["wish"],
             "boardMm": r.get("boardMm"), "layers": layers, "facts": facts, "steps": len(run["steps"]),
             "thumb": views[0][0] if views else ("pcb_routed.png" if (out / "pcb_routed.png").exists() else None),
             "order": meta.get("order", 0)}
    if review:
        entry["scope"] = review["title"]
    if placement:
        entry["placement"] = placement
    if "family" in meta:
        entry["family"] = meta["family"]
    (out / "entry.json").write_text(json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")
    build_index(site)
    return out / "index.html"


def _routing_study(source: Path) -> str:
    """展示保留原布局的单次布线，区别于整板运行报告。"""
    folder = source.parent
    meta = json.loads(source.read_text(encoding="utf-8"))
    title, model = _e(meta["title"]), _e(meta["model"])
    size = " × ".join(f"{n:g}" for n in meta["boardMm"]) + " mm"
    chips = (f'<span class="chip cu">{model}</span><span class="chip">{layers_zh(meta["layers"])}</span>'
             '<span class="chip">仅布线</span>')
    views = [(f"independent/{name}", label, note) for name, label, note in NATIVE_VIEWS + meta["photos"]]
    hero = ('<div class="hero-grid route-study"><div><p class="crumb"><a href="../../index.html#showcase">全部展示</a> / 单阶段调用</p>'
            f'<h1 class="entry">{title}</h1><div class="chips">{chips}<span class="chip">{size}</span>'
            f'<span class="chip">{_e(meta["date"])}</span></div>'
            '<p class="lead">保留原有器件布局，单独调用布线 Skill。</p>'
            f'<div class="msg user"><small>用户</small>{_e(meta["wish"])}</div>'
            f'<p class="route-intro">{_e(meta["description"])}</p>'
            '<div class="btns"><a class="btn primary" href="#copper">逐层看布线</a>'
            '<a class="btn ghost" href="#invoke">如何单独调用</a></div></div>'
            f'{_viewer(views)}</div>')
    kpis = "".join(f'<div class="kpi"><div class="k">{_e(k)}</div><div class="v num">{_e(v)}</div>'
                   f'<div class="d">{_e(d)}</div></div>' for k, v, d in meta["facts"])
    controls = []
    for i, layer in enumerate(meta["copper"]):
        key, label = _e(layer["id"]), _e(layer["label"])
        tracks = f'{layer["tracks"]:,} 段线' if layer["tracks"] else "地平面"
        file = f"independent/layer-{i + 1}.png"
        alt = f"{key} {label} · Gerber 铜层"
        note = f'{key} · {tracks}　{_e(layer["note"])}'
        controls.append(f'<button type="button" data-copper="{file}" data-label="{alt}" data-note="{note}" '
                        f'aria-controls="copper-image" aria-pressed="{str(i == 0).lower()}">'
                        f'<b>{key}</b>{label}<small class="num">{tracks}</small></button>')
        if i == 0:
            first_image, first_alt, first_note = file, alt, note
    rows = "".join(f'<tr><th scope="row">{_e(k)}</th><td class="wrap">{_e(text)}</td></tr>'
                   for k, text in meta["findings"])
    links = "".join(f'<a class="file" href="{_e(name)}"><i>{_e(Path(name).suffix[1:].upper())}</i>{_e(label)}</a>'
                    for name, label in meta["links"])
    body = (f'<div class="wrap band"><div class="grid">{kpis}</div></div>'
            '<section class="wrap" id="copper"><h2>逐层看布线与铺铜</h2>'
            '<p class="sub">按顶视方向查看六层 Gerber。亮色为铜，深色为无铜区和钻孔。点击图片可放大。</p>'
            '<div class="copper"><figure>'
            f'<img id="copper-image" src="{first_image}" alt="{first_alt}" loading="lazy">'
            f'<figcaption id="copper-note" aria-live="polite">{first_note}</figcaption></figure>'
            f'<div class="copper-controls" role="group" aria-label="选择铜层">{"".join(controls)}'
            f'<a id="copper-source" href="{first_image}" target="_blank" rel="noopener">打开本层原图 ↗</a>'
            '</div></div></section>'
            '<section class="wrap" id="invoke"><h2>单独调用布线 Skill</h2>'
            '<p class="sub">在 Codex 中打开已有工程，指定工作副本后输入下面这句话。</p>'
            f'<pre><code>$easyboard-route {_e(meta["wish"])}</code></pre>'
            f'<p class="case-detail">{_e(meta["method"])}</p></section>'
            '<section class="wrap route-review"><h2>核对结果与范围</h2>'
            f'<div class="scroll"><table>{rows}</table></div>'
            f'<aside class="review-note">{_e(meta["scope"])}</aside></section>'
            f'<section class="wrap"><h2>查看量测记录</h2><div class="files">{links}</div></section>')
    page = _page(meta["title"] + " · EasyBoard", hero, body, 2, meta["summary"])
    (folder / "index.html").write_text(page, encoding="utf-8")
    url = f'showcase/{_e(folder.name)}'
    return (f'<a class="card" href="{url}/index.html" data-study="route">'
            f'<div class="pic native"><img src="{url}/{views[0][0]}" alt="{title}" loading="lazy"></div>'
            f'<div class="body"><div>{chips}</div><div class="t">{title}</div>'
            f'<div class="m num">{size} · 单独调用 $easyboard-route</div>'
            f'<div class="w">{_e(meta["summary"])}</div></div></a>')



def _showcase_order(entry):
    """题号决定首页位置，模型的展示优先级只决定同题默认版本。"""
    demo = re.match(r"demo([0-9]+)(?:-|$)", entry["slug"])
    number = int(demo[1]) if demo else float("inf")
    return number, "issue" in entry, -entry.get("order", 0), entry.get("date") or "", entry["slug"]


def build_index(site: Path) -> Path:
    site = Path(site)
    (site / "assets").mkdir(parents=True, exist_ok=True)
    (site / "assets" / "site.css").write_text(CSS.lstrip(), encoding="utf-8")
    (site / "assets" / "site.js").write_text(JS.lstrip(), encoding="utf-8")
    (site / ".nojekyll").write_text("", encoding="utf-8")       # 不经 Jekyll，Markdown 原样提供
    entries = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((site / "showcase").glob("*/entry.json"))]
    entries = [e for e in entries if _passing_facts(e["facts"])]
    entries.sort(key=_showcase_order)
    families = _model_choices(site, entries)
    feat = entries[0] if entries else None
    stage = ""
    if feat and feat.get("thumb"):
        stage = (f'<a class="board-stage" href="showcase/{feat["slug"]}/index.html"><img src="showcase/{feat["slug"]}/{feat["thumb"]}" alt="{_e(feat["title"])}">'
                 f'<span class="board-tag">{_e(feat.get("model") or "")} · {_e(feat["title"])}</span></a>')
    models = sorted({e["model"] for e in entries if e.get("model")})
    hero = ('<div class="hero-grid"><div><p class="eyebrow">嘉立创 EDA × AI Agent</p>'
            '<h1>EasyBoard<br><em>硬件全流程 Agent</em></h1>'
            '<p class="lead">EasyBoard 是一个 Agent Skill 加一套固定程序。模型理解需求、选型、写设计规格；程序画原理图、读数据手册、仿真、'
            '排布布线、出下单文件，每一步回读核对，出错把原因交回模型改了重跑。硬件闭环已通过工程验证，软件编写、固件编译与烧录正在开发。'
            + (f"整板案例包含 {'、'.join(_e(m) for m in models)} 参与设计的版本。" if models else "") + '</p>'
            f'<div class="btns"><a class="btn primary" href="#showcase">看展示</a><a class="btn ghost" href="{REPO}">GitHub 源码</a></div></div>'
            f'{stage}</div>')
    body = ""
    if feat:
        f = {k: v for k, v, _ in feat.get("facts") or []}
        band = [("需求", "一句话", "说出功能、供电、接口与尺寸"), ("闭环步骤", f.get("闭环步骤", "—"), "设计运行的实际记录"),
                ("PCB DRC", f.get("PCB DRC", "—"), f"嘉立创{layers_zh(feat.get('layers') or 2)}工艺规则"), ("板框", f.get("板框", "—"), "编辑器读回的 PCB 板框")]
        body += ('<div class="wrap band"><div class="grid">' + "".join(
            f'<div class="kpi{" good" if "0 个错误" in v else ""}"><div class="k">{_e(k)}</div><div class="v num">{_e(v)}</div><div class="d">{_e(d)}</div></div>'
            for k, v, d in band) + "</div></div>")
    body += ('<section class="wrap" id="flow"><h2>从一句话到下单文件，再到固件</h2><p class="sub">模型做判断，程序做执行与核对。从需求开始做整板，也可以在已有工程中单独调用原理图、布局或布线 Skill。</p>'
             '<div class="flow">' + "".join(f'<div class="node{" wip" if d.startswith("开发中") else ""}"><div class="via"></div><div><b>{_e(t)}'
             + ('<em class="wipchip">开发中</em>' if d.startswith("开发中") else "") + f'</b><span>{_e(d.removeprefix("开发中："))}</span></div></div>' for t, d in FLOW)
             + "</div></section>")
    cards = ""
    for variants in families:
        e = variants[0]
        fact = {k: v for k, v, _ in e.get("facts") or []}
        meta_line = " · ".join(x for x in [f"{e['boardMm'][0]:g} × {e['boardMm'][1]:g} mm" if e.get("boardMm") else None,
                                           f"DRC {fact['PCB DRC']}" if fact.get("PCB DRC") else None, fact.get("闭环步骤"), e.get("date"), fact.get("满载复核"), e.get("scope")] if x)
        pic = "pic native" if e.get("thumb") == "pcb-3d.png" else "pic"
        img = f'<div class="{pic}"><img src="showcase/{e["slug"]}/{e["thumb"]}" alt="{_e(e["title"])}" loading="lazy"></div>' if e.get("thumb") else ""
        mchip = "".join(f'<span class="chip cu">{_model_label(v)}</span>' for v in variants if v.get("model"))
        cards += (f'<a class="card" href="showcase/{e["slug"]}/index.html">{img}<div class="body">'
                  f'<div>{mchip}<span class="chip">{layers_zh(e.get("layers") or 2)}</span></div>'
                  f'<div class="t">{_e(e["title"])}</div><div class="m num">{_e(meta_line)}</div>'
                  f'{_placement_lines(variants)}<div class="w">“{_e(e["wish"])}”</div></div></a>')
    studies = sorted((site / "showcase").glob("*/routing-study.json"))
    cards += "".join(_routing_study(source) for source in studies)
    placement_intro = ""
    if any("placement" in e for e in entries):
        placement_intro = "标注坐标来源的版本均由模型调用 EasyBoard 自动摆放，无人工摆放。模型给定和脚本计算分别统计规格中已有坐标、由排布脚本计算坐标的器件数。"
    gallery = ""
    if (families or studies) and all(group[0].get("thumb") == "pcb-3d.png" for group in families):
        gallery = ('<div class="toggle" role="group" aria-label="切换展示封面">'
                   '<button type="button" data-gallery="pcb-3d.png" aria-pressed="true">嘉立创 3D</button>'
                   '<button type="button" data-gallery="pcb-native.png" aria-pressed="false">PCB 原图</button></div>')
    body += (f'<section class="wrap" id="showcase"><div class="show-head"><h2>展示</h2>{gallery}</div><p class="sub">{placement_intro}详情页可以切换嘉立创原生 3D、PCB 原图和分层走线。整板案例按版本列出 DRC 和直流仿真结果。单阶段案例列出本次调用的改动和验证范围。</p>'
             + (f'<div class="cards">{cards}</div>' if cards else "<p>还没有展示。</p>") + "</section>")
    body += ('<section class="wrap"><h2>整板设计的检查项目</h2><p class="sub">由固定程序执行，不靠模型自觉。</p><div class="checks">'
             + "".join(f'<div class="check"><b>{_e(k)}</b><span>{_e(d)}</span></div>' for k, d in CHECKS) + "</div></section>")
    (site / "index.html").write_text(_page("EasyBoard · 硬件全流程 Agent", hero, body, 0,
                                           "EasyBoard：硬件全流程 Agent，许愿式做硬件。"), encoding="utf-8")
    return site / "index.html"
