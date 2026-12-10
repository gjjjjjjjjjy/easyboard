"""封装里的槽孔 / 定位孔（Slot Region）：读出几何、换算到板坐标，作为布线与打孔的障碍物。单位 mil。

背景（嘉立创 EDA 专业版 4.1.126 实测）：
  · 槽孔在封装源码里是一条 FILL，layerId = 12（多层），实心；USB-C 封装的定位柱孔就是这种（圆形，半径 11.811 mil）。
    它不是焊盘，读焊盘的接口（getAllPinsByPrimitiveId）读不到；封装内部的槽孔是嵌在封装里的子图元，全局 getAll() 也不一定读得到。
  · 编辑器布线引擎看不到它：实测 5V 走线直接压进定位孔（DRC「Slot Region」0 mil，要求 ≥ 11.8 mil）。
  · 所以由本程序读出：编辑器脚本 fp_slots 取每种封装的源码（lib_Footprint.getDocumentSource），
    交回层号 12 的 FILL 路径与封装内的焊盘坐标；这里用「封装焊盘坐标 ↔ 板上焊盘坐标」拟合每个元件的旋转（可含镜像）与平移，
    把槽孔换算到板坐标。拟合不依赖编辑器的旋转方向约定，任何封装、任何摆放都适用。
"""
from __future__ import annotations

import math

from .clearance import SLOT_CLEAR   # 铜到槽孔的间距（统一取自 clearance.py）


def parse_path(path: list) -> list[dict]:
    """FILL 的 path → 形状列表：{"kind": "circle", "c": (x, y), "r": r} 或 {"kind": "poly", "pts": [(x, y), ...]}。
    多边形段只取顶点（"L" 后的坐标对）；"ARC" 等曲线段按端点近似，外接框仍覆盖原形状的大部分。
    path 有两种写法（4.1.126 封装库里都有）：嵌套 [["CIRCLE", x, y, r], [...]]（多个形状），
    或不嵌套的单个形状 ["CIRCLE", x, y, r] / [x, y, "L", ...]（如滑动开关 MSK12C02 的两个定位孔）。"""
    out = []
    if path and not isinstance(path[0], list):
        path = [path]
    for item in path or []:
        if not isinstance(item, list) or not item:
            continue
        if item[0] == "CIRCLE" and len(item) >= 4:
            out.append({"kind": "circle", "c": (float(item[1]), float(item[2])), "r": float(item[3])})
            continue
        nums = [v for v in item if isinstance(v, (int, float))]
        pts = [(float(nums[i]), float(nums[i + 1])) for i in range(0, len(nums) - 1, 2)]
        if len(pts) >= 3:
            out.append({"kind": "poly", "pts": pts})
    return out


def fit(fp_pts: list[tuple], board_pts: list[tuple]) -> dict | None:
    """二维刚体拟合（旋转 + 平移，必要时含镜像）：board ≈ R · (mirror ∘ fp) + t。至少两对不重合的点。
    返回 {cos, sin, mirror, tx, ty, residual}（residual 为最大点误差，mil）。"""
    n = len(fp_pts)
    if n < 2 or n != len(board_pts):
        return None
    best = None
    for mirror in (False, True):
        a = [((-x if mirror else x), y) for x, y in fp_pts]
        ax, ay = sum(p[0] for p in a) / n, sum(p[1] for p in a) / n
        bx, by = sum(p[0] for p in board_pts) / n, sum(p[1] for p in board_pts) / n
        sxx = sum((p[0] - ax) * (q[0] - bx) + (p[1] - ay) * (q[1] - by) for p, q in zip(a, board_pts))
        sxy = sum((p[0] - ax) * (q[1] - by) - (p[1] - ay) * (q[0] - bx) for p, q in zip(a, board_pts))
        if abs(sxx) + abs(sxy) < 1e-9:
            continue
        ang = math.atan2(sxy, sxx)
        c, s = math.cos(ang), math.sin(ang)
        tx, ty = bx - (c * ax - s * ay), by - (s * ax + c * ay)
        res = max(math.hypot(c * p[0] - s * p[1] + tx - q[0], s * p[0] + c * p[1] + ty - q[1]) for p, q in zip(a, board_pts))
        cand = {"cos": c, "sin": s, "mirror": mirror, "tx": tx, "ty": ty, "residual": res}
        if best is None or res < best["residual"]:
            best = cand
    return best


