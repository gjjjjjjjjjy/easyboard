"""PCB 布局预览：PNG（给有视觉能力的模型直接看图）与文字示意图（给纯文本模型）。

数据来自编辑器读回的焊盘绝对坐标（mil），与实际工程一致。PNG 需要 matplotlib，缺失时只生成文字版。
"""
from __future__ import annotations

from pathlib import Path

from .ascii_view import Canvas
from .sch_layout import is_ground, is_power

MM = 0.0254


def render_png(pads: dict, board_mil: tuple[float, float], check: dict, path: Path, title: str = "") -> Path | None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle
    except ImportError:
        return None
    w, h = board_mil[0] * MM, board_mil[1] * MM
    fig, ax = plt.subplots(figsize=(10, 10 * h / w + 0.8), dpi=150)
    ax.add_patch(Rectangle((0, 0), w, h, fill=False, lw=2, ec="#b8860b"))
    for net, edges in check.get("ratsEdges", {}).items():
        for (x0, y0), (x1, y1) in edges:
            ax.plot([x0 * MM, x1 * MM], [y0 * MM, y1 * MM], lw=0.6, color="#999999", zorder=1)
    assembly = check.get("assembly", {})
    conflict = {row[key] for row in assembly.get("clearance", []) for key in ("a","b")}
    for ref, b in assembly.get("envelopesMil", {}).items():
        color = "#c82822" if ref in conflict else "#168876"
        ax.add_patch(Rectangle((b[0]*MM,b[1]*MM),(b[2]-b[0])*MM,(b[3]-b[1])*MM,
                               lw=1, ec=color, fc=color+"18"))
    for ref, c in pads.items():
        b = check["rects"][ref]
        ax.add_patch(Rectangle((b[0] * MM, b[1] * MM), (b[2] - b[0]) * MM, (b[3] - b[1]) * MM, fill=False, lw=0.8, ls="--", ec="#555555"))
        ax.text(b[0] * MM, b[3] * MM + 0.3, ref, fontsize=8, color="#222222")
        for p in c["pads"]:
            pw, ph = (p["w"], p["h"]) if round((p.get("rot") or 0) / 90) % 2 == 0 else (p["h"], p["w"])
            color = "#d62728" if is_power(p["net"]) else "#222222" if is_ground(p["net"]) else "#1f77b4" if p["net"] else "#cccccc"
            ax.add_patch(Rectangle(((p["x"] - pw / 2) * MM, (p["y"] - ph / 2) * MM), pw * MM, ph * MM, color=color, zorder=2))
    bad = [r["id"] + " " + r["rule"] for r in check["rules"] if not r["ok"]]
    ax.set_title(f"{title}  ratsnest {check['ratsnestMm']} mm  " + ("all rules pass" if not bad else f"{len(bad)} rule(s) fail"), fontsize=10)
    ax.set_xlim(-1, w + 1)
    ax.set_ylim(-1, h + 1)
    ax.set_aspect("equal")
    ax.set_xlabel("mm  (red: power pad, black: ground pad, blue: signal pad, grey line: ratsnest)")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def render_text(pads: dict, board_mil: tuple[float, float], check: dict, plan: dict | None = None) -> str:
    w, h = board_mil[0] * MM, board_mil[1] * MM
    cv = Canvas(0, 0, w, h, 1, 2)
    cv.rect(0, 0, w, h, "=", "‖", "#")
    for ref, b in check["rects"].items():
        cv.rect(b[0] * MM, b[1] * MM, b[2] * MM, b[3] * MM)
        cv.text(b[0] * MM + 0.5, (b[1] + b[3]) / 2 * MM, ref)
    rule_of = {p["ref"]: p.get("rule", "") for p in (plan or {}).get("placements", [])}
    lines = [f"PCB 布局示意（板框 {w:.0f}×{h:.0f} mm；1 字符≈1 mm，1 行≈2 mm，原点在左下，上方为 +Y）", "```", cv.render(), "```", "",
             "| 器件 | 中心 (mm) | 旋转 | 排布依据 |", "| --- | --- | --- | --- |"]
    for ref, c in sorted(pads.items()):
        lines.append(f"| {ref} | ({c['x'] * MM:.1f}, {c['y'] * MM:.1f}) | {c.get('rotation', 0)}° | {rule_of.get(ref, '')} |")
    lines += ["", "| 规则 | 内容 | 结果 | 数值 |", "| --- | --- | --- | --- |"]
    for r in check["rules"]:
        lines.append(f"| {r['id']} | {r['rule']} | {'通过' if r['ok'] else '不通过'} | {r['detail']} |")
    lines.append(f"\n飞线总长（各网络最小生成树）：{check['ratsnestMm']} mm")
    return "\n".join(lines) + "\n"


