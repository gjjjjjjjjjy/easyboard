"""嘉立创 EDA 专业版内置 CLI 的封装：定位可执行文件、解析 JSON 响应、管理会话、执行编辑器脚本。

只通过官方 CLI 与编辑器交互，不直接读写 .eprj3 文件格式。
"""
from __future__ import annotations

import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import socket
import subprocess
import tempfile
import sys
from dataclasses import dataclass
from pathlib import Path

JS_DIR = Path(__file__).with_name("js")
CLI_NAMES = ("lceda-pro", "easyeda-pro")


def script_source(path: Path) -> str:
    """编辑器按单文件执行。准备封装与回读实板使用同一份焊盘解析。"""
    source = path.read_text(encoding="utf-8")
    if path in (JS_DIR / "pcb_prepare.js", JS_DIR / "pcb_pads.js"):
        return (JS_DIR / "component_pads.js").read_text(encoding="utf-8") + "\n" + source
    return source


class EdaError(RuntimeError):
    """CLI 或编辑器脚本返回失败。code 取自响应中的 error.code。"""

    def __init__(self, code: str, message: str, raw: object = None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.raw = raw


def _mac_candidates() -> list[str]:
    """按 App 包的可执行文件名识别客户端，国内版 App 名为中文也能找到。"""
    out = []
    for base in (Path("/Applications"), Path.home() / "Applications"):
        if not base.is_dir():
            continue
        for app in sorted(base.glob("*.app")):
            try:
                with open(app / "Contents" / "Info.plist", "rb") as f:
                    exe = plistlib.load(f).get("CFBundleExecutable", "")
            except (OSError, plistlib.InvalidFileException, ValueError):
                continue
            if exe.lower() in CLI_NAMES:
                out.append(str(app / "Contents" / "MacOS" / exe))
    return out


def _windows_candidates() -> list[str]:
    """Windows：Program Files（含 x86 / W6432）与 %LOCALAPPDATA%\\Programs 下的常见安装目录，以及注册表卸载项里的安装位置
    （与官方 easyeda-cli skill 的 detect-easyeda-cli.ps1 一致）。"""
    roots = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")] + ["C:/Program Files"]
    local = os.environ.get("LOCALAPPDATA")
    out = []
    for name in CLI_NAMES:
        for root in [r for r in roots if r]:
            out += [f"{root}/{name}/{name}.exe", f"{root}/JLCEDA Pro/{name}.exe", f"{root}/EasyEDA Pro/{name}.exe"]
        if local:
            out += [f"{local}/Programs/{name}/{name}.exe", f"{local}/Programs/JLCEDA Pro/{name}.exe", f"{local}/Programs/EasyEDA Pro/{name}.exe"]
    try:
        import winreg
        keys = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
        for hive, path in keys:
            try:
                with winreg.OpenKey(hive, path) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            with winreg.OpenKey(k, winreg.EnumKey(k, i)) as sub:
                                loc = winreg.QueryValueEx(sub, "InstallLocation")[0]
                        except OSError:
                            continue
                        out += [f"{loc}/{name}.exe" for name in CLI_NAMES if loc]
            except OSError:
                continue
    except ImportError:
        pass
    return out


def _is_executable(path: str) -> bool:
    p = Path(path).expanduser()
    return p.is_file() and (os.name == "nt" or os.access(p, os.X_OK))


def _linux_desktop_candidates(dirs: list[Path] | None = None) -> list[str]:
    """Linux 桌面入口（.desktop 的 Exec=）里登记的客户端路径。官方压缩包的 install.sh 与各发行版
    打包（AUR、.deb 等）都会装桌面入口，安装目录各不相同，从这里读比猜目录可靠。
    Flatpak 的 Exec 是 `flatpak run …`，不是可直接调用的 CLI 可执行文件，跳过。"""
    if dirs is None:
        data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        dirs = [data_home / "applications", Path.home() / ".local" / "share" / "applications",
                Path("/usr/local/share/applications"), Path("/usr/share/applications"),
                Path("/var/lib/flatpak/exports/share/applications"),
                data_home / "flatpak" / "exports" / "share" / "applications"]
    out = []
    for base in dirs:
        if not base.is_dir():
            continue
        for entry in sorted(base.glob("*.desktop")):
            try:
                lines = entry.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                if not line.startswith("Exec="):
                    continue
                try:
                    argv = shlex.split(line[5:].strip())
                except ValueError:
                    continue
                argv = [a for a in argv if not a.startswith("%")]  # 去掉 %f/%U 等桌面入口占位符
                while argv and ("=" in argv[0] and not argv[0].startswith("/")):
                    argv.pop(0)  # 环境变量赋值前缀
                if argv and Path(argv[0]).name == "env":
                    argv.pop(0)
                    while argv and "=" in argv[0] and not argv[0].startswith("/"):
                        argv.pop(0)
                if not argv:
                    continue
                exe = str(Path(argv[0]).expanduser())
                if "/" not in exe:
                    exe = shutil.which(exe) or exe
                name = Path(exe).name.lower()
                if name in CLI_NAMES or "lceda" in name or "easyeda" in name:
                    if exe not in out:
                        out.append(exe)
                break
    return out


def _linux_candidates() -> list[str]:
    """Linux 常见安装位置：发行版包（/usr/bin、/usr/lib）、官方压缩包 install.sh（/opt、/opt/apps）、
    用户目录手动解压（~/.local/opt、~/opt）。PATH 与桌面入口在 locate_executable 里先查。"""
    out = _linux_desktop_candidates()
    home = Path.home()
    for name in CLI_NAMES:
        out += [f"/usr/bin/{name}", f"/usr/local/bin/{name}", str(home / ".local" / "bin" / name)]
        for root in (Path("/opt"), Path("/opt/apps"), Path("/usr/lib"), Path("/usr/local/lib"),
                     home / ".local" / "opt", home / "opt", home / ".local" / "share", home):
            out.append(str(root / name / name))
    return out


def _parse_user_dirs(text: str, home: Path) -> Path | None:
    """解析 Linux ~/.config/user-dirs.dirs 里的 XDG_DOCUMENTS_DIR（中文系统常是 $HOME/文档）。"""
    m = re.search(r'^XDG_DOCUMENTS_DIR\s*=\s*"?([^"\n]+)"?\s*$', text, re.M)
    if not m:
        return None
    value = m[1].strip().replace("$HOME", str(home))
    return Path(value).expanduser() if value else None


def _documents_dirs() -> list[Path]:
    """「文档」目录的候选（按优先顺序，去重）。Windows 从注册表 User Shell Folders 读取
    （兼容 OneDrive 重定向）；Linux 读 XDG user-dirs（中文系统常为 ~/文档），再退到
    ~/Documents 与 ~/文档；macOS 为 ~/Documents。"""
    out: list[Path] = []
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                out.append(Path(os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0])))
        except (ImportError, OSError):
            pass
    elif sys.platform.startswith("linux"):
        if os.environ.get("XDG_DOCUMENTS_DIR"):
            out.append(Path(os.environ["XDG_DOCUMENTS_DIR"]).expanduser())
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        try:
            xdg = _parse_user_dirs((config_home / "user-dirs.dirs").read_text(encoding="utf-8", errors="replace"), Path.home())
        except OSError:
            xdg = None
        if xdg:
            out.append(xdg)
        out += [Path.home() / "Documents", Path.home() / "文档"]
    if not out:
        out.append(Path.home() / "Documents")
    seen, uniq = set(), []
    for d in out:
        if str(d) not in seen:
            seen.add(str(d)); uniq.append(d)
    return uniq


