"""展示页：把一次运行（运行目录）和一段说明（许愿原话、用的模型、对话统计）生成静态网页，放进 docs/，由 GitHub Pages 托管。

  easyboard showcase RUN_DIR --meta meta.json [--site docs]

  · 每个展示一页：docs/showcase/<slug>/index.html，图片与下单文件复制到同一目录；首页 docs/index.html 列出全部展示。
  · 内容全部取自运行目录（report.json、各步摘要、原理图 / PCB 图、release/ 下单文件），不手写结果；同一运行生成同样的页面。
  · 公开前去掉本机信息：本机用户目录换成 ~，运行目录前缀去掉。
  · meta.json：{slug, title, wish, model, effort?, host?, date?, stats?: {turns, steps, tokens, cacheHit, tokPerSec, minutes},
                notes?: [..], screenshots?: [{path, caption}]}；路径相对 meta.json 所在目录。
"""
from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

REPO = "https://github.com/gjjjjjjjjjy/easyboard"
TAGS = ["#嘉立创EDA AI生态热身赛", "#嘉立创EDA CLI API AI硬件开发工具生态热身赛"]

STEP_LABELS = {
    "lint": "规格检查", "environment": "运行环境", "claim_session": "占用编辑器会话", "create_project": "新建工程",
    "find_board": "定位板子", "project_tree": "读取工程结构", "resolve_parts": "解析料号", "symbol_geometry": "读取符号几何",
    "pin_names": "引脚名核对", "prepare_pages": "准备图页", "sch_scan": "扫描原理图", "plan_schematic": "规划原理图",
    "place_parts": "摆放器件", "sch_refresh": "摆放器件", "draw_zones": "绘制功能分区", "draw_wires": "绘制导线",
    "wire_nets": "连接网络", "schematic_check": "原理图 DRC", "verify_netlist": "网表逐脚核对", "datasheet_pins": "数据手册引脚核对",
    "derating": "器件降额核对", "simulate": "电源仿真（ngspice）", "pcb_clear": "清理旧 PCB", "pcb_import": "导入 PCB",
    "pcb_prepare": "导入器件与焊盘", "pcb_pads": "读取焊盘", "pcb_new_parts": "新增器件", "plan_pcb": "规则排布",
    "pcb_autolayout": "自动布局（对照）", "pcb_apply": "写入排布", "pcb_outline": "板框", "check_pcb": "排布规则检查",
    "fp_slots": "读取槽孔 / 定位孔", "plan_routing": "布线规划", "pcb_route": "布线与铺铜", "pcb_reroute": "重新布线",
    "pcb_repour": "重新铺铜", "pcb_stitch": "缝合过孔与 DRC", "via_in_pad": "过孔压焊盘检查", "release": "发版核对（Gerber / BOM / 坐标）",
}
IMAGES = [("schematic.png", "原理图（按功能块分区绘制，回读网表逐脚核对）"),
          ("pcb_preview.png", "PCB 排布（规则排布，不用编辑器自动布局）"),
          ("pcb_routed.png", "PCB 布线（红：顶层，蓝：底层，绿：过孔；虚线为固定脚本直连）")]


def sanitize(text: str, run_dir: Path | None = None) -> str:
    """去掉本机信息：用户目录 → ~，运行目录前缀去掉。"""
    s = str(text)
    home = str(Path.home())
    s = s.replace(home, "~")
    if run_dir is not None:
        s = s.replace(str(run_dir) + "/", "").replace(f"runs/{run_dir.name}/", "")
    return re.sub(r"runs/\d{8}-\d{6}-[\w.-]+/", "", s)


def _e(s) -> str:
    return html.escape(str(s), quote=True)


def load_run(run_dir: Path) -> dict:
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    steps = [{"name": s["name"], "label": STEP_LABELS.get(s["name"], s["name"]), "ok": bool(s.get("ok")),
              "seconds": s.get("seconds") or 0, "summary": sanitize(s.get("summary") or "", run_dir)} for s in report.get("steps", [])]
    by = {s["name"]: s for s in steps}
    bom = []
    rel = report.get("release") or {}
    for f in (rel.get("files") or []):
        p = run_dir / "release" / Path(f).name
        if p.suffix == ".csv" and "bom" in p.name.lower() and p.exists():
            from .release import decode_text, parse_bom
            bom = parse_bom(decode_text(p.read_bytes()))
    return {"report": report, "steps": steps, "by": by, "bom": bom}