LAYER_COLOR = {1: "#d62728", 2: "#1f77b4"}
# 内层（EDA 层 ID 15 起，顶到底依次 L2、L3…）：避开顶层红、底层蓝、过孔绿和焊盘灰
INNER_COLORS = ("#ff7f0e", "#9467bd", "#8c564b", "#e377c2", "#17becf", "#bcbd22")


def layer_color(layer: int) -> str:
    if layer in LAYER_COLOR:
        return LAYER_COLOR[layer]
    if 15 <= layer < 15 + len(INNER_COLORS):
        return INNER_COLORS[layer - 15]
    return "#888888"


def copper_stack(copper, routed: dict, pours: list[dict], fills: list | None) -> tuple:
    """顶到底的铜层 ID。没给 copper 时按图里出现的内层推断（只缺没走线、没铺铜的内层时编号会偏，调用方尽量传 copper）。"""
    if copper:
        return tuple(copper)
    seen = {l["layer"] for l in routed.get("lines", [])} | {q["layer"] for q in pours} | {ly for ly, _ in fills or []}
    return (1, *sorted(x for x in seen if x >= 15), 2)


def layer_label(layer: int, copper: tuple) -> str:
    n = copper.index(layer) + 1 if layer in copper else None
    side = " top" if layer == 1 else " bottom" if layer == 2 else ""
    return f"L{n}{side}" if n else f"layer {layer}"


