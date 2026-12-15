"""把一次运行的 PCB 画成「实物风格」的 SVG（展示页用）：绿油、油下铜、沉金焊盘、过孔、槽孔、丝印位号。单位 mil。

数据全部取自运行目录：焊盘和板框（pcb_apply、pcb_plan.json 或原位修改的 pcb_pads）、走线与过孔（pcb_route / pcb_reroute 读回）、
覆铜区域（pcb_route 输入）、泪滴、缝合过孔（pcb_stitch）、槽孔（fp_slots）。
局部改线从最终整板回读绘制覆铜轮廓与热焊盘辐条。原建板记录按区域和网络间距绘制覆铜示意。
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

POUR_CLEAR = 10.0        # 示意用的覆铜间距
EDGE_CLEAR = 12.0
COLORS = {
    "mask": "#0f5132",        # 绿油（下面是基材）
    "mask_cu": "#1e7a4c",     # 绿油（下面是铜）
    "track": "#2a9460",       # 油下走线，比铺铜略亮
    "pad": "url(#gold)",
    "hole": "#101512",
    "silk": "#f3f2ea",
    "edge": "#0a3a24",
}


def _load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _step(run: Path, name: str) -> dict | None:
    for f in sorted((run / "steps").glob(f"*_{name}.json")):
        return _load(f)
    return None


def load_geometry(run: Path) -> dict | None:
    """读出画图要的几何（板框坐标，原点在板框左下角）。读不到焊盘或板框时返回 None。"""
    run = Path(run)
    plan = _load(run / "pcb_plan.json") or {}
    apply = (_step(run, "pcb_apply") or {}).get("output") or {}
    pads = apply.get("pads") or {}
    board = plan.get("boardMil")
    reroute = _step(run, "pcb_reroute")
    route = reroute if reroute is not None else (_step(run, "pcb_route") or {})
    rin, rout = route.get("input") or {}, route.get("output") or {}
    routed = rout.get("routed") or {}
    lines, vias = routed.get("lines") or [], routed.get("vias") or []
    ox, oy = (0.0, 0.0)
    revision = _step(run, "native_local_revision") is not None
    local = revision or (reroute is not None and rin.get("mode") == "local")
    fills = []
    if revision or reroute is not None:
        if local:
            # 局部改线步骤只记录变更，整板及实铺轮廓以改线后的编辑器回读为准。
            readback = json.loads((run / "critical-copper.json").read_text(encoding="utf-8"))
            lines, vias = readback["lines"], readback["vias"]
            fills = readback["fills"]
        else:
            readback = (_step(run, "pcb_pads") or {}).get("output") or {}
        outline = readback.get("outline")
        if outline is None:
            return None
        ox, oy, xmax, ymax = outline
        board = [xmax - ox, ymax - oy]
        pads = {ref: {**c, "x": c["x"] - ox, "y": c["y"] - oy,
                      "pads": [{**q, "x": q["x"] - ox, "y": q["y"] - oy} for q in c["pads"]]}
                for ref, c in readback["pads"].items()}
        if revision:
            assembly = _step(run, "native_assembly")["output"]
            for ref, part in assembly["connectors"].items():
                pads[ref]["mountLayer"] = part["layer"]
        rp = {} if local else _load(run / "routing_plan.json") or {}
        rin = {"pours": rp.get("pours", {}).get("pours", []), "pourNet": rp.get("groundNet"),
               "diameterMil": rp.get("groundVias", {}).get("diameterMil")}
        tds = rp.get("teardrops", [])
    else:
        # 旧建板记录的焊盘和走线可能不在同一坐标系，按端点与焊盘中心的共同偏移还原。
        centers = [(q["x"], q["y"]) for c in pads.values() for q in c["pads"]]
        votes = Counter()
        for l in lines[:400]:
            for x, y in ((l["x0"], l["y0"]), (l["x1"], l["y1"])):
                for cx, cy in centers:
                    dx, dy = round(x - cx, 1), round(y - cy, 1)
                    if abs(dx) < 4000 and abs(dy) < 4000:
                        votes[(dx, dy)] += 1
        if votes:
            (bx, by), n = votes.most_common(1)[0]
            if n >= 3:
                ox, oy = bx, by
        tds = [{**t, "poly": [[x - ox, y - oy] for x, y in t["poly"]]} for t in (rin.get("teardrops") or [])]
    if not pads or not board:
        return None
    sh = lambda x, y: (x - ox, y - oy)
    lines = [{**l, "x0": sh(l["x0"], l["y0"])[0], "y0": sh(l["x0"], l["y0"])[1], "x1": sh(l["x1"], l["y1"])[0], "y1": sh(l["x1"], l["y1"])[1]}
             for l in lines]
    vias = [{**v, "x": v["x"] - ox, "y": v["y"] - oy} for v in vias]
    pours = [{**q, "rect": [q["rect"][0] - ox, q["rect"][1] - oy, q["rect"][2] - ox, q["rect"][3] - oy]} for q in (rin.get("pours") or [])]
    st = {} if local else (_step(run, "pcb_stitch") or {}).get("output") or {}
    gnd = rin.get("pourNet") or "GND"
    d = rin.get("diameterMil") or 23.62
    for key in ("stitch", "islandVias", "thermal"):
        for v in st.get(key) or []:
            vias.append({"net": gnd, "x": v["x"], "y": v["y"], "d": d})
    slots = ((_step(run, "fp_slots") or {}).get("output") or {}).get("slots") or []
    shapes = {(ref, str(q["num"])): q["shape"] for ref, c in pads.items() for q in c["pads"] if q.get("shape")}
    for ref, f in (((_step(run, "pcb_prepare") or {}).get("output") or {}).get("footprints") or {}).items():
        for q in f.get("pads") or []:
            shapes[(ref, str(q.get("num")))] = q.get("shape")
    return {"board": board, "pads": pads, "lines": lines, "vias": vias, "pours": pours, "teardrops": tds,
            "slots": slots, "shapes": shapes, "pourNet": gnd, "fills": fills, "origin": (ox, oy)}


def _f(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def _pad_shape(q: dict, shape: str | None, grow: float = 0.0, fill: str = "") -> str:
    w, h = q["w"] + 2 * grow, q["h"] + 2 * grow
    rot = q.get("rot") or 0
    s = (shape or "RECT").upper()
    if s in ("ELLIPSE", "CIRCLE", "ROUND") and abs(w - h) < 0.5:
        return f'<circle cx="{_f(q["x"])}" cy="{_f(q["y"])}" r="{_f(w / 2)}"{fill}/>'
    rx = min(w, h) / 2 if s in ("OVAL", "ELLIPSE", "ROUND", "OBLONG") else min(2.5 + grow, min(w, h) / 2)
    return (f'<rect x="{_f(q["x"] - w / 2)}" y="{_f(q["y"] - h / 2)}" width="{_f(w)}" height="{_f(h)}" rx="{_f(rx)}"'
            f' transform="rotate({_f(rot)} {_f(q["x"])} {_f(q["y"])})"{fill}/>')


def _layer_objects(g: dict, layer: int):
    pads = [(ref, q) for ref, c in g["pads"].items() for q in c["pads"] if q.get("tht") or (q.get("layer", 1) == layer)]
    lines = [l for l in g["lines"] if (l.get("layer") or 1) == layer]
    tds = [t for t in g["teardrops"] if (t.get("layer") or 1) == layer]
    return pads, lines, tds


def _fill_paths(g: dict, layer: int) -> list[str]:
    """用奇偶填充保留实铺孔洞，热焊盘辐条按原宽度描线。"""
    from .design.physical_zones import pour_paths

    ox, oy = g["origin"]
    paths = []
    for item in g["fills"]:
        if item["layer"] != layer:
            continue
        rings = pour_paths(item["polygon"])
        parts = ["M" + " ".join(f"{_f(x-ox)},{_f(y-oy)}" for x, y in ring) for ring in rings]
        color = COLORS["mask_cu"]
        if item["fill"] is False:
            width = _f(item["lineWidth"] * 10)
            paths.append(f'<path d="{"".join(parts)}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>')
        else:
            paths.append(f'<path d="{"Z".join(parts)}Z" fill="{color}" fill-rule="evenodd"/>')
    return paths


def render_svg(g: dict, layer: int = 1, labels: bool = True) -> str:
    """一层的实物风格视图。layer 1 顶层（带丝印），2 底层（从顶面透视看，不镜像）。"""
    W, H = g["board"]
    m = 40.0
    pads, lines, tds = _layer_objects(g, layer)
    pours = sorted([q for q in g["pours"] if q.get("layer") == layer], key=lambda q: -(q.get("priority") or 0))
    defs = ['<linearGradient id="gold" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f3d98b"/>'
            '<stop offset=".55" stop-color="#d6ab4a"/><stop offset="1" stop-color="#b88a2e"/></linearGradient>',
            f'<clipPath id="bd{layer}"><rect x="0" y="0" width="{_f(W)}" height="{_f(H)}" rx="8"/></clipPath>']
    body = _fill_paths(g, layer)
    # 覆铜：区域减去（其他网络铜外扩间距）与（优先级更高的其他网络区域）
    for i, q in enumerate(pours):
        x0, y0, x1, y1 = q["rect"]
        x0, y0, x1, y1 = max(x0, EDGE_CLEAR), max(y0, EDGE_CLEAR), min(x1, W - EDGE_CLEAR), min(y1, H - EDGE_CLEAR)
        net = q.get("net")
        cut = []
        for ref, p in pads:
            if p.get("net") != net:
                cut.append(_pad_shape(p, g["shapes"].get((ref, str(p.get("num")))), POUR_CLEAR))
        for l in lines:
            if l.get("net") != net:
                cut.append(f'<line x1="{_f(l["x0"])}" y1="{_f(l["y0"])}" x2="{_f(l["x1"])}" y2="{_f(l["y1"])}" stroke-width="{_f((l.get("width") or 8) + 2 * POUR_CLEAR)}"/>')
        for t in tds:
            if t.get("net") != net:
                cut.append(f'<polygon points="{" ".join(f"{_f(x)},{_f(y)}" for x, y in t["poly"])}" stroke-width="{_f(2 * POUR_CLEAR)}"/>')
        for v in g["vias"]:
            if v.get("net") != net:
                cut.append(f'<circle cx="{_f(v["x"])}" cy="{_f(v["y"])}" r="{_f((v.get("d") or 23.6) / 2 + POUR_CLEAR)}"/>')
        for s in g["slots"]:
            if s.get("kind") == "circle":
                cut.append(f'<circle cx="{_f(s["c"][0])}" cy="{_f(s["c"][1])}" r="{_f(s["r"] + POUR_CLEAR)}"/>')
        for o in pours[i + 1:]:          # 优先级更高的其他网络区域
            if o.get("net") != net:
                a0, b0, a1, b1 = o["rect"]
                cut.append(f'<rect x="{_f(a0 - POUR_CLEAR)}" y="{_f(b0 - POUR_CLEAR)}" width="{_f(a1 - a0 + 2 * POUR_CLEAR)}" height="{_f(b1 - b0 + 2 * POUR_CLEAR)}"/>')
        defs.append(f'<mask id="pm{layer}_{i}" maskUnits="userSpaceOnUse" x="-50" y="-50" width="{_f(W + 100)}" height="{_f(H + 100)}">'
                    f'<rect x="-50" y="-50" width="{_f(W + 100)}" height="{_f(H + 100)}" fill="#fff"/>'
                    f'<g fill="#000" stroke="#000" stroke-linecap="round" stroke-linejoin="round">{"".join(cut)}</g></mask>')
        body.append(f'<rect x="{_f(x0)}" y="{_f(y0)}" width="{_f(max(x1 - x0, 0))}" height="{_f(max(y1 - y0, 0))}" rx="4" '
                    f'fill="{COLORS["mask_cu"]}" mask="url(#pm{layer}_{i})"/>')
    # 走线、泪滴（油下）
    body.append(f'<g stroke="{COLORS["track"]}" stroke-linecap="round" stroke-linejoin="round" fill="none">'
                + "".join(f'<line x1="{_f(l["x0"])}" y1="{_f(l["y0"])}" x2="{_f(l["x1"])}" y2="{_f(l["y1"])}" stroke-width="{_f(l.get("width") or 8)}"/>'
                          for l in lines) + "</g>")
    if tds:
        body.append(f'<g fill="{COLORS["track"]}">' + "".join(f'<polygon points="{" ".join(f"{_f(x)},{_f(y)}" for x, y in t["poly"])}"/>' for t in tds) + "</g>")
    # 过孔（盖油）
    body.append('<g>' + "".join(f'<circle cx="{_f(v["x"])}" cy="{_f(v["y"])}" r="{_f((v.get("d") or 23.6) / 2)}" fill="{COLORS["track"]}"/>'
                                f'<circle cx="{_f(v["x"])}" cy="{_f(v["y"])}" r="{_f((v.get("d") or 23.6) / 4)}" fill="{COLORS["hole"]}"/>'
                                for v in g["vias"]) + "</g>")
    # 焊盘（沉金，露铜）
    body.append(f'<g fill="{COLORS["pad"]}">' + "".join(_pad_shape(p, g["shapes"].get((ref, str(p.get("num"))))) for ref, p in pads) + "</g>")
    holes = [p for _, p in pads if p.get("tht")]
    if holes:
        body.append(f'<g fill="{COLORS["hole"]}">' + "".join(f'<circle cx="{_f(p["x"])}" cy="{_f(p["y"])}" r="{_f(min(p["w"], p["h"]) * 0.28)}"/>' for p in holes) + "</g>")
    if g["slots"]:
        body.append(f'<g fill="{COLORS["hole"]}">' + "".join(f'<circle cx="{_f(s["c"][0])}" cy="{_f(s["c"][1])}" r="{_f(s["r"])}"/>'
                                                       for s in g["slots"] if s.get("kind") == "circle") + "</g>")
    # 丝印：器件外框（焊盘外接框外扩）与位号；文字不随坐标翻转，单独放
    silk, texts = [], []
    if labels:
        fs = max(min(W, H) * 0.03, 22)
        boxes = {}
        for ref, c in sorted(g["pads"].items()):
            # 插件的通孔在两面都有铜，器件外框和位号只标在装配面。
            side = 2 if c.get("mountLayer") == 2 else 1
            if side != layer:
                continue
            ps = [q for q in c["pads"] if q.get("tht") or q.get("layer", 1) == layer]
            if not ps:
                continue
            xs = [q["x"] + s * (q["w"] if round((q.get("rot") or 0) / 90) % 2 == 0 else q["h"]) / 2 for q in ps for s in (-1, 1)]
            ys = [q["y"] + s * (q["h"] if round((q.get("rot") or 0) / 90) % 2 == 0 else q["w"]) / 2 for q in ps for s in (-1, 1)]
            boxes[ref] = (min(xs) - 10, min(ys) - 10, max(xs) + 10, max(ys) + 10)
            b = boxes[ref]
            silk.append(f'<rect x="{_f(b[0])}" y="{_f(b[1])}" width="{_f(b[2] - b[0])}" height="{_f(b[3] - b[1])}" rx="3"/>')
        hit = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
        placed = []
        for ref, b in sorted(boxes.items(), key=lambda kv: -((kv[1][2] - kv[1][0]) * (kv[1][3] - kv[1][1]))):   # 大器件先放
            tw, th, gap = len(ref) * fs * 0.62, fs * 0.8, 6
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            cands = [(cx, b[3] + gap + th / 2), (cx, b[1] - gap - th / 2), (b[2] + gap + tw / 2, cy), (b[0] - gap - tw / 2, cy)]
            best = None
            for x, y in cands:                      # 上、下、右、左：不压别的器件外框、不压已放的位号、不出板
                r = (x - tw / 2, y - th / 2, x + tw / 2, y + th / 2)
                if r[0] < 4 or r[1] < 4 or r[2] > W - 4 or r[3] > H - 4:
                    continue
                if any(hit(r, o) for k, o in boxes.items() if k != ref) or any(hit(r, o) for o in placed):
                    continue
                best = (x, y, r)
                break
            if best is None:
                continue                            # 放不下就不印（实物上小器件常不印位号）
            x, y, r = best
            placed.append(r)
            texts.append(f'<text x="{_f(x)}" y="{_f(H - y + th * 0.36)}">{ref}</text>')
    flip = f'translate(0 {_f(H)}) scale(1 -1)'
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{_f(-m)} {_f(-m)} {_f(W + 2 * m)} {_f(H + 2 * m)}" '
           f'role="img" aria-label="PCB {"顶层" if layer == 1 else "底层"}">',
           f'<defs>{"".join(defs)}</defs>',
           f'<rect x="-6" y="-6" width="{_f(W + 12)}" height="{_f(H + 12)}" rx="12" fill="{COLORS["edge"]}"/>',
           f'<g transform="{flip}"><g clip-path="url(#bd{layer})">',
           f'<rect x="0" y="0" width="{_f(W)}" height="{_f(H)}" fill="{COLORS["mask"]}"/>',
           *body,
           (f'<g fill="none" stroke="{COLORS["silk"]}" stroke-width="5" opacity=".9">{"".join(silk)}</g>' if silk else ""),
           '</g></g>',
           (f'<g fill="{COLORS["silk"]}" font-family="-apple-system,Helvetica,Arial,sans-serif" font-weight="600" font-size="{_f(max(min(W, H) * 0.03, 22))}" '
            f'text-anchor="middle">{"".join(texts)}</g>' if texts else ""),
           '</svg>']
    return "".join(out)


def render_trace_svg(g: dict, layer: int) -> str:
    """把实际线段按中心线画出，以便放大查看短倒角和端点。"""
    width, height = g["board"]
    pads, lines, _ = _layer_objects(g, layer)
    pad_shapes = "".join(_pad_shape(pad, g["shapes"].get((ref, str(pad["num"])))) for ref, pad in pads)
    vias = "".join(f'<circle cx="{via["x"]:.3f}" cy="{via["y"]:.3f}" r="{(via.get("d") or 23.6) / 2:.3f}"/>'
                   for via in g["vias"])
    tracks = "".join(f'<line x1="{line["x0"]:.3f}" y1="{line["y0"]:.3f}" '
                     f'x2="{line["x1"]:.3f}" y2="{line["y1"]:.3f}"/>' for line in lines)
    side = "顶层" if layer == 1 else "底层"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-20 -20 {width + 40:g} {height + 40:g}" '
            f'role="img" aria-label="PCB {side}走线中心线">'
            '<style>line{vector-effect:non-scaling-stroke}</style>'
            f'<rect width="{width:g}" height="{height:g}" fill="#102820" stroke="#6a877a" stroke-width="2"/>'
            f'<g transform="translate(0 {height:g}) scale(1 -1)">'
            f'<g fill="#294b3d" stroke="#8aa99b" stroke-width="1.5">{pad_shapes}{vias}</g>'
            f'<g stroke="#f8daa0" stroke-width="1.2" stroke-linecap="round">{tracks}</g>'
            '</g></svg>')


def write_board_svgs(run: Path, out_dir: Path) -> list[str]:
    """写顶底层示意图及中心线视图，返回生成的文件名。"""
    g = load_geometry(Path(run))
    if not g:
        return []
    out_dir = Path(out_dir)
    views = {"board_top.svg": render_svg(g, 1), "board_bottom.svg": render_svg(g, 2),
             "traces_top.svg": render_trace_svg(g, 1), "traces_bottom.svg": render_trace_svg(g, 2)}
    for name, svg in views.items():
        (out_dir / name).write_text(svg, encoding="utf-8")
    return list(views)