def _facts(run: dict) -> list[tuple[str, str, str]]:
    """（标题，数值，说明）。"""
    r, by = run["report"], run["by"]
    out = []
    mm = r.get("boardMm")
    if mm:
        out.append(("板框", f"{mm[0]:g} × {mm[1]:g} mm", "两层板，板框按器件占用自动收紧"))
    cats = (r.get("pcbDrc") or {}).get("byCategory")
    if cats is not None:
        n = sum(cats.values()) if isinstance(cats, dict) else 0
        out.append(("PCB DRC", "0 个错误" if not n else f"{n} 个", "嘉立创两层板工艺规则"))
    if "verify_netlist" in by:
        m = re.search(r"连接 (\d+)/(\d+) 一致", by["verify_netlist"]["summary"])
        out.append(("网表核对", f"{m.group(1)}/{m.group(2)}" if m else ("通过" if by["verify_netlist"]["ok"] else "未通过"), "回读编辑器网表，逐脚与规格比对"))
    d = r.get("derating") or {}
    if d.get("checked"):
        out.append(("器件降额", f"{d.get('passed')}/{d.get('checked')}", "电容耐压、稳压器、二极管等按规格电压电流核对"))
    if "simulate" in by:
        m = re.search(r"（(\d+) 项）", by["simulate"]["summary"])
        out.append(("电源仿真", ("全部通过" if by["simulate"]["ok"] else "未通过") + (f"（{m.group(1)} 项）" if m else ""), "ngspice：电压、压差余量、功耗"))
    if "plan_routing" in by:
        m = re.search(r"直连 (\d+)/(\d+)", by["plan_routing"]["summary"])
        if m:
            out.append(("固定脚本直连", f"{m.group(1)}/{m.group(2)}", "其余连接交给编辑器布线引擎"))
    rel = r.get("release")
    if rel:
        out.append(("发版核对", "通过" if rel.get("ok") else "有问题", "Gerber / BOM / 坐标 / IPC 网表导出并核对"))
    ok = sum(1 for s in run["steps"] if s["ok"])
    out.append(("闭环步骤", f"{ok}/{len(run['steps'])} 通过", f"总耗时 {sum(s['seconds'] for s in run['steps']):.0f} 秒"))
    return out


CSS = """
:root{--bg:#f7f7f4;--card:#ffffff;--ink:#1d1f21;--muted:#5d646b;--line:#e2e2dc;--accent:#0b6e4f;--accent-soft:#e3f1ea;--warn:#a15c00;--code:#f0f0ea}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#121416;--card:#1b1e21;--ink:#e8e9ea;--muted:#9aa3ab;--line:#2c3035;--accent:#4cc495;--accent-soft:#163428;--warn:#e0a24a;--code:#22262a}}
:root[data-theme="dark"]{--bg:#121416;--card:#1b1e21;--ink:#e8e9ea;--muted:#9aa3ab;--line:#2c3035;--accent:#4cc495;--accent-soft:#163428;--warn:#e0a24a;--code:#22262a}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif}
a{color:var(--accent)}
.wrap{max-width:1040px;margin:0 auto;padding:0 16px}
.top{border-bottom:1px solid var(--line);background:var(--card)}
.top .wrap{display:flex;align-items:center;justify-content:space-between;height:56px}
.brand{font-weight:700;text-decoration:none;color:var(--ink)}
.brand span{color:var(--accent)}
.top nav a{margin-left:18px;text-decoration:none;color:var(--muted);font-size:15px}
.hero{padding:40px 0 8px}
.eyebrow{color:var(--accent);font-weight:600;font-size:14px;letter-spacing:.02em;margin:0 0 8px}
h1{font-size:30px;line-height:1.3;margin:0 0 16px}
h2{font-size:21px;margin:40px 0 14px}
.lead{color:var(--muted);max-width:760px}
.wish{margin:18px 0 0;padding:16px 20px;background:var(--card);border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:8px}
.wish b{display:block;font-size:13px;color:var(--muted);font-weight:600;margin-bottom:6px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px;margin-top:20px}
@media (max-width:520px){.grid{grid-template-columns:1fr 1fr}.tile .v{font-size:19px}}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.tile .k{font-size:13px;color:var(--muted)}
.tile .v{font-size:22px;font-weight:700;margin:2px 0}
.tile .d{font-size:13px;color:var(--muted);line-height:1.5}
.tile.good .v{color:var(--accent)}
figure{margin:0 0 18px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
figure img{width:100%;height:auto;display:block;border-radius:6px;background:#fff}
figcaption{font-size:14px;color:var(--muted);margin-top:8px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.grid>*,.two>*,.cards>*{min-width:0}
@media (max-width:760px){.two{grid-template-columns:1fr}h1{font-size:25px}}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;font-size:14px}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-weight:600;color:var(--muted);background:var(--code)}
tr:last-child td{border-bottom:0}
.scroll{overflow-x:auto}
.ok{color:var(--accent);font-weight:700}
.bad{color:var(--warn);font-weight:700}
.num{white-space:nowrap;color:var(--muted)}
.sum{color:var(--muted);word-break:break-word}
pre{background:var(--code);border:1px solid var(--line);border-radius:8px;padding:14px;overflow-x:auto;font-size:13.5px;line-height:1.55}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
ul.files{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:10px}
ul.files a{display:inline-block;padding:8px 14px;background:var(--card);border:1px solid var(--line);border-radius:8px;text-decoration:none}
.notes li{margin:4px 0}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px;margin-top:16px}
.card{display:block;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;text-decoration:none;color:var(--ink)}
.card img{width:100%;aspect-ratio:4/3;object-fit:contain;background:#fff;border-bottom:1px solid var(--line)}
.card .body{padding:14px 16px}
.card .t{font-weight:700;font-size:17px}
.card .m{font-size:14px;color:var(--muted);margin-top:4px}
.badge{display:inline-block;font-size:12px;padding:2px 8px;border-radius:999px;background:var(--accent-soft);color:var(--accent);font-weight:600;margin-right:6px}
footer{margin:56px 0 0;border-top:1px solid var(--line);padding:22px 0 40px;color:var(--muted);font-size:14px}
footer .tags span{margin-right:12px}
"""