def _documents_dir() -> Path:
    dirs = _documents_dirs()
    return next((d for d in dirs if d.exists()), dirs[0])


def _config_files() -> list[Path]:
    """客户端 config.json 的候选位置：「文档/LCEDA-Pro」（国际版 EasyEDA-Pro）下，
    Linux 另加 ~/.config 下的同名目录作兜底。只返回路径，不保证存在。"""
    out = [d / name / "config.json" for d in _documents_dirs() for name in ("LCEDA-Pro", "EasyEDA-Pro")]
    if sys.platform.startswith("linux"):
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        out += [config_home / name / "config.json" for name in ("LCEDA-Pro", "EasyEDA-Pro", "lceda-pro", "easyeda-pro")]
    return out


def locate_executable(explicit: str | None = None) -> str:
    """查找顺序：参数 → 环境变量 EASYBOARD_CLI → PATH → 系统默认安装位置
    （macOS App 包 / Windows Program Files 与注册表 / Linux 桌面入口与常见安装目录）。
    只接受存在且可执行的文件：官方压缩包手动解压后常忘记 chmod +x，跳过它继续找。"""
    candidates = [c for c in (explicit, os.environ.get("EASYBOARD_CLI")) if c]
    candidates += [p for p in (shutil.which(n) for n in CLI_NAMES) if p]
    if sys.platform == "darwin":
        candidates += _mac_candidates()
    elif os.name == "nt":
        candidates += _windows_candidates()
    elif sys.platform.startswith("linux"):
        candidates += _linux_candidates()
    for c in candidates:
        if _is_executable(c):
            return str(Path(c).expanduser())
    hint = ("Linux 上确认已安装专业版客户端且 `command -v lceda-pro` 有输出（发行版包、AUR lceda-pro-bin，"
            "或官方压缩包按其 install.sh 安装）；手动解压的先 chmod +x。" if sys.platform.startswith("linux") else "")
    raise EdaError("CLI_NOT_FOUND", "未找到嘉立创 EDA 专业版客户端（需 v4.1.70 以上），可用 --cli 或 EASYBOARD_CLI 指定可执行文件。" + hint)