def render_routed_png(pads: dict, board_mil: tuple[float, float], routed: dict, pours: list[dict], path: Path,
                      title: str = "", direct: list[dict] | None = None, origin: tuple[float, float] = (0, 0),
                      fills: list | None = None, copper: tuple | list | None = None) -> Path | None:
    """布线后的预览：顶层红、底层蓝，内层按层各一种颜色（图例标 L2、L3…），过孔为圆，覆铜区域为虚线框，直连线段加粗描边。
    坐标为编辑器坐标，origin 为板框左下角。copper 为顶到底的铜层 ID（design/stackup.COPPER_LAYERS），多层板用来给内层编号。
    叠放次序按物理层序：底层在最下，内层由深到浅，顶层在最上。"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.lines import Line2D
        from matplotlib.patches import Circle, Rectangle
    except ImportError:
        return None
    ox, oy = origin
    X = lambda v: (v - ox) * MM
    Y = lambda v: (v - oy) * MM
    stack = copper_stack(copper, routed, pours, fills)
    depth = lambda layer: stack.index(layer) if layer in stack else len(stack)
    inner = lambda layer: layer not in (1, 2)
    zorder = lambda layer: 3 if layer == 1 else 2.5 - depth(layer) * 0.01
    w, h = board_mil[0] * MM, board_mil[1] * MM
    fig, ax = plt.subplots(figsize=(10, 10 * h / w + 0.8), dpi=150)
    ax.add_patch(Rectangle((0, 0), w, h, fill=False, lw=2, ec="#b8860b"))
    for q in pours:
        x0, y0, x1, y1 = q["rect"]
        color = layer_color(q["layer"])
        if not inner(q["layer"]):   # 内层多是整板地平面，再叠一层底色会把板面染花，只画虚线框
            ax.add_patch(Rectangle((X(x0), Y(y0)), (x1 - x0) * MM, (y1 - y0) * MM, fill=True, alpha=0.06, color=color, lw=0))
        ax.add_patch(Rectangle((X(x0), Y(y0)), (x1 - x0) * MM, (y1 - y0) * MM, fill=False, ls=":", lw=0.8, ec=color))
        # 顶层标在左上，底层标在左下，内层按层序接在顶层标签下面，避免重叠
        ty = Y(y1) - 0.6 if q["layer"] == 1 else Y(y0) + 0.3 if q["layer"] == 2 else Y(y1) - 0.6 - 0.8 * depth(q["layer"])
        name = f"L{q['layer']}" if len(stack) <= 2 else layer_label(q["layer"], stack).split()[0]
        ax.text(X(x0) + 0.2, ty, f"{q['net']}/{name}", fontsize=7, color=color)
    for layer, rings in fills or []:  # 实际铺出的铜皮：外框实线、孔虚线（内层平面只画外框，过孔避让孔太多）
        for k, ring in enumerate(rings):
            if k and inner(layer):
                break
            xs = [X(p[0]) for p in ring] + [X(ring[0][0])]
            ys = [Y(p[1]) for p in ring] + [Y(ring[0][1])]
            ax.plot(xs, ys, lw=0.4, ls="-" if k == 0 else ":", color=layer_color(layer), alpha=0.5, zorder=1.5)
    for ref, c in pads.items():
        for p in c["pads"]:
            pw, ph = (p["w"], p["h"]) if round((p.get("rot") or 0) / 90) % 2 == 0 else (p["h"], p["w"])
            ax.add_patch(Rectangle((X(p["x"] - pw / 2), Y(p["y"] - ph / 2)), pw * MM, ph * MM, color="#b0b0b0", zorder=2))
        xs = [p["x"] for p in c["pads"]]
        ys = [p["y"] for p in c["pads"]]
        ax.text(X(min(xs)), Y(max(ys)) + 0.5, ref, fontsize=7, color="#222222", zorder=5)
    lines = routed.get("lines", [])
    for l in sorted(lines, key=lambda l: -depth(l["layer"])):
        ax.plot([X(l["x0"]), X(l["x1"])], [Y(l["y0"]), Y(l["y1"])], lw=max(0.6, l["width"] * MM * 72 / 25.4 * 0.9),
                color=layer_color(l["layer"]), alpha=0.85, solid_capstyle="round", zorder=zorder(l["layer"]))
    for t in direct or []:
        pts = t["points"]
        ax.plot([X(p[0]) for p in pts], [Y(p[1]) for p in pts], lw=0.5, color="#000000", ls="--", zorder=4)
    for v in routed.get("vias", []):
        ax.add_patch(Circle((X(v["x"]), Y(v["y"])), (v.get("d") or 23.6) / 2 * MM, color="#2ca02c", zorder=4))
    ax.set_title(title, fontsize=10)
    ax.set_xlim(-1, w + 1)
    ax.set_ylim(-1, h + 1)
    ax.set_aspect("equal")
    if len(stack) <= 2:
        ax.set_xlabel("mm  (red: top track, blue: bottom track, green: via, dashed black: fixed direct route, dotted box: pour)")
        fig.tight_layout()
        fig.savefig(path)
    else:
        # 多层板：每层一种颜色，图例按顶到底列出全部铜层；没有走线的层标「plane / no track」
        used = {l["layer"] for l in lines}
        planes = {q["layer"] for q in pours}
        handles = []
        for layer in stack:
            note = "" if layer in used else " (plane)" if layer in planes else " (no track)"
            handles.append(Line2D([], [], color=layer_color(layer), lw=2.5, label=layer_label(layer, stack) + note))
        handles += [Line2D([], [], color="#2ca02c", marker="o", ls="", label="via"),
                    Line2D([], [], color="#000000", ls="--", lw=0.8, label="fixed direct route"),
                    Line2D([], [], color="#888888", ls=":", lw=0.8, label="pour outline")]
        ax.set_xlabel("mm  (track colour by copper layer, top to bottom)")
        ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.09), ncol=len(handles),
                  fontsize=7, frameon=False)
        fig.tight_layout()
        fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def routed_caption(layers: int) -> str:
    """布线图的中文图注（展示页、摘要用）：两层板沿用原说明，多层板写出各内层颜色。"""
    if layers <= 2:
        return "红：顶层，蓝：底层，绿：过孔；虚线为固定脚本直连"
    from .stackup import COPPER_LAYERS
    zh = {"#ff7f0e": "橙", "#9467bd": "紫", "#8c564b": "棕", "#e377c2": "粉", "#17becf": "青", "#bcbd22": "橄榄绿"}
    copper = COPPER_LAYERS.get(layers) or (1, *range(15, 13 + layers), 2)
    inner = "，".join(f"{zh.get(layer_color(x), '灰')}：L{i + 2}" for i, x in enumerate(copper[1:-1]))
    return f"红：顶层 L1，{inner}，蓝：底层 L{layers}，绿：过孔；虚线为固定脚本直连；内层地平面只画虚线框"