def apply(t: dict, p: tuple) -> tuple:
    x, y = (-p[0] if t["mirror"] else p[0]), p[1]
    return (t["cos"] * x - t["sin"] * y + t["tx"], t["sin"] * x + t["cos"] * y + t["ty"])


def board_slots(pads: dict, data: dict, tol: float = 2.0) -> tuple[list[dict], list[str]]:
    """pads：位号 → {pads: [{num, x, y, ...}]}（板坐标，与布线同一坐标系）；
    data：fp_slots 的结果 {comps: {位号: 封装 uuid}, footprints: {uuid: {slots: [path, ...], pads: {num: [x, y]}}}}。
    返回（槽孔列表 [{ref, kind, c, r} / {ref, kind, pts}]，说明）。拟合误差大于 tol 时不换算，写进说明。"""
    out, notes = [], []
    for ref, uuid in sorted((data or {}).get("comps", {}).items()):
        fp = data["footprints"].get(uuid) or {}
        if not fp.get("slots") or ref not in pads:
            continue
        board = {str(q["num"]): (q["x"], q["y"]) for q in pads[ref]["pads"]}
        common = sorted(set(board) & set(fp.get("pads", {})))
        t = fit([tuple(fp["pads"][k]) for k in common], [board[k] for k in common])
        if not t or t["residual"] > tol:
            notes.append(f"{ref}：封装焊盘与板上焊盘对不上（{len(common)} 对，误差 {t['residual']:.1f} mil）" if t
                         else f"{ref}：可对应的焊盘不足两个，槽孔未换算")
            continue
        for path in fp["slots"]:
            for sh in parse_path(path):
                if sh["kind"] == "circle":
                    out.append({"ref": ref, "kind": "circle", "c": apply(t, sh["c"]), "r": sh["r"]})
                else:
                    out.append({"ref": ref, "kind": "poly", "pts": [apply(t, p) for p in sh["pts"]]})
    return out, notes


def slot_box(sh: dict) -> tuple[float, float, float, float]:
    if sh["kind"] == "circle":
        (x, y), r = sh["c"], sh["r"]
        return (x - r, y - r, x + r, y + r)
    xs, ys = [p[0] for p in sh["pts"]], [p[1] for p in sh["pts"]]
    return (min(xs), min(ys), max(xs), max(ys))


def shift(slots: list[dict], dx: float, dy: float) -> list[dict]:
    out = []
    for sh in slots:
        if sh["kind"] == "circle":
            out.append({**sh, "c": (sh["c"][0] + dx, sh["c"][1] + dy)})
        else:
            out.append({**sh, "pts": [(x + dx, y + dy) for x, y in sh["pts"]]})
    return out

def routing_exclusions(slots: list[dict], origin=(0, 0)) -> list[list[list[float]]]:
    """封装机械槽孔在实际板坐标中的布线禁区。圆孔取外切多边形，其他槽孔取已经用于直连检查的外接框。"""
    rings = []
    for slot in slots:
        if slot["kind"] == "circle":
            cx, cy = slot["c"]
            n = 32
            radius = (slot["r"] + SLOT_CLEAR) / math.cos(math.pi / n)
            ring = [(cx + radius * math.cos(i * 2 * math.pi / n),
                     cy + radius * math.sin(i * 2 * math.pi / n)) for i in range(n)]
        elif slot["kind"] == "poly":
            x0, y0, x1, y1 = slot_box(slot)
            ring = [(x0-SLOT_CLEAR, y0-SLOT_CLEAR), (x1+SLOT_CLEAR, y0-SLOT_CLEAR),
                    (x1+SLOT_CLEAR, y1+SLOT_CLEAR), (x0-SLOT_CLEAR, y1+SLOT_CLEAR)]
        else:
            raise ValueError(f"未知槽孔形状 {slot['kind']}")
        rings.append([[x+origin[0], y+origin[1]] for x,y in ring])
    return rings