SANDBOX_ENV = ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED")


def preflight() -> list[str]:
    """在启动编辑器前检查真实的本地权限，避免触发客户端权限弹窗。"""
    problems = []
    sandbox = [k for k in SANDBOX_ENV if os.environ.get(k)]
    if sandbox:
        # 沙箱外的已批准子进程也可能继承标记。用本地连接验证实际限制。
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen()
                with socket.create_connection(listener.getsockname(), timeout=2):
                    pass
        except OSError as exc:
            problems.append(f"无法连接本机回环（{', '.join(sandbox)}，{exc}），请申请本机编辑器连接权限")

    for cfg in _config_files():
        root = cfg.parent
        if not root.exists():
            continue
        logs = root / "logs"
        directory = logs if logs.is_dir() else root
        try:
            with tempfile.NamedTemporaryFile(prefix=".easyboard-write-test-", dir=directory):
                pass
        except OSError as exc:
            problems.append(f"无法写入客户端数据目录 {directory}（{exc}），请检查当前进程的目录授权")
        break
    return problems


def default_project_root() -> Path | None:
    """半离线 / 离线模式下客户端允许写入的第一个工程目录（config.json 的 APP_PROJECT_DIR）。
    可用环境变量 EASYBOARD_PROJECT_ROOT 指定。config.json 在「文档/LCEDA-Pro」（国际版 EasyEDA-Pro）下，
    三个平台相同，Linux 的「文档」按 XDG user-dirs 解析（中文系统常为 ~/文档）。"""
    if os.environ.get("EASYBOARD_PROJECT_ROOT"):
        return Path(os.environ["EASYBOARD_PROJECT_ROOT"]).expanduser()
    for cfg in _config_files():
        try:
            dirs = json.loads(cfg.read_text(encoding="utf-8")).get("APP_PROJECT_DIR") or []
        except (OSError, ValueError):
            continue
        if dirs:
            return Path(dirs[0]).expanduser()
    return None