def _page(title: str, body: str, depth: int) -> str:
    up = "../" * depth
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)}</title>
<link rel="stylesheet" href="{up}assets/site.css">
</head>
<body>
<header class="top"><div class="wrap">
  <a class="brand" href="{up}index.html">Easy<span>Board</span> 展示</a>
  <nav><a href="{up}index.html">全部展示</a><a href="{REPO}">GitHub</a></nav>
</div></header>
<main class="wrap">
{body}
</main>
<footer><div class="wrap">
  <div class="tags">{''.join(f'<span>{_e(t)}</span>' for t in TAGS)}</div>
  <p>EasyBoard 是第三方社区项目，只使用嘉立创 EDA 专业版内置的官方 CLI，非嘉立创官方产品。页面内容由 <code>easyboard showcase</code> 从运行记录生成。</p>
</div></footer>
</body>
</html>
"""


def _agent_block(meta: dict) -> str:
    st = meta.get("stats") or {}
    rows = [("模型", meta.get("model", "") + (f"（{meta['effort']}）" if meta.get("effort") else "")),
            ("Agent 宿主", meta.get("host")), ("对话轮数", st.get("turns")), ("工具调用步数", st.get("steps")),
            ("消耗 token", st.get("tokens")), ("缓存命中", st.get("cacheHit")), ("输出速度", f"{st['tokPerSec']} tok/s" if st.get("tokPerSec") else None),
            ("用时", f"{st['minutes']} 分钟" if st.get("minutes") else None)]
    tiles = "".join(f'<div class="tile"><div class="k">{_e(k)}</div><div class="v">{_e(v)}</div></div>' for k, v in rows if v not in (None, ""))
    notes = "".join(f"<li>{_e(n)}</li>" for n in meta.get("notes") or [])
    return (f'<h2>Agent 怎么做的</h2><div class="grid">{tiles}</div>'
            + (f'<ul class="notes">{notes}</ul>' if notes else ""))


def build_entry(run_dir: Path, meta_path: Path, site: Path) -> Path:
    run_dir, meta_path, site = Path(run_dir), Path(meta_path), Path(site)
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    slug = meta["slug"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise ValueError("slug 只能用小写字母、数字和中划线")
    run = load_run(run_dir)
    out = site / "showcase" / slug
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    imgs = []
    for name, cap in IMAGES:
        if (run_dir / name).exists():
            shutil.copy2(run_dir / name, out / name)
            imgs.append((name, cap))
    shots = []
    for i, sh in enumerate(meta.get("screenshots") or []):
        src = (meta_path.parent / sh["path"]).resolve()
        if src.exists():
            dst = f"shot{i + 1}{src.suffix.lower()}"
            shutil.copy2(src, out / dst)
            shots.append((dst, sh.get("caption", "")))
    files = []
    rel = run["report"].get("release") or {}
    for f in rel.get("files") or []:
        p = run_dir / "release" / Path(f).name
        if p.exists() and p.suffix.lower() in (".zip", ".csv", ".ipc", ".356a", ".md"):
            shutil.copy2(p, out / p.name)
            files.append(p.name)
    r = run["report"]
    facts = _facts(run)
    tiles = "".join(f'<div class="tile{" good" if ("0 个错误" in v or "通过" in v or re.fullmatch(r"(\d+)/\1", v)) else ""}">'
                    f'<div class="k">{_e(k)}</div><div class="v">{_e(v)}</div><div class="d">{_e(d)}</div></div>' for k, v, d in facts)
    eyebrow = " · ".join(x for x in [meta.get("model"), "两层板", f"{r['boardMm'][0]:g} × {r['boardMm'][1]:g} mm" if r.get("boardMm") else None,
                                     meta.get("date")] if x)
    figs = ""
    if imgs:
        sch = [x for x in imgs if x[0] == "schematic.png"]
        pcb = [x for x in imgs if x[0] != "schematic.png"]
        figs += "".join(f'<h2>原理图</h2><figure><img src="{n}" alt="{_e(c)}" loading="lazy"><figcaption>{_e(c)}</figcaption></figure>' for n, c in sch)
        if pcb:
            figs += '<h2>PCB</h2><div class="two">' + "".join(
                f'<figure><img src="{n}" alt="{_e(c)}" loading="lazy"><figcaption>{_e(c)}</figcaption></figure>' for n, c in pcb) + "</div>"
    if shots:
        figs += "<h2>过程截图</h2>" + "".join(f'<figure><img src="{n}" alt="{_e(c)}" loading="lazy"><figcaption>{_e(c)}</figcaption></figure>' for n, c in shots)
    bom = ""
    if run["bom"]:
        rows = "".join(f"<tr><td>{_e(', '.join(b.get('refs') or []))}</td><td>{_e(b.get('value') or b.get('comment', ''))}</td>"
                       f"<td>{_e(b.get('footprint', ''))}</td><td>{_e(b.get('lcsc', ''))}</td><td class='num'>{_e(b.get('quantity', ''))}</td></tr>"
                       for b in run["bom"])
        bom = ('<h2>物料清单（立创编号逐个核对过）</h2><div class="scroll"><table><thead><tr><th>位号</th><th>值 / 型号</th><th>封装</th>'
               f'<th>立创编号</th><th>数量</th></tr></thead><tbody>{rows}</tbody></table></div>')
    srows = "".join(f"<tr><td class='num'>{i}</td><td>{_e(s['label'])}</td><td class='{'ok' if s['ok'] else 'bad'}'>{'✓' if s['ok'] else '✗'}</td>"
                    f"<td class='num'>{s['seconds']:.1f} s</td><td class='sum'>{_e(s['summary'])}</td></tr>" for i, s in enumerate(run["steps"], 1))
    steps = ('<h2>闭环每一步（程序回读核对，失败即停）</h2><div class="scroll"><table><thead><tr><th>#</th><th>步骤</th><th>结果</th><th>耗时</th>'
             f'<th>说明</th></tr></thead><tbody>{srows}</tbody></table></div>')
    dl = ""
    if files:
        dl = '<h2>下单文件</h2><ul class="files">' + "".join(f'<li><a href="{_e(f)}" download>{_e(f)}</a></li>' for f in files) + "</ul>"
    body = (f'<section class="hero"><p class="eyebrow">{_e(eyebrow)}</p><h1>{_e(meta["title"])}</h1>'
            f'<div class="wish"><b>用户的原话</b>{_e(meta["wish"])}</div><div class="grid">{tiles}</div></section>'
            + _agent_block(meta) + figs + bom + steps + dl
            + '<h2>自己试一下</h2><pre><code>git clone ' + REPO + '.git\ncd easyboard\npython3 -m venv .venv &amp;&amp; .venv/bin/pip install -e ".[preview]"\n'
            '.venv/bin/easyboard skills install --host all   # 装进 Agent（Claude Code / Codex / OpenCode）\n'
            '.venv/bin/easyboard doctor                      # 嘉立创 EDA 专业版客户端保持打开\n'
            '# 然后对 Agent 说出你想要的板子</code></pre>')
    page = _page(f"{meta['title']} · EasyBoard 展示", body, 2)
    (out / "index.html").write_text(page, encoding="utf-8")
    entry = {"slug": slug, "title": meta["title"], "model": meta.get("model"), "date": meta.get("date"), "wish": meta["wish"],
             "boardMm": r.get("boardMm"), "facts": facts, "thumb": "pcb_routed.png" if (out / "pcb_routed.png").exists() else (imgs[0][0] if imgs else None),
             "order": meta.get("order", 0)}
    (out / "entry.json").write_text(json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")
    build_index(site)
    return out / "index.html"


def build_index(site: Path) -> Path:
    site = Path(site)
    (site / "assets").mkdir(parents=True, exist_ok=True)
    (site / "assets" / "site.css").write_text(CSS.lstrip(), encoding="utf-8")
    (site / ".nojekyll").write_text("", encoding="utf-8")       # 不经 Jekyll，Markdown 原样提供
    entries = []
    for f in sorted((site / "showcase").glob("*/entry.json")):
        entries.append(json.loads(f.read_text(encoding="utf-8")))
    entries.sort(key=lambda e: (-(e.get("order") or 0), e.get("date") or "", e["slug"]), reverse=False)
    cards = ""
    for e in entries:
        fact = {k: v for k, v, _ in e.get("facts") or []}
        meta_line = " · ".join(x for x in [f"{e['boardMm'][0]:g} × {e['boardMm'][1]:g} mm" if e.get("boardMm") else None,
                                           f"DRC {fact['PCB DRC']}" if fact.get("PCB DRC") else None, e.get("date")] if x)
        img = f'<img src="showcase/{e["slug"]}/{e["thumb"]}" alt="{_e(e["title"])} 的 PCB" loading="lazy">' if e.get("thumb") else ""
        cards += (f'<a class="card" href="showcase/{e["slug"]}/index.html">{img}<div class="body">'
                  f'<div>{f"<span class=badge>{_e(e["model"])}</span>" if e.get("model") else ""}<span class="badge">两层板</span></div>'
                  f'<div class="t">{_e(e["title"])}</div><div class="m">{_e(meta_line)}</div>'
                  f'<div class="m">“{_e(e["wish"][:90])}{"…" if len(e["wish"]) > 90 else ""}”</div></div></a>')
    body = ('<section class="hero"><p class="eyebrow">EasyBoard · 硬件全流程 Agent</p><h1>说出想要的板子，Agent 做到可以下单</h1>'
            '<p class="lead">EasyBoard 是一个 Agent Skill 加一套固定程序：Agent 负责理解需求、选型、写设计规格；程序负责原理图、网表核对、'
            '读数据手册、电源仿真、器件降额、PCB 排布与布线、DRC 和下单文件核对，每一步回读编辑器结果，出错就把原因交回 Agent 改了重跑。'
            '换模型也能跑——下面每块板都写明用的是哪个模型、花了多少轮对话。</p></section>'
            '<h2>展示</h2>' + (f'<div class="cards">{cards}</div>' if cards else "<p>还没有展示。</p>")
            + '<h2>闭环做了哪些检查</h2><div class="grid">'
            + "".join(f'<div class="tile"><div class="k">{_e(k)}</div><div class="d">{_e(d)}</div></div>' for k, d in [
                ("规格检查", "悬空网络、缺电流、引脚名、接口线序与描述一致"), ("网表逐脚核对", "回读编辑器网表，与规格逐脚比对"),
                ("读数据手册", "下载立创手册本地解析引脚表，与符号比对"), ("电源仿真", "ngspice：电压、压差余量、功耗、LED 电流"),
                ("器件降额", "电容耐压、稳压器、二极管、TVS、MOSFET、保险丝"), ("PCB", "规则排布、电源先布、固定脚本直连、地平面与缝合过孔、DRC 为 0"),
                ("发版核对", "Gerber / BOM / 坐标 / IPC 网表导出后逐项核对")])
            + f'</div><p class="lead" style="margin-top:18px">源码、设计说明与规则：<a href="{REPO}">{REPO}</a></p>')
    (site / "index.html").write_text(_page("EasyBoard 展示", body, 0), encoding="utf-8")
    return site / "index.html"
