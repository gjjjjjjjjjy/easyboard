"""实物板的丝印位号：每个器件的位号放在它自己旁边，读得清、不被遮挡、不上焊盘。单位 mil，板框坐标。

规则（固定脚本，与调用的模型无关；字高、线宽、焊盘到丝印的距离取嘉立创工艺表 data/fab_jlc.json）：
  SK1 候选位置：器件外框（焊盘外接框外扩 COURTYARD）的上方、下方（居中 / 靠左 / 靠右）、右侧、左侧（居中 / 靠上 / 靠下），
     先试水平书写，再试左右两侧竖排（旋转 90°）；按顺序取第一个可行的；大器件先放（小器件旁边空位多）。
  SK2 避开过孔：过孔是否盖油由设计规则和下单选项决定，程序没有读到确认之前，一律当作可能开窗、不压（宁可隐藏位号，
     也不让字被开窗切断）。plan_designators(tented_vias=True) 只在确认过孔盖油时用：先避开，放不下再压盖油过孔。
  SK2b 字高取工艺最小字高（1.0 mm），线宽取工艺最小线宽（0.15 mm）；文字框宽按「字数 × 字高 × CHAR_W」估算（偏保守）。
  SK3 文字框（外扩半个线宽）离任何焊盘、过孔外缘 ≥ 工艺 padToSilk（0.15 mm）；不进别的器件外框（贴片后会被盖住）；
     离板边 ≥ EDGE；位号之间 ≥ GAP。
  SK5 归属清楚：位号到自己焊盘的距离要比到任何别的器件焊盘近至少 AMBIG（QFP 外框的角上离自己的焊盘远、离旁边的电容近，
     会被读成别人的位号——2026-12-07 stm32-min 的 U1、stm32-ldo 的 U2）；同样可行的位置里取离自己焊盘最近的。
  SK4 外面都放不下时，器件焊盘之间的本体区域放得下（如 SOP / QFP 两排引脚之间）就放在本体上（裸板可读，贴片后被盖住）；
     仍放不下就隐藏该位号并列出（装配以坐标文件为准），不压焊盘、不缩字。
"""
from __future__ import annotations

MM = 1 / 0.0254
CHAR_W = 0.75            # 字宽 / 字高（编辑器默认笔画字体，偏保守）
EDGE = 0.3 * MM          # 文字框到板边
GAP = 0.2 * MM           # 位号之间
SIDE_GAP = 0.15 * MM     # 文字框到自己器件外框
AMBIG = 0.2 * MM         # SK5：位号到自己焊盘要比到别的器件焊盘近至少这么多，否则归属看不清


def _fab() -> dict:
    from ..fab import profile
    return profile(2)["common"]["fab"]["silkscreen"]


def _pad_box(p: dict) -> tuple[float, float, float, float]:
    w, h = (p["w"], p["h"]) if round((p.get("rot") or 0) / 90) % 2 == 0 else (p["h"], p["w"])
    return (p["x"] - w / 2, p["y"] - h / 2, p["x"] + w / 2, p["y"] + h / 2)


