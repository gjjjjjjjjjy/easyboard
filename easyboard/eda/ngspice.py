"""嘉立创官方 simulation-with-ngspice 扩展的两种入口，共用 EasyBoard 电源模型。"""
from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

from .cli import EdaError, default_project_root


def send_to_panel(cli, project: str, model: dict, out: Path) -> None:
    """官方面板 v3 支持 DC 扫描，以额定输入电压为唯一扫描点。消息总线没有计算回执。"""
    sources = model["meta"].get("sources", [])
    if not sources:
        raise EdaError("NO_DC_SOURCE", "模型中缺少可扫描的独立输入电压源")
    source = sources[0]
    voltage = source["v"]
    netlist = model["circuit"] + f".dc {source['vsrc']} {voltage:g} {voltage:g} 1\n.end\n"
    out.mkdir(parents=True, exist_ok=True)
    file = out / "sim-panel.cir"
    file.write_text(netlist, encoding="utf-8")
    root = default_project_root()
    if root is None:
        raise EdaError("PANEL_PROJECT_ROOT", f"未配置工程目录，请指定 EASYBOARD_PROJECT_ROOT。网表已写入 {file}")
    path = root / project / f"{project}.eprj3"
    visible = [s["sessionId"] for s in cli.sessions()
               if s["status"] == "alive" and s.get("headless") is False and s.get("path")
               and Path(s["path"]).resolve() == path.resolve()]
    if len(visible) != 1:
        raise EdaError("PANEL_SESSION", f"请在唯一的可见窗口打开 {path} 和 NGspice 仿真面板。可手动导入 {file}")
    probes = [{"kind": "analog-voltage", "node": node} for node, net in model["nodes"].items()
              if net in model["meta"]["loadCoverage"] or net == source["net"]]
    with cli.session(reuse_id=visible[0], headless=False) as session:
        session.invoke("sch_sim_panel", {"protocolVersion": 3, "analysis": {"type": "dc"},
                                         "netlist": netlist, "fileName": file.name,
                                         "defaultVisibleProbes": probes}, timeout_ms=10000)


def op_values(raw: dict, expected: list[str]) -> dict[str, float]:
    """将官方 NgSpiceWasm 返回的工作点向量映射到已有电气检查器。"""
    if raw["protocolVersion"] != 2 or not raw["currentPlot"].startswith("op"):
        raise ValueError("需要 NGspice 扩展的直流工作点结果（v2）")
    plot, = [p for p in raw["plots"] if p["name"] == raw["currentPlot"]]
    values = {}
    for vector in plot["vectors"]:
        name = vector["name"].lower()
        if name.endswith("#branch"):
            name = f"i({name.removesuffix('#branch')})"
        elif vector["vectorType"] == 3 and not name.startswith("v("):
            name = f"v({name})"
        value, = vector["real"]
        if not math.isfinite(value):
            raise ValueError(f"{name} 的工作点无效")
        if name in values:
            raise ValueError(f"工作点量测重复 {name}")
        values[name] = value
    missing = set(expected) - values.keys()
    if missing:
        raise ValueError("缺少工作点量测 " + ", ".join(sorted(missing)))
    return values


def run_extension(model: dict, cir: Path, extension: Path) -> dict:
    """仅显式选择可信的官方扩展目录时加载其 JS 和 WASM。"""
    from ..sim import ngspice_error

    currents = [p for p in model["prints"] if p.startswith("@")]
    save = " ".join([".save all", *currents])
    netlist = model["circuit"] + f"{save}\n.op\n.end\n"
    cir.write_text(netlist, encoding="utf-8")
    engine = "嘉立创 NGspice 扩展（WASM 本地运行）"
    root = extension.expanduser().resolve()
    try:
        info = json.loads((root / "extension.json").read_text(encoding="utf-8"))
        if info["name"] != "simulation-with-ngspice" or info["publisher"] != "EasyEDA":
            raise ValueError("请选择可信的嘉立创官方 simulation-with-ngspice 扩展根目录")
        engine += " " + info["version"]
        runner = Path(__file__).with_name("js") / "ngspice_wasm.js"
        r = subprocess.run(["node", str(runner), str(root / "iframe" / "wasm")],
                           input=netlist, capture_output=True,
                           text=True, encoding="utf-8", timeout=60)
        if r.returncode:
            raise ValueError(f"Node 退出码 {r.returncode} {r.stderr.strip()}")
        error = ngspice_error(r.stderr)
        if error:
            raise ValueError(error)
        values = op_values(json.loads(r.stdout), model["prints"])
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError) as e:
        return {"ok": False, "exe": engine, "error": f"{engine} 调用失败，{e}"}
    return {"ok": True, "exe": engine, "log": r.stdout + r.stderr, "values": values}
