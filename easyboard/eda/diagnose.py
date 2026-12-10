"""「嘉立创打不开 / 连不上」的自动排查与修复（easyboard doctor [--fix] [--restart]）。

按顺序检查，每项给出 ✓ / ✗ 与处理方法；--fix 自动做安全的修复，--restart 才会停止并重启客户端：
  1 客户端：能否找到可执行文件、版本是否 ≥ 4.1.70
  2 环境：是否在 Agent 沙箱中、能否写客户端数据目录「文档/LCEDA-Pro」（不能自动修复，给出设置方法）
  3 进程与连接：客户端是否在运行、CLI 能否连上（--fix：没运行就启动并等待连上；--restart：卡住时先正常停止再启动）
  4 窗口：在运行却没有可见窗口时（窗口都关了，但后台服务还在），点图标常常没反应（--fix：新开一个窗口并确认）
  4b 遗留会话：失败或被终止的运行留下、仍占着工程的命令行会话（--fix：关闭）
  5 工程目录与运行模式：工程目录可写；运行模式应为半离线（全离线用本地离线库，符号和封装可能出错；--fix 切到半离线）
只做对用户无损的操作：不关闭、不中止用户打开的窗口；--fix 只关闭没有存活所属进程的命令行会话（失败或被终止的运行留下的）；停止客户端只在明确给出 --restart 时进行，且先检查没有用户打开的窗口。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from .cli import CLI_NAMES, EdaCli, EdaError, _config_files, _forget_session as _forget, default_project_root, locate_executable, preflight

MIN_VERSION = (4, 1, 70)


def _version_tuple(text: str) -> tuple:
    import re
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else ()


def _running_linux(exe: str, proc_root: Path = Path("/proc")) -> bool:
    """扫 /proc 看客户端进程（不依赖 pgrep，精简发行版可能没装 procps）。
    只认 argv[0] 是客户端可执行文件本身的进程，排除本进程，避免 easyboard 自己
    的命令行里带 --cli 路径时误报「在运行」。"""
    names = {n.lower() for n in CLI_NAMES} | {Path(exe).name.lower()}
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return False
    for entry in entries:
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            argv = [a for a in (entry / "cmdline").read_bytes().split(b"\0") if a]
        except OSError:
            continue
        if argv and Path(argv[0].decode("utf-8", "replace")).name.lower() in names:
            return True
    return False


def _running(exe: str) -> bool:
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {Path(exe).name}"], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=20).stdout
            return Path(exe).name.lower() in out.lower()
        if sys.platform.startswith("linux"):
            return _running_linux(exe)
        out = subprocess.run(["pgrep", "-f", exe], capture_output=True, text=True, timeout=20).stdout
        return bool(out.strip())
    except (OSError, subprocess.SubprocessError):
        return False


def _launch(exe: str) -> None:
    """以普通方式启动客户端（不带命令参数，等同于双击图标）。"""
    if sys.platform == "darwin" and ".app/" in exe:
        subprocess.Popen(["open", "-a", exe.split(".app/")[0] + ".app"])
    elif os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([exe], creationflags=flags, close_fds=True)
    else:  # Linux：脱离终端启动，输出丢弃，避免客户端日志刷满 Agent 的输出
        subprocess.Popen([exe], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _connected(cli: EdaCli) -> bool:
    try:
        return bool((cli.doctor() or {}).get("connected"))
    except (EdaError, OSError, subprocess.SubprocessError):
        return False


def _wait(fn, seconds: float, step: float = 2.0) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(step)
    return fn()


def _check_sessions(cli, fix):
    """只清理已登记且所属进程已退出的会话。独立宿主可使用不同的登记目录。"""
    try:
        sessions = cli.stale_sessions()
    except (EdaError, OSError, subprocess.SubprocessError) as exc:
        return [(False, f"会话列表读取失败：{exc}")]
    messages = []
    for session in sessions:
        sid = session["sessionId"]
        name = session.get("path", "")
        if not session["registered"]:
            messages.append((True, f"其他会话 {sid} {name}：保留。可以使用独立工程；同一工程请等待持有者释放。"))
        elif fix:
            try:
                cli.run(["session", "close", "--session", sid, "--destroy"], timeout_s=60)
                _forget(sid)
                messages.append((True, f"已关闭本地登记的遗留会话 {sid} {name}"))
            except (EdaError, OSError, subprocess.SubprocessError) as exc:
                messages.append((False, f"遗留会话 {sid} {name} 关闭失败：{exc}"))
        else:
            messages.append((False, f"遗留会话 {sid} {name}：所属进程已结束，运行 easyboard doctor --fix 可关闭。"))
    if sessions:
        return messages
    return [(True, "遗留会话：没有")]


def diagnose(explicit_cli: str | None = None, fix: bool = False, restart: bool = False) -> tuple[list[str], bool]:
    """返回（每项一行的结果，是否全部正常）。"""
    lines, ok = [], True

    def put(good: bool, text: str) -> None:
        nonlocal ok
        ok = ok and good
        lines.append(("✓ " if good else "✗ ") + text)

    # 1 客户端
    try:
        exe = locate_executable(explicit_cli)
    except EdaError as e:
        put(False, f"客户端：{e}。安装嘉立创 EDA 专业版（4.1.70 以上），或用环境变量 EASYBOARD_CLI 指定可执行文件")
        return lines, False
    # 2 环境
    problems = preflight()
    if problems:
        for p in problems:
            put(False, f"环境：{p}")
        return lines, False
    put(True, "环境：客户端权限预检通过")

    cli = EdaCli(exe)
    try:
        ver = cli.version()
    except (EdaError, OSError, subprocess.SubprocessError) as e:
        ver = f"读取失败：{e}"
    vt = _version_tuple(ver)
    put(bool(vt) and vt >= MIN_VERSION, f"客户端 {exe}，版本 {ver}" + ("" if vt and vt >= MIN_VERSION else "（需要 4.1.70 以上，请升级）"))

    # 3 进程与连接
    running = _running(exe)
    connected = _connected(cli)
    if connected:
        put(True, "连接：客户端在运行，CLI 已连上")
    elif not running:
        if fix:
            _launch(exe)
            connected = _wait(lambda: _connected(cli), 90)
            no_display = sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
            put(connected, "连接：客户端没有运行，已启动" + ("并连上" if connected else
                "，但 90 秒内没有连上" + ("（当前没有图形会话 DISPLAY / WAYLAND_DISPLAY，客户端起不来；请在桌面会话里运行）"
                if no_display else "，请看客户端是否弹出提示（登录、更新、权限）")))
        else:
            put(False, "连接：客户端没有运行。运行 easyboard doctor --fix 自动启动")
    else:
        settled = _wait(lambda: _connected(cli), 20)
        if settled:
            connected = True
            put(True, "连接：客户端正在启动，已连上")
        elif restart:
            users = [s for s in _sessions(cli) if s.get("origin") == "user" and s.get("status") == "alive"]
            if users:
                put(False, f"连接：客户端无响应，但有 {len(users)} 个用户打开的窗口，未重启；请保存后手动退出客户端（关闭全部窗口）再运行 --fix")
            else:
                try:
                    cli.run(["stop"], timeout_s=60)
                except (EdaError, OSError, subprocess.SubprocessError):
                    pass
                _wait(lambda: not _running(exe), 30)
                _launch(exe)
                connected = _wait(lambda: _connected(cli), 90)
                put(connected, "连接：客户端无响应，已正常停止并重新启动" + ("，已连上" if connected else "，仍未连上，请手动退出客户端后重新打开"))
        else:
            put(False, "连接：客户端在运行但 CLI 连不上（可能卡住）。保存工作后运行 easyboard doctor --restart 停止并重启")
    if not connected:
        return lines, False

    # 4 窗口
    visible = lambda: [s for s in _sessions(cli) if s.get("status") == "alive" and not s.get("headless")]
    if visible():
        put(True, f"窗口：有 {len(visible())} 个可见窗口")
    elif fix:
        try:
            cli.run(["activate", "--new-window", "true"], timeout_s=60)
        except (EdaError, OSError, subprocess.SubprocessError):
            pass
        got = _wait(lambda: bool(visible()), 20)
        put(got, "窗口：客户端在后台运行但没有窗口，已新开一个窗口" + ("" if got else "，但没有出现，请手动退出客户端后重新打开"))
    else:
        put(False, "窗口：客户端在后台运行但没有可见窗口（点图标可能没反应）。运行 easyboard doctor --fix 或 easyboard window 新开窗口")

    for good, message in _check_sessions(cli, fix):
        put(good, message)

    # 5 工程目录与运行模式
    root = default_project_root()
    if root and root.exists() and os.access(root, os.W_OK):
        put(True, f"工程目录：{root}")
    else:
        put(False, f"工程目录：{root or '未找到'} 不存在或不可写；在客户端设置中确认工程目录，或用 EASYBOARD_PROJECT_ROOT 指定")
    mode_ok, text = check_mode(cli, fix)
    put(mode_ok, text)
    return lines, ok


def configured_mode() -> tuple[str | None, int | None]:
    """config.json 里设置的运行模式（type）与启动联网超时（connectTimeout，毫秒）。"""
    import json as _json
    for cfg in _config_files():
        try:
            d = _json.loads(cfg.read_text(encoding="utf-8"))
            return str(d.get("type") or "").upper() or None, d.get("connectTimeout")
        except (OSError, ValueError):
            continue
    return None, None


def check_mode(cli: EdaCli, fix: bool = False) -> tuple[bool, str]:
    """运行模式：半离线最合适（工程在本地 .eprj3，系统器件库在线查询、始终最新）；全离线用本地离线库，可能过旧或不全，
    原理图符号与封装会出错；在线模式工程在云端，CLI 不能切入也不能切出。
    客户端启动时若在 connectTimeout 内连不上网络，会从半离线回落到全离线（config.json 仍写着半离线）。"""
    try:
        mode = str((cli.run(["mode", "query"]) or {}).get("mode", "")).upper()
    except (EdaError, OSError, subprocess.SubprocessError) as e:
        return False, f"运行模式：读取失败 {e}"
    conf, timeout = configured_mode()
    if mode == "HALF_OFFLINE":
        return True, "运行模式：半离线（工程在本地，器件库在线查询）"
    if mode == "ONLINE":
        return False, "运行模式：在线（工程在云端）。CLI 用本地 .eprj3 工程，需要半离线；在线模式不能用命令切换，请在客户端设置里切到半离线后重开"
    why = ("客户端启动时没连上网络（连接超时 %s 毫秒），从设置的半离线回落到了全离线" % timeout) if conf == "HALF_OFFLINE" else "设置为全离线"
    if not fix:
        return False, f"运行模式：全离线（{why}）。全离线用本地离线器件库，可能过旧或不全，原理图符号和封装会出错。运行 easyboard doctor --fix 切到半离线"
    try:
        cli.run(["mode", "switch", "--target", "half_offline"], timeout_s=60)
        now = str((cli.run(["mode", "query"]) or {}).get("mode", "")).upper()
    except (EdaError, OSError, subprocess.SubprocessError) as e:
        return False, f"运行模式：全离线（{why}），切换失败 {e}"
    if now != "HALF_OFFLINE":
        return False, f"运行模式：全离线（{why}），切换后仍为 {now}；检查网络或代理后重启客户端"
    return True, f"运行模式：原为全离线（{why}），已切到半离线，器件库改为在线查询（立即生效，已写入 config.json）"


def _sessions(cli: EdaCli) -> list[dict]:
    try:
        return cli.sessions() or []
    except (EdaError, OSError, subprocess.SubprocessError):
        return []