def _gap(a, b) -> float:
    import math
    dx, dy = max(a[0] - b[2], b[0] - a[2], 0.0), max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def _hit(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def text_box(ref: str, x: float, y: float, height: float, line: float, rotation: int = 0) -> tuple[float, float, float, float]:
    w = len(ref) * height * CHAR_W + line
    h = height + line
    if rotation % 180:
        w, h = h, w
    return (x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def plan_designators(pads: dict, vias: list[dict], board_mil: tuple[float, float], fab: dict | None = None,
                     tented_vias: bool = False) -> dict:
    """pads：位号 → {pads: [{x, y, w, h, rot, layer, tht}]}；vias：[{x, y, d}]。
    返回 {items: [{ref, x, y, rotation, fontSize, lineWidth, visible, where}], hidden: [位号], rules: {...}}。"""
    from .pcb_place import COURTYARD
    fab = fab or _fab()
    height = fab["minTextHeight"] * MM
    line = fab["minLineWidth"] * MM
    pad_clear = fab["padToSilk"] * MM
    W, H = board_mil
    pad_boxes = [_pad_box(q) for c in pads.values() for q in c["pads"]]
    via_boxes = [(v["x"] - (v.get("d") or 23.6) / 2, v["y"] - (v.get("d") or 23.6) / 2,
                  v["x"] + (v.get("d") or 23.6) / 2, v["y"] + (v.get("d") or 23.6) / 2) for v in vias]
    court = {}
    for ref, c in pads.items():
        top = [q for q in c["pads"] if q.get("tht") or (q.get("layer") or 1) == 1]
        if not top:
            continue                                   # 只在底层的器件：丝印在底层，本规则不处理
        bs = [_pad_box(q) for q in top]
        court[ref] = (min(b[0] for b in bs) - COURTYARD, min(b[1] for b in bs) - COURTYARD,
                      max(b[2] for b in bs) + COURTYARD, max(b[3] for b in bs) + COURTYARD)
    own_pads = {ref: [_pad_box(q) for q in c["pads"]] for ref, c in pads.items()}
    placed: list[tuple] = []
    items, hidden = [], []

    def clear_owner(ref: str, box: tuple) -> float | None:
        """SK5：返回到自己焊盘的距离；离别的器件焊盘不比离自己的远 AMBIG 以上时返回 None。"""
        mine = min(_gap(box, b) for b in own_pads[ref])
        other = min((_gap(box, b) for r, bs in own_pads.items() if r != ref for b in bs), default=float("inf"))
        return mine if mine + AMBIG <= other else None

    def ok(ref: str, box: tuple, avoid_vias: bool = True) -> bool:
        if box[0] < EDGE or box[1] < EDGE or box[2] > W - EDGE or box[3] > H - EDGE:
            return False
        if any(_gap(box, c) < pad_clear for c in pad_boxes):
            return False
        if avoid_vias and any(_gap(box, c) < pad_clear for c in via_boxes):
            return False
        if any(_hit(box, c) for k, c in court.items() if k != ref):      # 别的器件外框：贴片后会被盖住
            return False
        return all(_gap(box, p) >= GAP for p in placed)

    for ref, cb in sorted(court.items(), key=lambda kv: -((kv[1][2] - kv[1][0]) * (kv[1][3] - kv[1][1]))):
        tw, th = len(ref) * height * CHAR_W + line, height + line
        cx, cy = (cb[0] + cb[2]) / 2, (cb[1] + cb[3]) / 2
        cands = []
        for side, yy in (("上", cb[3] + SIDE_GAP + th / 2), ("下", cb[1] - SIDE_GAP - th / 2)):
            cands += [(side, xx, yy, 0) for xx in (cx, cb[0] + tw / 2, cb[2] - tw / 2)]
        for side, xx in (("右", cb[2] + SIDE_GAP + tw / 2), ("左", cb[0] - SIDE_GAP - tw / 2)):
            cands += [(side, xx, yy, 0) for yy in (cy, cb[3] - th / 2, cb[1] + th / 2)]
        for side, xx in (("右（竖排）", cb[2] + SIDE_GAP + th / 2), ("左（竖排）", cb[0] - SIDE_GAP - th / 2)):
            cands += [(side, xx, yy, 90) for yy in (cy, cb[3] - tw / 2, cb[1] + tw / 2)]
        best = None
        for avoid_vias in ((True, False) if tented_vias else (True,)):
            good = []
            for i, (where, x, y, rot) in enumerate(cands):
                box = text_box(ref, x, y, height, line, rot)
                if ok(ref, box, avoid_vias):
                    d = clear_owner(ref, box)
                    if d is not None:
                        good.append((d, i, where, x, y, rot, box))
            if good:
                d, _, where, x, y, rot, box = min(good)          # 离自己焊盘最近的（同距离按候选顺序）
                best = (where + ("" if avoid_vias else "，压盖油过孔"), x, y, rot, box)
                break
        if best is None:                                   # S4 本体上
            box = text_box(ref, cx, cy, height, line)
            own = court[ref]
            if box[0] >= own[0] and box[1] >= own[1] and box[2] <= own[2] and box[3] <= own[3] and ok(ref, box, False) \
                    and clear_owner(ref, box) is not None:
                best = ("本体上", cx, cy, 0, box)
        if best is None:
            hidden.append(ref)
            items.append({"ref": ref, "x": round(cx, 2), "y": round(cy, 2), "rotation": 0, "fontSize": round(height, 2),
                          "lineWidth": round(line, 2), "visible": False, "where": "隐藏"})
            continue
        where, x, y, rot, box = best
        placed.append(box)
        items.append({"ref": ref, "x": round(x, 2), "y": round(y, 2), "rotation": rot, "fontSize": round(height, 2),
                      "lineWidth": round(line, 2), "visible": True, "where": where})
    return {"items": items, "hidden": hidden,
            "rules": {"textHeightMm": fab["minTextHeight"], "lineWidthMm": fab["minLineWidth"], "padToSilkMm": fab["padToSilk"]}}


def check_designators(items: list[dict], pads: dict, vias: list[dict], board_mil: tuple[float, float], fab: dict | None = None) -> list[str]:
    """按读回的位号位置核对 SK3：压焊盘 / 过孔、出板框、互相重叠。返回问题列表（空 = 通过）。"""
    fab = fab or _fab()
    pad_clear = fab["padToSilk"] * MM
    W, H = board_mil
    copper = [(f"{r}.{q.get('num', '')}", _pad_box(q)) for r, c in pads.items() for q in c["pads"]]   # 只核对焊盘：盖油过孔允许压
    out, boxes = [], []
    for it in items:
        if not it.get("visible", True):
            continue
        box = text_box(it["ref"], it["x"], it["y"], it["fontSize"], it["lineWidth"], it.get("rotation", 0))
        if box[0] < 0 or box[1] < 0 or box[2] > W or box[3] > H:
            out.append(f"{it['ref']} 位号出板框")
        near = [n for n, c in copper if _gap(box, c) < pad_clear - 0.5]
        if near:
            out.append(f"{it['ref']} 位号离 {near[0]} 不足 {fab['padToSilk']} mm")
        for r, b in boxes:
            if _hit(box, b):
                out.append(f"{it['ref']} 与 {r} 位号重叠")
        boxes.append((it["ref"], box))
    return out
