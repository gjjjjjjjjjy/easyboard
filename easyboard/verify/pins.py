"""符号引脚名与手册引脚名的比对。

只接受同一含义的写法差异：大小写、末尾的「.」、符号里「主名-复用名」的写法（按所声明的功能逐项核对）、USB 数据脚的常见别名、
地脚 VSS / GND 两种叫法（TPS、TOREX 等手册写 VSS，立创符号常写 GND）。
其余不一致都报告出来，由人核对手册与料号，不要改规格去迁就符号。
"""
from __future__ import annotations

import re

ALIASES = {"UD+": "D+", "DP": "D+", "USBDP": "D+", "USB_DP": "D+", "D+": "D+",
           "UD-": "D-", "DM": "D-", "DN": "D-", "USBDM": "D-", "USB_DM": "D-", "D-": "D-",
           "VSS": "GND", "GND": "GND"}


def _names(value: str) -> set[str]:
    """逐个读取数字 GPIO 的复用名和斜线列表；保留差分极性、低有效标记和 I/O 端子编号。"""
    value=value.upper().strip().rstrip(".").replace("I/O","IO")
    terms=re.split(r"[/,]",value)
    names=set()
    for term in terms:
        term=term.strip()
        gpio=re.fullmatch(r"(P[A-Z][0-9]+)-([A-Z][A-Z0-9_#]+(?:-[A-Z][A-Z0-9_#]*)*)",term)
        for name in (gpio.groups() if gpio else (term,)):
            if name and name != "-":
                if re.fullmatch(r"#[A-Z][A-Z0-9_]*", name):
                    name = name[1:] + "#"
                names.add(ALIASES.get(name,name).replace("_","").replace(" ",""))
    return names


def pin_name_matches(symbol: str, claimed: str) -> bool:
    """规格写的每个名字都能在这个编号的符号端子上找到。"""
    got=_names(claimed)
    return bool(got) and got <= _names(symbol)


def datasheet_covers(evidence: str, claimed: str, function: str = "") -> bool:
    """复用名可取自同一编号的功能表；PDF 的上划线丢失时，须有该引脚低有效的独立文字说明。"""
    stated,defined=_names(claimed),_names(evidence)
    if "/" in function and re.fullmatch(r"[A-Za-z0-9_ #/+.\-]+",function):
        for cell in function.split("/"):
            if re.fullmatch(r"(?:P[A-Z]\d+|[A-Z][A-Z0-9_]+)",cell.strip()):
                defined.update(_names(cell))
    desc=function.lower().replace(" ","").replace("‑","-")
    if re.search(r"(?:^|[,;，；]|enable)(?:active-?low|低电平有效|低有效)",desc):
        defined.update({n+"#" for n in defined if not n.endswith("#")})
    return bool(stated) and stated <= defined


def symbol_matches_datasheet(symbol: str, pin: str, function: str = "") -> bool:
    # 符号和手册有时只在一边列出复用名。两边都列出多个名字时，逐项核对。
    documented=datasheet_covers(pin,symbol,function)
    return documented or (len(_names(pin))==1 and pin_name_matches(symbol,pin))
