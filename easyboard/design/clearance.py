"""间距与泪滴的统一规则（唯一取值处）。单位 mil。各模块从这里取值，文档与 Skill 的间距表由 policy_rows() 生成，避免各处写死、口径不一。

一、基准：嘉立创两层板工艺规则表（编辑器默认 DRC，「JLCPCB Capability(Two Layers Board)」，1 oz）
   走线–走线 0.102 mm，焊盘 / 过孔等多数项 0.152 mm（≈ 6 mil），到板框 0.254 mm；槽孔 0.3 mm（11.8 mil）。
   本程序自己画的铜在基准上留余量，保证读回 DRC 为 0；编辑器布线引擎另按 routing.engine_rules 留余量。

二、空间不够时的处理顺序（任何一步都不压缩间距）：
   1 先细后粗：只在窄电源焊盘短距细出（不低于信号线下限 8 mil，且收窄后的线宽仍要承载该网络电流），离开引脚区恢复线宽；
   2 换路：出线 + 形状（R7）→ 网格寻路绕行（R8）→ 连接器同网络电源脚走底层桥接（R9）；
   3 让排布让路：P8 为连接器电源脚预留出线走廊；
   4 仍放不下：留给引擎（引擎间距同样有余量），DRC 不为 0 时报告挡路的器件与位置，由人或模型改排布提示，不手工补线。

三、电压：本表适用于 ≤ 30 V 的网络（外层未涂覆，IPC-2221B 的 B2 档在 30 V 以下要求 0.1 mm，本表更严）。
   网络电压 > 30 V 时间距按 IPC-2221B 表与产品安规标准取值（知识库 SAF-02），lint 给出提示，本程序不自动放宽。
"""
from __future__ import annotations

import re

MM = 1 / 0.0254

DRC_BASE = 6.0                 # 编辑器默认规则：焊盘 / 过孔 / 走线到其他网络铜（0.152 mm）
TRACK_CLEAR = 8.0              # 本程序走线（含泪滴、收窄段）到其他网络铜：基准 + 2 mil
VIA_CLEAR = 0.2 * MM           # 地过孔 / 桥接过孔到其他网络焊盘（7.9 mil）
STITCH_CLEAR = 0.5 * MM        # 缝合过孔到其他网络铜：0.5 mm（缝合孔数量多、可挪，留得宽）
SLOT_CLEAR = 12.0              # 铜到槽孔 / 定位孔：DRC「Slot Region」要求 ≥ 11.8 mil
EDGE_CLEAR = 0.3 * MM          # 走线到板框
STITCH_EDGE = 0.8 * MM         # 缝合过孔到板框
PART_GAP = 0.5 * MM            # 器件外框之间（排布 P6）
POWER_PATCH_GAP = 10.0         # 不同电源的局部铜皮之间
SIGNAL_FLOOR = 8.0             # 收窄的下限（与信号线下限一致）
HV_LIMIT_V = 30.0              # 超过此电压的网络，间距按 IPC-2221B / 安规标准另取

# 泪滴：什么时候加
TD_RATIO = 0.6                 # 贴片焊盘：线宽 < 0.6 × 焊盘在垂直于走线方向的宽度时才加（宽度突变明显）
TD_MIN_STEP = 2.0              # 先细后粗：粗细相差 ≥ 2 mil 才加过渡
HIGH_SPEED = re.compile(r"(USB_?D[PNM+\-]|^D[PN+\-]$|_DP$|_DN$|_[PN]$|LVDS|HDMI|MIPI|ETH|MDI|CLK)", re.I)


def teardrop_wanted(net: str, track_w: float, pad: dict | None, pad_perp: float | None, kind: str = "pad") -> tuple[bool, str]:
    """是否需要泪滴，以及理由（写进报告，便于核对）：
    · 高速 / 差分网络（USB D±、*_P / *_N、时钟等）不加：泪滴改变线宽，造成阻抗不连续；
    · 通孔焊盘、过孔：加——钻孔偏位时保住孔环与走线的连接；
    · 贴片焊盘：线宽明显窄于焊盘（< TD_RATIO × 焊盘垂直宽度）才加，线宽接近焊盘宽时没有突变，不加；
    · 先细后粗的交界：粗细相差 ≥ TD_MIN_STEP 才加。"""
    if HIGH_SPEED.search(net or ""):
        return False, "高速 / 差分网络不加（阻抗不连续）"
    if kind == "neck":
        return (True, "先细后粗过渡") if track_w >= TD_MIN_STEP else (False, "粗细相差不足 2 mil")
    if pad is not None and pad.get("tht"):
        return True, "通孔焊盘（钻孔偏位时保住连接）"
    if pad_perp is not None and track_w < TD_RATIO * pad_perp:
        return True, f"线宽 {track_w:g} < {TD_RATIO} × 焊盘宽 {pad_perp:.1f}"
    return False, "线宽接近焊盘宽，没有突变"


def policy_rows() -> list[tuple[str, str, str]]:
    """（情况，取值，依据）——设计文档、Skill 与报告共用。"""
    return [
        ("走线（含泪滴、收窄段）到其他网络铜", f"{TRACK_CLEAR:g} mil", f"嘉立创规则 {DRC_BASE:g} mil + 2 mil 余量"),
        ("引擎布线：普通 / 焊盘 / 过孔到焊盘", f"{DRC_BASE + 1:g} / {DRC_BASE + 2:g} / {DRC_BASE + 2:g} mil", "基准 + 1 / + 2 mil（引擎在多边形焊盘旁会少算零点几 mil）"),
        ("地过孔、桥接过孔到其他网络焊盘", f"{VIA_CLEAR / MM:g} mm", "略大于基准"),
        ("缝合过孔到其他网络铜", f"{STITCH_CLEAR / MM:g} mm", "数量多、位置可挪，留宽"),
        ("铜到槽孔 / 定位孔", f"{SLOT_CLEAR:g} mil", "DRC Slot Region ≥ 11.8 mil"),
        ("走线到板框 / 缝合过孔到板框", f"{EDGE_CLEAR / MM:g} mm / {STITCH_EDGE / MM:g} mm", "板框 0.254 mm + 余量"),
        ("器件外框之间", f"{PART_GAP / MM:g} mm", "排布 P6，留贴片与返修空间"),
        ("不同电源的局部铜皮之间", f"{POWER_PATCH_GAP:g} mil", "铺铜规则"),
        ("窄电源焊盘短引线下限", f"{SIGNAL_FLOOR:g} mil，且仍承载网络电流", "先细后粗；不压缩间距"),
        ("网络电压 > 30 V", "按 IPC-2221B 表与安规标准", "本表只适用于 ≤ 30 V（SAF-02）"),
    ]
