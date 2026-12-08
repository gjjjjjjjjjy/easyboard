"""铜层物理顺序与 EasyBoard 的布线分配。EDA 图层 ID 按物理顺序排列。"""
from ..fab import profile

COPPER_LAYERS = {2: (1, 2), 4: (1, 15, 16, 2), 6: (1, 15, 16, 17, 18, 2)}


# 1.6 mm 外层非共面微带，90 Ω。取 docs/design.md 的 USB 2.0 专项估算。
USB2_OUTER_GEOMETRY = {"JLC04161H-7628": (11.0, 8.0), "JLC06161H-3313": (6.7, 12.0)}


def routing_stack(layers: int, fab_reference: str | None = None) -> dict:
    copper = COPPER_LAYERS[layers]
    fab = profile(layers)
    if fab_reference is not None and fab_reference not in fab.get("stackups", {}):
        raise ValueError(f"板厂叠层 {fab_reference} 不适用于 {layers} 层板")
    ground = {2: (), 4: (15, 16), 6: (15, 18)}[layers]
    return {
        "copper": list(copper),
        "groundPlanes": list(ground),
        "signal": [layer for layer in copper if layer not in ground],
        "fabReference": fab["stackupDefault"] if fab_reference is None else fab_reference,
    }
