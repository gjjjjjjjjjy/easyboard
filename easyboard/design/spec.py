"""设计规格：Agent 与程序之间的中间表示。

模型（或用户）给出器件与网络，程序据此放置、连线、导入和核对。
网络写成「网络名 → [位号.引脚号, ...]」，与 JLCEDA 网表的引脚到网络关系一一对应。

{
  "project": {"name": "demo2", "description": "..."},
  "board": {"auto": true, "marginMm": 1.5, "layers": 2},     # layers：2 / 4 / 6 / 8；或固定尺寸 {"widthMm": 45, "heightMm": 35}
  "parts": [{"ref": "U1", "lcsc": "C8734", "at": [300, 300]}, ...],
  "nets": {"3V3": ["U1.1", "C1.1"], "GND": ["U1.8", "C1.2"]},
  "pinNames": {"U1": {"1": "VBAT"}},         # 可选：按手册核对符号引脚名
  "noConnect": ["J1.A6", "U1.7"]             # 有意不接的引脚；其余未接的引脚由 floating_pins 步骤报出
}
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .stackup import COPPER_LAYERS, USB2_OUTER_GEOMETRY, routing_stack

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


@dataclass(frozen=True)
class TerminalTap:
    pin: str
    at: str
    max_mm: float


@dataclass(frozen=True)
class DifferentialPair:
    name: str
    positive: str
    negative: str
    max_skew_mm: float
    start_layer: str | None = None
    end_layer: str | None = None
    path: tuple[tuple[str,str], ...] = ()
    router: str = "planned"
    tap: TerminalTap | None = None


@dataclass
class DesignSpec:
    name: str
    description: str
    board_mm: tuple[float, float]
    parts: list[Part]
    nets: dict[str, list[str]]
    pin_names: dict[str, dict[str, str]] = field(default_factory=dict)
    blocks: list[tuple[str, list[str]]] = field(default_factory=list)  # 功能块：(名称, 位号列表)
    layout: str = "zones"  # zones / pages 按功能框排版，blocks[].sheet 指定页组；manual 用 parts[].at
    pcb_placement: dict[str, dict] = field(default_factory=dict)  # PCB 排布提示，见 design/pcb_place.py
    board_auto: bool = False  # 板框按器件实际占用自动定尺寸
    board_margin: float = 1.5  # 自动板框四周留边（mm）
    board_name: str = ""  # 在已有工程中新建板子时的板子名称（project.board）
    routing: dict = field(default_factory=dict)  # pcb.routing：{style}
    net_props: dict[str, dict] = field(default_factory=dict)  # netProps：网络电气属性，见 design/netclass.py
    power: dict = field(default_factory=dict)  # pcb.power：{pour: auto|off, ambientC, tjLimitC}，见 design/power.py

    copper_layers: int = 2
    stackup_name: str | None = None
    differential_pairs: list[DifferentialPair] = field(default_factory=list)
    no_connect: set[str] = field(default_factory=set)  # noConnect：有意不接的引脚「位号.引脚号」
    fingerprint: str = ""  # 规格内容的指纹（sha256 前 16 位）：运行记录与发版核对据此判断下单文件出自哪一版规格

    input_json: str = field(default="", repr=False, compare=False)

    sheet_by_ref: dict[str, str] = field(default_factory=dict)

    @property
    def differential_nets(self) -> set[str]:
        return {n for pair in self.differential_pairs for n in (pair.positive, pair.negative)}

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
        copper_layers = board.get("layers", 2)
        if type(copper_layers) is not int or copper_layers not in COPPER_LAYERS:
            problems.append("board.layers 应为整数 2、4、6 或 8")

        stackup_name = board.get("stackup")
        if stackup_name is not None:
            if not isinstance(stackup_name, str) or not stackup_name:
                problems.append("board.stackup 需要填写板厂叠层名称")
            elif not problems:
                try:
                    routing_stack(copper_layers, stackup_name)
                except ValueError as exc:
                    problems.append(str(exc))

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

        no_connect = set()
        for e in d.get("noConnect") or []:
            m = re.fullmatch(r"([A-Za-z_][\w]*)\.(\w+)", str(e))
            if not m or m[1] not in refs:
                problems.append(f"noConnect 的「{e}」应写成 已有位号.引脚号")
            elif e in seen:
                problems.append(f"引脚 {e} 写在 noConnect 里，却又属于网络 {seen[e]}")
            no_connect.add(str(e))

        routing = dict((d.get("pcb") or {}).get("routing") or {})
        if "engineTimeoutSeconds" in routing:
            seconds=routing["engineTimeoutSeconds"]
            if type(seconds) is not int or seconds<=0:
                problems.append("pcb.routing.engineTimeoutSeconds 需要正整数秒")
        if "reviewWindows" in routing:
            from .physical_zones import validate_windows
            problems.extend(validate_windows(routing["reviewWindows"], seen, copper_layers))
        pairs = parse_differential_pairs(routing.get("differentialPairs", []), nets, stackup_name, problems)
        pin_names = {r: {str(k): str(v) for k, v in m.items()} for r, m in (d.get("pinNames") or {}).items()}
        for ref in sorted(pin_names.keys() - refs):
            problems.append(f"pinNames.{ref} 引用了 parts 中不存在的位号，请同步换料或删件后的引脚表")

        blocks, in_block, sheet_by_ref = [], {}, {}
        for i, b in enumerate(d.get("blocks") or []):
            bname, brefs = str(b.get("name") or f"块{i + 1}"), [str(r) for r in b.get("refs") or []]
            if "sheet" in b:
                sheet = b["sheet"]
                if isinstance(sheet, str) and sheet.strip():
                    sheet_by_ref.update(dict.fromkeys(brefs, sheet.strip()))
                else:
                    problems.append(f"功能块「{bname}」的 sheet 应填写图页名称")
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

        if sheet_by_ref and layout == "zones":
            layout = "pages"
        if problems:
            raise SpecError(problems)
        placement = dict((d.get("pcb") or {}).get("placement") or {})
        centers = []
        for r, hint in placement.items():
            if not isinstance(hint, dict):
                problems.append(f"pcb.placement.{r} 需要对象")
                continue
            if "atMm" in hint:
                point = hint["atMm"]
                if not (isinstance(point, list) and len(point) == 2 and
                        all(type(v) in (float,int) and math.isfinite(v) for v in point)):
                    problems.append(f"{r}.atMm 需要两个有限毫米坐标 [x, y]")
            if "rotation" in hint and (type(hint["rotation"]) != int or hint["rotation"] not in (0,90,180,270)):
                problems.append(f"{r}.rotation 需为 0、90、180 或 270 度")
            if "edge" in hint and hint["edge"] not in ("left","right","top","bottom"):
                problems.append(f"{r}.edge 应为 left、right、top 或 bottom")
            if "near" in hint:
                target=hint["near"]
                if not isinstance(target,str) or target not in seen or target.startswith(r+"."):
                    problems.append(f"{r}.near={target} 需指向另一器件实际已接网的 位号.脚号，未指定脚号时省略 near，交给程序配对")
            if "role" in hint:
                role = hint["role"]
                if role not in ("edge", "center", "interior"):
                    problems.append(f"pcb.placement.{r}.role 需为 center、edge 或 interior")
                if "edge" in hint and role != "edge":
                    problems.append(f"{r} 的板内角色与 edge 矛盾")
                if role == "center":
                    centers.append(r)
        if len(centers) > 1:
            problems.append(f"板中央主器件只能指定一个，已指定 {centers}")
        for r in placement:
            if r not in refs:
                problems.append(f"pcb.placement 引用了不存在的位号 {r}")
        if problems:
            raise SpecError(problems)
        net_props = {str(k): dict(v) for k, v in (d.get("netProps") or {}).items()}
        for net, props in net_props.items():
            if "topOnly" in props:
                if net not in nets or type(props["topOnly"]) is not bool:
                    problems.append(f"netProps.{net}.topOnly 需要有效网络名和布尔值")
                from .sch_layout import is_ground, is_power
                kind = props.get("kind", "ground" if is_ground(net) else "power" if is_power(net) else "signal")
                if props["topOnly"] and (kind != "signal" or any(net in (pair.positive, pair.negative) for pair in pairs)):
                    problems.append(f"netProps.{net}.topOnly 用于独立信号网络")
            group_keys = [k for k in ("pourAnchors","pourGroups") if k in props]
            if group_keys:
                from .netclass import net_kind
                field = group_keys[0]
                if len(group_keys) > 1:
                    problems.append(f"{net} 只能选择 pourAnchors 或 pourGroups 之一")
                groups = props[field] if field == "pourGroups" else [props[field]]
                if (net not in nets or net_kind(net,net_props) != "power" or props.get("pour") is False
                        or d.get("pcb",{}).get("power",{}).get("pour") == "off"):
                    problems.append(f"netProps.{net}.{field} 需要启用铺铜的电源网络")
                if not isinstance(groups, list) or not groups:
                    problems.append(f"netProps.{net}.{field} 需要局部电源锚点组")
                else:
                    unique = set()
                    for pins in groups:
                        if (not isinstance(pins,list) or len(pins)<2
                                or any(not isinstance(pin,str) or seen.get(pin)!=net for pin in pins)
                                or len(set(pins))!=len(pins) or frozenset(pins) in unique):
                            problems.append(f"netProps.{net}.{field} 每组需要至少两个本网络的不同焊盘，各组应互异")
                        else:
                            unique.add(frozenset(pins))
            if "externalLoadMa" in props:
                load = props["externalLoadMa"]
                if type(load) not in (int, float) or not math.isfinite(load) or load < 0:
                    problems.append(f"netProps.{net}.externalLoadMa 需要有限的非负电流（mA）")
        if problems:
            raise SpecError(problems)
        spec = cls(name, str(proj.get("description", "")), board_mm, parts, nets, pin_names, blocks, layout, placement,
                   board_auto, board_margin, str(proj.get("board", "")), routing, net_props,
                   dict((d.get("pcb") or {}).get("power") or {}), copper_layers=copper_layers,
                   stackup_name=stackup_name, differential_pairs=pairs, no_connect=no_connect,
                   sheet_by_ref=sheet_by_ref, fingerprint=spec_fingerprint(d), input_json=json.dumps(d, ensure_ascii=False, indent=2)+"\n")
        if "groundInputStraps" in routing:
            from .ground import validate_input_straps
            errors = validate_input_straps(spec)
            if errors:
                raise SpecError(errors)
        spec.validate_placement_frame()
        return spec

    @classmethod
    def load(cls, path: str | Path, *, project_name: str | None = None, power_pour: str | None = None) -> "DesignSpec":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if project_name is not None:
            data["project"]["name"] = project_name
        if power_pour is not None:
            data.setdefault("pcb", {}).setdefault("power", {})["pour"] = power_pour
        return cls.from_dict(data)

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


def spec_fingerprint(d: dict) -> str:
    """规格内容的指纹：键排序后的 JSON 取 sha256 前 16 位，与缩进、键顺序无关。"""
    text = json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def parse_differential_pairs(raw, nets: dict, stackup_name: str | None, problems: list[str]) -> list[DifferentialPair]:
    if not isinstance(raw, list):
        problems.append("pcb.routing.differentialPairs 需要填写数组")
        return []
    if raw and (not isinstance(stackup_name, str) or stackup_name not in USB2_OUTER_GEOMETRY):
        problems.append("USB 2.0 高速差分对需要明确的 board.stackup（四层 JLC04161H-7628、JLC04161H-3313 或六层 JLC06161H-3313；八层没有收录板厂公开叠层，暂不支持）")
    pairs, names, used = [], set(), set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            problems.append(f"differentialPairs[{index}] 需要填写对象")
            continue
        name, p, n = (item.get(key) for key in ("name", "positive", "negative"))
        skew = item.get("maxSkewMm", 1.0)
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", name) or name in names:
            problems.append(f"differentialPairs[{index}] 需要唯一的字母、数字、下划线或中划线名称")
            continue
        if not all(isinstance(net,str) and net in nets for net in (p,n)) or p==n:
            problems.append(f"差分对 {name} 需要两个不同的实际网络")
            continue
        path=()
        tap = None
        if "terminalTap" in item:
            branch = item["terminalTap"]
            if not isinstance(branch,dict):
                problems.append(f"差分对 {name} 的 terminalTap 需要 pin、at、maxMm")
                continue
            pin, at, limit = (branch.get(k) for k in ("pin","at","maxMm"))
            if item.get("router","planned") != "planned":
                problems.append(f"差分对 {name} 的 terminalTap 仅用于 planned 的两站主线")
                continue
            if type(limit) not in (float,int) or not math.isfinite(limit) or limit <= 0:
                problems.append(f"差分对 {name} 的端点支线 maxMm 需要正数")
                continue
            if not (isinstance(pin,str) and isinstance(at,str) and pin != at
                    and any(pin in nets[net] and at in nets[net] for net in (p,n))
                    and all(len([ep for ep in nets[net] if ep != pin]) == 2 for net in (p,n))):
                problems.append(f"差分对 {name} 支线 pin 与 at 需在同一极，除支线焊盘外每极各两个端点")
                continue
            tap = TerminalTap(pin, at, float(limit))
        if "path" in item:
            rows=item["path"]
            if not isinstance(rows,list) or len(rows)<2 or any(not isinstance(row,list) or len(row)!=2 or
                    any(not isinstance(pin,str) for pin in row) for row in rows):
                problems.append(f"差分对 {name} 的 path 需要按物理顺序列出每站的正负焊盘")
                continue
            # path 列主线，端点支线由 terminalTap 单独计入。两个字段覆盖全部实际端点。
            expected = [[ep for ep in nets[net] if tap is None or ep != tap.pin] for net in (p,n)]
            if any(sorted(row[i] for row in rows) != sorted(ends) for i, ends in enumerate(expected)):
                problems.append(f"差分对 {name} 的 path 需要逐极各经过本网上所有主线焊盘一次，支线 pin 仅列在 terminalTap")
                continue
            path=tuple(tuple(row) for row in rows)
        elif tap is None and any(len(nets[net]) != 2 for net in (p,n)):
            problems.append(f"差分对 {name} 需要两个不同的点对点网络，每个网络恰有两个端点；经过中间焊盘时用 path 明确完整顺序")
            continue
        if p in used or n in used:
            problems.append(f"差分对 {name} 引用了已属于其他差分对的网络")
            continue
        if type(skew) not in (int, float) or not math.isfinite(skew) or skew <= 0:
            problems.append(f"差分对 {name} 的 maxSkewMm 需要为正数")
            continue
        start, end = item.get("startLayer"), item.get("endLayer")
        if any(layer not in (None, "top", "bottom") for layer in (start, end)):
            problems.append(f"差分对 {name} 的 startLayer/endLayer 应为 top 或 bottom")
            continue
        router = item.get("router","planned")
        if router not in ("planned","native"):
            problems.append(f"差分对 {name} 的 router 应为 planned 或 native")
            continue
        pairs.append(DifferentialPair(name, p, n, float(skew), start, end, path, router, tap))
        names.add(name)
        used.update((p, n))
    return pairs
