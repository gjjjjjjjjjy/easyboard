"""设计规格：Agent 与程序之间的中间表示。

模型（或用户）给出器件与网络，程序据此放置、连线、导入和核对。
网络写成「网络名 → [位号.引脚号, ...]」，与 JLCEDA 网表的引脚到网络关系一一对应。

{
  "project": {"name": "demo2", "description": "..."},
  "board": {"auto": true, "marginMm": 1.5},     # 或固定尺寸 {"widthMm": 45, "heightMm": 35}
  "parts": [{"ref": "U1", "lcsc": "C8734", "at": [300, 300]}, ...],
  "nets": {"3V3": ["U1.1", "C1.1"], "GND": ["U1.8", "C1.2"]},
  "pinNames": {"U1": {"1": "VBAT"}}          # 可选：按手册核对符号引脚名
}
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_NAME_RE = re.compile(r"^[A-Za-z0-9-]+$")


class SpecError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("设计规格有误：\n- " + "\n- ".join(problems))
        self.problems = problems


@dataclass
class Part:
    ref: str
    lcsc: str
    at: tuple[float, float] | None = None
    rotation: int = 0


@dataclass
class DesignSpec:
    name: str
    description: str
    board_mm: tuple[float, float]
    parts: list[Part]
    nets: dict[str, list[str]]
    pin_names: dict[str, dict[str, str]] = field(default_factory=dict)
    blocks: list[tuple[str, list[str]]] = field(default_factory=list)  # 功能块：(名称, 位号列表)
    layout: str = "zones"  # zones：同页分区；pages：每个功能块一页；manual：用 parts[].at
    pcb_placement: dict[str, dict] = field(default_factory=dict)  # PCB 排布提示，见 design/pcb_place.py
    board_auto: bool = False  # 板框按器件实际占用自动定尺寸
    board_margin: float = 1.5  # 自动板框四周留边（mm）
    board_name: str = ""  # 在已有工程中新建板子时的板子名称（project.board）
    routing: dict = field(default_factory=dict)  # pcb.routing：{style}
    net_props: dict[str, dict] = field(default_factory=dict)  # netProps：网络电气属性，见 design/netclass.py
    power: dict = field(default_factory=dict)  # pcb.power：{pour: auto|off, ambientC, tjLimitC}，见 design/power.py

    def validate_placement_frame(self) -> None:
        if self.board_auto:
            refs = sorted(ref for ref, hint in self.pcb_placement.items() if "atMm" in hint)
            if refs:
                raise SpecError([f"{', '.join(refs)} 的 atMm 以板框左下角为原点，请指定固定 board.widthMm / board.heightMm"])

    @classmethod
    def from_dict(cls, d: dict) -> "DesignSpec":
        problems = []
        proj = d.get("project") or {}
        name = str(proj.get("name", ""))
        if not PROJECT_NAME_RE.match(name):
            problems.append(f"project.name「{name}」只能包含字母、数字和中划线")
        board = d.get("board") or {}
        board_auto = bool(board.get("auto")) or ("widthMm" not in board and "heightMm" not in board)
        board_mm = (0.0, 0.0)
        if not board_auto:
            try:
                board_mm = (float(board["widthMm"]), float(board["heightMm"]))
            except (KeyError, TypeError, ValueError):
                problems.append("board.widthMm / board.heightMm 缺失或不是数字（或改用 \"auto\": true 按器件自动定尺寸）")
        board_margin = float(board.get("marginMm", 1.5))

        parts, refs = [], set()
        for i, p in enumerate(d.get("parts") or []):
            ref, lcsc = str(p.get("ref", "")), str(p.get("lcsc", ""))
            if not ref:
                problems.append(f"parts[{i}] 缺少 ref")
                continue
            if ref in refs:
                problems.append(f"位号 {ref} 重复")
            if not re.fullmatch(r"C\d+", lcsc):
                problems.append(f"{ref} 的 lcsc「{lcsc}」不是立创 C 编号")
            refs.add(ref)
            at = tuple(p["at"]) if p.get("at") else None
            parts.append(Part(ref, lcsc, at, int(p.get("rotation", 0))))
        if not parts:
            problems.append("parts 为空")

        nets, seen = {}, {}
        for net, ends in (d.get("nets") or {}).items():
            nets[net] = []
            for e in ends:
                m = re.fullmatch(r"([A-Za-z_][\w]*)\.(\w+)", str(e))
                if not m:
                    problems.append(f"网络 {net} 的端点「{e}」应写成 位号.引脚号")
                    continue
                if m[1] not in refs:
                    problems.append(f"网络 {net} 引用了不存在的位号 {m[1]}")
                if e in seen:
                    problems.append(f"引脚 {e} 同时属于网络 {seen[e]} 和 {net}")
                seen[e] = net
                nets[net].append(e)

        pin_names = {r: {str(k): str(v) for k, v in m.items()} for r, m in (d.get("pinNames") or {}).items()}

        blocks, in_block = [], {}
        for i, b in enumerate(d.get("blocks") or []):
            bname, brefs = str(b.get("name") or f"块{i + 1}"), [str(r) for r in b.get("refs") or []]
            for r in brefs:
                if r not in refs:
                    problems.append(f"功能块「{bname}」引用了不存在的位号 {r}")
                elif r in in_block:
                    problems.append(f"位号 {r} 同时属于功能块「{in_block[r]}」和「{bname}」")
                in_block[r] = bname
            blocks.append((bname, brefs))
        if blocks:
            rest = [p.ref for p in parts if p.ref not in in_block]
            if rest:
                blocks.append(("其他", rest))
        layout = str((d.get("schematic") or {}).get("layout", "zones"))
        if layout not in ("zones", "pages", "manual"):
            problems.append(f"schematic.layout「{layout}」应为 zones / pages / manual")

        if problems:
            raise SpecError(problems)
        placement = dict((d.get("pcb") or {}).get("placement") or {})
        for r in placement:
            if r not in refs:
                problems.append(f"pcb.placement 引用了不存在的位号 {r}")
        if problems:
            raise SpecError(problems)
        spec = cls(name, str(proj.get("description", "")), board_mm, parts, nets, pin_names, blocks, layout, placement,
                   board_auto, board_margin, str(proj.get("board", "")), dict((d.get("pcb") or {}).get("routing") or {}),
                   {str(k): dict(v) for k, v in (d.get("netProps") or {}).items()},
                   dict((d.get("pcb") or {}).get("power") or {}))
        spec.validate_placement_frame()
        return spec

    @classmethod
    def load(cls, path: str | Path) -> "DesignSpec":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def pins_by_ref(self) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {p.ref: {} for p in self.parts}
        for net, ends in self.nets.items():
            for e in ends:
                ref, pin = e.split(".", 1)
                out[ref][pin] = net
        return out

    def schematic_positions(self) -> dict[str, tuple[float, float]]:
        """未给坐标的器件按网格排开（单位约 10 mil），给了坐标的保持不变。"""
        pos, k = {}, 0
        for p in self.parts:
            if p.at:
                pos[p.ref] = p.at
            else:
                pos[p.ref] = (600 + (k % 6) * 60, 600 - (k // 6) * 60)
                k += 1
        return pos
