"""铜层物理顺序与 EasyBoard 的布线分配。EDA 图层 ID 按物理顺序排列（顶层 1、内层 15 起依次编号、底层 2）。

各层数的分配（L 按板厂从顶到底编号）：
  2 层：L1 / L2 信号，两面铺地
  4 层：L1 信号、L2 / L3 整板地、L4 信号
  6 层：L1 信号、L2 地、L3 / L4 信号、L5 地、L6 信号
  8 层：L1 信号、L2 地、L3 信号、L4 / L5 地、L6 信号、L7 地、L8 信号（每个信号层都紧邻一层整板地）
"""
from ..fab import profile

COPPER_LAYERS = {2: (1, 2), 4: (1, 15, 16, 2), 6: (1, 15, 16, 17, 18, 2), 8: (1, 15, 16, 17, 18, 19, 20, 2)}
GROUND_PLANES = {2: (), 4: (15, 16), 6: (15, 18), 8: (15, 17, 18, 20)}
OUTER_COPPER_MM = 0.035   # 外层 1 oz（IPC-2221 线宽公式的 1 oz = 1.378 mil）


# 1.6 mm 外层非共面微带，90 Ω。取 docs/design.md 的 USB 2.0 专项估算。
USB2_OUTER_GEOMETRY = {"JLC04161H-7628": (11.0, 8.0), "JLC04161H-3313": (6.7, 12.0), "JLC06161H-3313": (6.7, 12.0)}


def inner_copper_oz(layers: int, fab_reference: str | None = None) -> float | None:
    """内层成品铜厚（折算为 oz，1 oz = 0.035 mm）：取所选（或默认）板厂叠层里最薄的内层铜；
    没有收录叠层时按板厂默认内层成品铜厚（0.5 oz 成品 0.0152 mm）。两层板没有内层，返回 None。"""
    if layers <= 2:
        return None
    fab = profile(layers)
    name = fab_reference or fab.get("stackupDefault")
    stack = (fab.get("stackups") or {}).get(name) if name else None
    if stack:
        copper = [t for label, t in stack["layers"] if "铜" in label]
        mm = min(copper[1:-1])
    else:
        mm = fab["dielectric"]["copperMm"]["inner0p5oz"]
    return round(mm / OUTER_COPPER_MM, 3)


def routing_stack(layers: int, fab_reference: str | None = None) -> dict:
    copper = COPPER_LAYERS[layers]
    fab = profile(layers)
    stackups = fab.get("stackups") or {}
    if fab_reference is not None and fab_reference not in stackups:
        if not stackups:
            raise ValueError(f"{layers} 层板没有收录板厂公开的标准叠层，省略 board.stackup，下单时与板厂确认叠层")
        raise ValueError(f"板厂叠层 {fab_reference} 不适用于 {layers} 层板，可选：{'、'.join(stackups)}")
    ground = GROUND_PLANES[layers]
    signal = [layer for layer in copper if layer not in ground]
    return {
        "copper": list(copper),
        "groundPlanes": list(ground),
        "signal": signal,
        "outerSignal": [copper[0], copper[-1]],
        "innerSignal": [layer for layer in signal if layer not in (copper[0], copper[-1])],
        "innerCopperOz": inner_copper_oz(layers, fab_reference),
        "fabReference": fab.get("stackupDefault") if fab_reference is None else fab_reference,
    }
