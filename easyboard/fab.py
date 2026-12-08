"""嘉立创工艺取值（两层 / 四层 / 六层 / 八层）：data/fab_jlc.json 的读取与简要输出。

drc：编辑器内置规则（DRC 实际按它检查，设计以它为准）；fab：官网加工能力（工厂极限，仅作说明）；
design：EasyBoard 在 drc 上留余量后的取值（与 design/clearance.py 一致，测试保证二者不冲突）。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).with_name("data") / "fab_jlc.json"
MIL = 1 / 0.0254


@lru_cache(maxsize=1)
def load() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def profile(layers: int) -> dict:
    d = load()
    key = str(layers)
    if key not in d["profiles"]:
        raise ValueError(f"只有 {', '.join(d['profiles'])} 层的取值")
    return {**d["profiles"][key], "common": d["common"], "dielectric": d["dielectric"]}


def summary(layers: int) -> list[str]:
    p = profile(layers)
    drc, fab, des = p["drc"], p["fab"], p["common"]["design"]
    lines = [f"{layers} 层板（编辑器规则「{drc['ruleName']}」，核对日期 {load()['verified']}）",
             f"  DRC：线到线 {drc['trackToTrack']} mm，线到焊盘 / 过孔 {drc['trackToPad']} mm，线到铺铜 {drc['trackToZone']} mm，"
             f"线到槽孔 {drc['slotToTrack']} mm，到板框 {drc['boardOutlineToTrack']} mm，孔到孔 {drc['holeToHole']} mm",
             f"  最小线宽 {drc['trackMin']['1oz']} mm（1 oz）/ {drc['trackMin']['2oz']} mm（2 oz）；过孔最小 {drc['via']['drillMin']} / {drc['via']['diameterMin']} mm（孔 / 外径）",
             f"  EasyBoard 取值：走线到其他网络铜 {des['trackClearMil']:g} mil，槽孔 {des['slotClearMil']:g} mil，板框 {des['edgeClear']} mm，"
             f"过孔 {des['via']['drill']} / {des['via']['diameter']} mm",
             f"  官网：线宽线距 {fab['traceSpace']}；阻抗控制 {'有' if fab['impedanceControl'] else '无'}"]
    if p.get("stackupDefault"):
        st = p["stackups"][p["stackupDefault"]]
        lines.append(f"  默认叠层 {p['stackupDefault']}：" + " / ".join(f"{n} {t}" for n, t in st["layers"])
                     + f"（Er：PP {p['dielectric']['prepregEr']}，芯板 {p['dielectric']['coreEr']}）")
    elif layers > 2:
        lines.append(f"  叠层：{p.get('stackupNote') or '没有收录板厂公开的标准叠层'}")
    if p.get("layerUse"):
        lines.append(f"  EasyBoard 层分配：{p['layerUse']}")
    if p.get("drcNote"):
        lines.append(f"  说明：{p['drcNote']}")
    return lines
