"""布线风格：可选预设，不固定。规格 pcb.routing.style 或命令行 --route-style 指定，运行前与用户确认。

每种风格给出编辑器布线引擎的参数；编辑器脚本 pcb_route.js 只负责执行。
地网络（铺铜 + 过孔）始终不参与布线，见 design/ground.py。
线宽单位 mil。
"""
from __future__ import annotations

from .stackup import routing_stack

STYLES = {
    "chamfer45": "（默认）直线加 45° 倒角：按层优先横 / 竖走，拐角处走 45°，避免整段长斜线",
    "orthogonal": "直线加 90° 拐角：顶层优先横走、底层优先竖走，尽量少走斜线",
    "free45": "自由 45° 走线：常规引擎，拐角 45°，不限定方向",
    "free90": "自由 90° 走线：常规引擎，拐角 90°，不限定方向",
}
# 布线引擎的间距规则：在 DRC 规则之上留余量，避免引擎把过孔 / 走线放在规则边上。
# 实测（4.1.126，ch340-usb3v3）：引擎在 Type-C 的 GND 多边形焊盘旁打的 5V 过孔间距 5.7 mil，规则 ≥ 6 mil，DRC 报错。
# 基准取编辑器默认规则 copperThickness1oz 的安全间距 6 mil（DRC 报文 "should be >= 6mil"）；只对极速引擎生效，常规引擎沿用板子的 DRC 规则。
from .clearance import DRC_BASE as DRC_CLEARANCE_MIL   # 统一取自 clearance.py
ENGINE_MARGIN_MIL = {"clearance": 1.0, "padClearance": 2.0, "viaPadGap": 2.0}


def engine_rules() -> dict:
    from .ground import VIA_DIA, VIA_HOLE
    r = {k: DRC_CLEARANCE_MIL + m for k, m in ENGINE_MARGIN_MIL.items()}
    r["via"] = {"d": round(VIA_DIA, 2), "h": round(VIA_HOLE, 2)}   # 引擎打的信号过孔与地过孔同尺寸（0.6 / 0.3 mm）
    return r


DEFAULT_STYLE = "chamfer45"  # 用户偏好 45°（2026-12-06）；仍须用户确认
# 给用户选择时展示的影响说明，依据见 skills/easyboard/references/routing-guide.md（第 1.1 节）。
# 所有风格都只作用于直连之后剩下的连接：靠在一起的器件已由固定脚本直线 / 45° 夹角直连，电源分域时电源由覆铜连通。
IMPACT = {
    "chamfer45": "规整，拐角 45°，最符合评审习惯；电气上与直角无可测差别。顶横底竖会多用过孔、底层竖线会切割地平面",
    "orthogonal": "最规整、便于逐线检查，适合低速和直插板；过孔最多、走线最长（最多约长 41%），底层竖线把地切成条",
    "free45": "走线最短、过孔最少，研究资料推荐作为默认；方向不固定，逐线审查略难，需清理自动布线产生的锐角",
    "free90": "电气、制造、载流都没问题，但走线更长（最多约长 41%），外观像早期手工板，评审时容易被质疑",
}


def describe_styles() -> str:
    return "\n".join(f"  {i} {k:11} {STYLES[k]}\n                影响：{IMPACT[k]}" for i, k in enumerate(STYLES, 1))


def engine_params(style: str, skip_nets: list[str], classes: list[dict],
                  stack: dict | None = None) -> dict:
    """classes：按线宽分组的网络类（design/netclass.width_classes）。常规引擎不接受线宽，线宽只在极速引擎生效。"""
    if style not in STYLES:
        raise ValueError(f"未知布线风格「{style}」，可选：{', '.join(STYLES)}")
    stack = routing_stack(2) if stack is None else stack
    outer_only = sorted({n for c in classes if c.get("outerOnly") for n in c["nets"]} - set(skip_nets))
    if style in ("free45", "free90"):
        top_only = sorted({n for c in classes if c.get("topOnly") for n in c["nets"]} - set(skip_nets))
        if top_only:
            raise ValueError(f"{'、'.join(top_only)} 需要顶层布线。请调整器件使顶层预布线完成，或使用支持分层的极速引擎")
        if outer_only and stack.get("innerSignal"):
            raise ValueError(f"{'、'.join(outer_only)} 的电流超过内层铜能承载的范围，须只走外层；常规引擎（{style}）不能按网络限定走线层，"
                             "六层、八层板请改用 chamfer45 或 orthogonal")
        return {"kind": "regular", "cornerStyle": 0 if style == "free45" else 1, "ignoreNets": skip_nets}
    directional = {"orthogonal": {"bias": 4, "turn45": 20, "chamfer": 0},
                   "chamfer45": {"bias": 2, "turn45": 2, "chamfer": 16}}[style]
    signal = stack["signal"]
    outer = stack.get("outerSignal") or [signal[0], signal[-1]]
    config = {
        "layers": [{"id": layer, "use": "signal", "dir": ("H", "V")[i % 2], "bias": directional["bias"]}
                   for i, layer in enumerate(signal)],
        "cost": {"turn45": directional["turn45"]},
        "corner": {"chamfer": directional["chamfer"]},
        "rules": engine_rules(),
        "classes": list(classes),
        "skipNets": skip_nets,
        "keepExisting": True,
    }
    if stack["groundPlanes"]:
        # 引擎的层方向设置会继承未列出的层；按网络类限定可走线层与地覆铜互相独立。
        config["classes"] = [{**{k: v for k, v in net_class.items() if k != "outerOnly"},
                              "layers": outer if net_class.get("outerOnly") else signal} for net_class in classes]
        config["pairClasses"] = [{"name": "Signal layers", "pairs": ["*"], "layers": signal}]
    for index, group in enumerate(classes):
        if group.get("topOnly"):
            config["classes"][index] = {k: v for k, v in group.items() if k not in ("topOnly", "outerOnly")}
            config["classes"][index]["layers"] = [1]
    return {"kind": "ultra", "config": config}