def state_dir() -> Path:
    """本程序的状态目录（会话登记等）：macOS / Linux 为 ~/.cache/easyboard（Linux 尊重 XDG_CACHE_HOME），Windows 为 %LOCALAPPDATA%\\easyboard。"""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform.startswith("linux") and os.environ.get("XDG_CACHE_HOME"):
        base = Path(os.environ["XDG_CACHE_HOME"]).expanduser()
    else:
        base = Path.home() / ".cache"
    return base / "easyboard"


def _norm_path(p: str) -> str:
    q = os.path.normcase(os.path.abspath(os.path.expanduser(str(p))))
    return q


def _sessions_dir() -> Path:
    return state_dir() / "sessions"


def _remember_session(sid: str, path: str | None, kept: bool = False) -> None:
    d = _sessions_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}.json").write_text(json.dumps({"pid": os.getpid(), "path": path, "kept": kept}), encoding="utf-8")


def _forget_session(sid: str) -> None:
    try:
        (_sessions_dir() / f"{sid}.json").unlink()
    except OSError:
        pass


def _island_file(root: Path, pcb_uuid: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", pcb_uuid):
        raise ValueError("孤岛禁铺需要有效的 PCB UUID")
    return root / ".easyboard" / f"islands-{pcb_uuid}.json"


def no_pour_ids(pcb_uuid: str, root: Path) -> list[str]:
    """在本工程运行目录按 PCB 恢复工具创建的图元。旧版每轮的原生回读也可证明归属。"""
    path = _island_file(root, pcb_uuid)
    if path.is_file():
        ids = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(ids, list) or any(not isinstance(i, str) or not i for i in ids):
            raise ValueError(f"{path} 孤岛记录损坏")
        return ids
    found = set()
    for file in root.glob("*/steps/*_pcb_stitch.json"):
        report = file.parents[1] / "report.json"
        if not report.is_file():
            continue
        if json.loads(report.read_text(encoding="utf-8")).get("ids", {}).get("pcbUuid") != pcb_uuid:
            continue
        data = json.loads(file.read_text(encoding="utf-8"))
        for item in data.get("output", {}).get("noPourReadback", []):
            if (item["layer"] == 1 and item["ruleType"] == [7]
                    and item["name"] == "EasyBoard 孤岛禁铺" and item["id"]):
                found.add(item["id"])
    return sorted(found)


def remember_no_pour(pcb_uuid: str, ids: list[str], root: Path) -> None:
    path = _island_file(root, pcb_uuid)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(".tmp")
    try:
        pending.write_text(json.dumps(ids), encoding="utf-8")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def _session_record(sid: str) -> dict | None:
    try:
        return json.loads((_sessions_dir() / f"{sid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _proc_desc(pid) -> str:
    """进程在做什么（命令行里 easyboard 之后的部分）与已运行时间，写进 PROJECT_BUSY 提示，让人或模型看出这是正在跑的运行、不是遗留会话。
    只在 macOS / Linux 上读 ps；读不到返回空串。"""
    if os.name == "nt":
        return ""
    try:
        out = subprocess.run(["ps", "-o", "etime=", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    if not out:
        return ""
    etime, _, cmd = out.partition(" ")
    cmd = cmd.strip()
    i = cmd.find("easyboard")
    what = cmd[i:] if i >= 0 else cmd
    what = what.replace(str(Path.home()), "~")
    return f"{what[:120]}，已运行 {etime.strip()}"


def _pid_alive(pid) -> bool:
    """进程是否还在（跨平台，不需要第三方库）。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259          # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


@dataclass
class EdaCli:
    executable: str

    _checked = False

    @classmethod
    def find(cls, explicit: str | None = None) -> "EdaCli":
        if not cls._checked and not os.environ.get("EASYBOARD_SKIP_PREFLIGHT"):
            problems = preflight()
            if problems:
                raise EdaError("ENV_BLOCKED", "；".join(problems))
            cls._checked = True
        return cls(locate_executable(explicit))

    def _spawn(self, args: list[str], timeout_s: float):
        try:
            return subprocess.run([self.executable, *args], capture_output=True, text=True,
                                  timeout=timeout_s, encoding="utf-8", errors="replace")
        except PermissionError as e:
            raise EdaError("CLI_NOT_EXECUTABLE", f"{self.executable} 不可执行（{e.strerror or e}）"
                           + ("，手动解压安装的先 chmod +x" if sys.platform.startswith("linux") else "")) from e
        except OSError as e:
            hint = ("；Linux 上常见原因是缺运行库或没有图形会话（DISPLAY / WAYLAND_DISPLAY 未设置），"
                    "先在终端直接运行该文件看报错" if sys.platform.startswith("linux") else "")
            raise EdaError("CLI_LAUNCH_FAILED", f"无法启动 {self.executable}（{e.strerror or e}）{hint}") from e

    def run(self, args: list[str], timeout_s: float = 120) -> object:
        """执行一条 CLI 命令，返回响应的 value；ok 为 false 时抛出 EdaError。"""
        proc = self._spawn(args, timeout_s)
        line = next((ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")), None)
        if line is None:
            raise EdaError("NO_JSON", (proc.stdout + proc.stderr).strip()[:500] or f"exit {proc.returncode}")
        resp = json.loads(line)
        if not resp.get("ok"):
            err = resp.get("error") or {}
            raise EdaError(err.get("code", "UNKNOWN"), err.get("message", ""), resp)
        return resp.get("value")

    def version(self) -> str:
        proc = self._spawn(["--help"], 60)
        lines = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
        return next((ln for ln in lines if re.search(r"\d+\.\d+\.\d+", ln)), lines[0] if lines else "")

    def doctor(self) -> dict:
        return self.run(["doctor"])

    def sessions(self) -> list[dict]:
        return self.run(["session", "list"])

    def session(self, path: str | None = None, headless: bool = True, keep_open: bool = False,
                reuse_id: str | None = None) -> "Session":
        return Session(self, path, headless, keep_open, reuse_id)

    def claim(self, path: str | None) -> str | None:
        """打开工程前调用：清理本程序以前留下的僵尸会话，返回可复用的用户窗口会话 ID（没有则 None）。
        - 用户打开的窗口（origin user）打开着同一工程：复用，不关闭。
        - 命令行会话（origin cli）打开着同一工程：查登记——登记的进程已不在（失败或被终止的运行留下的）就关闭；
          进程还活着说明另一个 EasyBoard 运行正在用这个工程，报 PROJECT_BUSY，不去抢；没有登记的（来源不明）
          不擅自关闭，报 PROJECT_BUSY 并给出会话号，等待对应工程持有者释放。"""
        if not path:
            return None
        want = _norm_path(path)
        user, busy = None, []
        for x in self.sessions() or []:
            if x.get("status") != "alive" or not x.get("path") or _norm_path(x["path"]) != want:
                continue
            if x.get("origin") == "user":
                user = user or x["sessionId"]
                continue
            rec = _session_record(x["sessionId"])
            if rec and rec.get("kept") and not x.get("headless"):   # --show / --keep-open 故意留给用户看的窗口：当用户窗口复用
                user = user or x["sessionId"]
                continue
            if rec and not _pid_alive(rec.get("pid")):
                self.run(["session", "close", "--session", x["sessionId"], "--destroy"])
                _forget_session(x["sessionId"])
            elif rec:
                desc = _proc_desc(rec.get('pid'))
                busy.append(f"{x['sessionId']}（另一个 EasyBoard 运行正在用：进程 {rec.get('pid')}" + (f"，{desc}" if desc else "") + "）")
            else:
                busy.append(f"{x['sessionId']}（来源不明的命令行会话）")
        if busy:
            raise EdaError("PROJECT_BUSY", f"工程 {path} 正被其他会话使用：{'；'.join(busy)}。另一个 EasyBoard 运行在用就等它结束后重试，"
                           "不要去关它的会话；来源不明的会话保留，请由持有者确认并释放此工程。其他工程可继续。")
        return user

    def stale_sessions(self) -> list[dict]:
        """遗留的命令行会话：本程序登记过但进程已不在的，以及没有登记的无头命令行会话（后者供 doctor 提示，保留原状）。"""
        out = []
        for x in self.sessions() or []:
            if x.get("status") != "alive" or x.get("origin") != "cli":
                continue
            rec = _session_record(x["sessionId"])
            if rec and (_pid_alive(rec.get("pid")) or (rec.get("kept") and not x.get("headless"))):
                continue
            out.append({**x, "registered": bool(rec)})
        return out


class Session:
    """一个编辑器窗口。用 with 语句打开，退出时关闭（keep_open=True 时保留窗口）。

    只关闭本对象自己打开的会话，从不关闭用户打开的窗口。
    """

    def __init__(self, cli: EdaCli, path: str | None, headless: bool, keep_open: bool, reuse_id: str | None = None):
        self.cli, self.path, self.headless, self.keep_open = cli, path, headless, keep_open
        self.owned = False
        self.id: str | None = reuse_id  # 已有窗口打开了同一工程时直接复用，不另开、不关闭

    def __enter__(self) -> "Session":
        if self.id:
            return self
        args = ["open", "--headless", "true" if self.headless else "false"]
        if self.path:
            args[1:1] = ["--path", self.path]
        # 终端中断可能同时送到 Python 和打开窗口的 CLI。只在取得并登记本次 ID 期间延迟交付。
        try:
            if os.name == "posix":
                previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
                try:
                    self._open(args)
                finally:
                    signal.pthread_sigmask(signal.SIG_SETMASK, previous)
            else:
                self._open(args)
        except BaseException:
            # __enter__ 抛错时 Python 不调用 __exit__。只释放本次 open 明确返回的窗口。
            if self.id and self.owned:
                self._close_owned()
            raise
        return self

    def _open(self, args: list[str]) -> None:
        self.id = self.cli.run(args)["sessionId"]
        self.owned = True
        _remember_session(self.id, self.path, kept=self.keep_open and not self.headless)

    def __exit__(self, *exc) -> None:
        if self.id and self.owned and not self.keep_open:
            self._close_owned()

    def keep_visible(self) -> None:
        """预览成功后再保留本次打开的可见窗口，异常时照常释放。"""
        if self.owned:
            if self.headless:
                raise EdaError("HIDDEN_SESSION", "无法保留隐藏窗口作为可见预览")
            _remember_session(self.id, self.path, kept=True)
            self.keep_open = True

    def _close_owned(self) -> None:
        for attempt in range(2):          # 关闭失败重试一次；仍失败就保留登记，下次运行时清理
            try:
                self.cli.run(["session", "close", "--session", self.id, "--destroy"])
                _forget_session(self.id)
                break
            except EdaError:
                if attempt == 0:
                    import time
                    time.sleep(2)

    def invoke(self, script: str, args: dict | None = None, timeout_ms: int = 120000) -> object:
        """执行编辑器脚本。script 为 easyboard/eda/js 下的文件名（不含 .js）或脚本路径。"""
        path = Path(script) if script.endswith(".js") else JS_DIR / f"{script}.js"
        cmd = ["invoke", "--session", self.id, "--timeout", str(timeout_ms), "--code-file"]
        seconds = timeout_ms / 1000 + 30
        if args is None:
            return self.cli.run([*cmd, str(path)], timeout_s=seconds)
        # 4.1.126 的 --args 会在跨缓冲区时损坏多字节字符。由渲染端从 ASCII JSON 恢复参数。
        # 通过脚本文件传输也避免将整个 PCB 几何塞进系统命令行。
        data = json.dumps(args, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        literal = json.dumps(data, ensure_ascii=True)
        source = script_source(path)
        with tempfile.TemporaryDirectory(prefix="easyboard-invoke-") as directory:
            script_file = Path(directory) / "invoke.js"
            script_file.write_text("return await (async (__CLI__) => {\n" + source
                + "\n})(Object.create(__CLI__, {args: {value: JSON.parse(" + literal + ")}}));\n", encoding="utf-8")
            return self.cli.run([*cmd, str(script_file)], timeout_s=seconds)
