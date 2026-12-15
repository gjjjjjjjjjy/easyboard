"""会话管理：只复用用户窗口；登记过、所属进程已不在的命令行会话（失败或被终止的运行留下的僵尸）自动关闭；
进程还活着的报 PROJECT_BUSY；来源不明的不擅自关闭。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from easyboard.eda import cli as ecli

PROJ = "/tmp/projects/demo/demo.eprj3"


class FakeCli(ecli.EdaCli):
    def __init__(self, sessions):
        super().__init__("/bin/false")
        self.list, self.closed = sessions, []

    def sessions(self):
        return self.list

    def run(self, args, timeout_s=120):
        if args[:2] == ["session", "close"]:
            self.closed.append(args[3])
            return {}
        if args[:1] == ["open"]:
            return {"sessionId": "new-1"}
        raise AssertionError(args)


def sess(sid, origin="cli", path=PROJ, status="alive", headless=True):
    return {"sessionId": sid, "origin": origin, "path": path, "status": status, "headless": headless}


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(ecli, "_sessions_dir", lambda: Path(self.tmp.name))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def register(self, sid, pid):
        (Path(self.tmp.name) / f"{sid}.json").write_text(json.dumps({"pid": pid, "path": PROJ}), encoding="utf-8")

    def test_editor_script_transports_unicode_as_data_and_removes_temporary_source(self):
        args = {"pages": ["端口1 开关"] * 300, "line": "\n\\\"🌱", "__proto__": "普通 JSON 键"}
        client = mock.Mock()
        inspected = []
        def inspect(cmd, timeout_s):
            self.assertNotIn("--args", cmd)
            path = Path(cmd[cmd.index("--code-file") + 1])
            src = path.read_text(encoding="utf-8")
            encoded = src.split("value: JSON.parse(", 1)[1].split(")}}));", 1)[0]
            self.assertTrue(encoded.isascii())
            self.assertEqual(json.loads(json.loads(encoded)), args)
            inspected.append(path)
            return {"wires": 185}
        client.run.side_effect = inspect
        s = ecli.Session(client, None, True, False, reuse_id="local-readback")
        self.assertEqual(s.invoke("draw_items", args), {"wires": 185})
        self.assertFalse(inspected[0].exists())

    def test_reuses_user_window_only(self):
        cli = FakeCli([sess("u1", origin="user", headless=False), sess("x", path="/tmp/other.eprj3")])
        self.assertEqual(cli.claim(PROJ), "u1")
        self.assertEqual(cli.closed, [])

    def test_closes_zombie_left_by_dead_process(self):
        self.register("z1", 999999)                              # 进程已不在
        cli = FakeCli([sess("z1"), sess("old", status="closed")])
        self.assertIsNone(cli.claim(PROJ))
        self.assertEqual(cli.closed, ["z1"])
        self.assertFalse((Path(self.tmp.name) / "z1.json").exists())

    def test_live_run_is_busy_not_stolen(self):
        self.register("r1", os.getpid())                         # 所属进程还活着
        cli = FakeCli([sess("r1")])
        # 进程描述来自 ps，沙箱里可能读不到：这里固定它，只核对提示的组成（2026-12-07 另一环境里因读不到 ps 而失败）
        with mock.patch.object(ecli, "_proc_desc", lambda pid: "easyboard build examples/x/spec.json，已运行 01:23"), \
                self.assertRaises(ecli.EdaError) as e:
            cli.claim(PROJ)
        self.assertEqual(e.exception.code, "PROJECT_BUSY")
        self.assertEqual(cli.closed, [])
        self.assertIn("另一个 EasyBoard 运行正在用", e.exception.message)   # 说清是正在跑的运行，不是遗留会话
        self.assertIn("easyboard build examples/x/spec.json，已运行 01:23", e.exception.message)   # 附上那个运行在做什么、跑了多久
        self.assertIn("不要去关它的会话", e.exception.message)
        with mock.patch.object(ecli, "_proc_desc", lambda pid: ""), self.assertRaises(ecli.EdaError) as e2:
            cli.claim(PROJ)                                                  # 读不到进程描述时照样报占用
        self.assertIn("另一个 EasyBoard 运行正在用：进程", e2.exception.message)

    def test_unknown_cli_session_not_closed(self):
        cli = FakeCli([sess("q1")])
        with self.assertRaises(ecli.EdaError) as e:
            cli.claim(PROJ)
        self.assertIn("来源不明", str(e.exception))
        self.assertEqual(cli.closed, [])
        stale = cli.stale_sessions()
        self.assertEqual([(x["sessionId"], x["registered"]) for x in stale], [("q1", False)])

    def test_doctor_fix_preserves_other_hosts_and_only_cleans_known_dead(self):
        from easyboard.eda.diagnose import _check_sessions
        self.register("ended", 999999)
        self.register("live", os.getpid())
        cli = FakeCli([sess("foreign", path="/tmp/foreign.eprj3"), sess("ended"), sess("live")])
        results = _check_sessions(cli, True)
        self.assertTrue(all(ok for ok, _ in results))
        self.assertEqual(cli.closed, ["ended"])
        self.assertIn("/tmp/foreign.eprj3", str(results))
        self.assertTrue((Path(self.tmp.name) / "live.json").exists())

    def test_doctor_reports_session_read_failure(self):
        from easyboard.eda.diagnose import _check_sessions
        cli = FakeCli([])
        with mock.patch.object(cli, "stale_sessions", side_effect=OSError("broken bridge")):
            [(ok, message)] = _check_sessions(cli, True)
        self.assertFalse(ok)
        self.assertIn("broken bridge", message)
        self.assertEqual(cli.closed, [])

    def test_session_registers_and_forgets(self):
        cli = FakeCli([])
        with cli.session(path=PROJ) as s:
            self.assertEqual(s.id, "new-1")
            self.assertEqual(json.loads((Path(self.tmp.name) / "new-1.json").read_text())["pid"], os.getpid())
        self.assertEqual(cli.closed, ["new-1"])
        self.assertFalse((Path(self.tmp.name) / "new-1.json").exists())

    def test_reused_window_is_never_closed(self):
        cli = FakeCli([])
        with cli.session(path=PROJ, keep_open=True, reuse_id="u1"):
            pass
        with cli.session(path=PROJ, reuse_id="u1"):              # 即使 keep_open 为假，复用的窗口也不关
            pass
        self.assertEqual(cli.closed, [])

    def test_kept_visible_window_is_reused_not_closed(self):
        (Path(self.tmp.name) / "v1.json").write_text(json.dumps({"pid": 999999, "path": PROJ, "kept": True}), encoding="utf-8")
        cli = FakeCli([sess("v1", headless=False)])
        self.assertEqual(cli.claim(PROJ), "v1")
        self.assertEqual(cli.closed, [])
        self.assertEqual(cli.stale_sessions(), [])

    @unittest.skipUnless(os.name == "posix", "终端进程组信号")
    def test_interrupt_during_open_releases_our_own_session(self):
        import signal
        class Interrupted(FakeCli):
            def run(self, args, timeout_s=120):
                if args[0] == "open":
                    signal.raise_signal(signal.SIGINT)
                return super().run(args, timeout_s)
        old = signal.pthread_sigmask(signal.SIG_BLOCK, set())
        cli = Interrupted([sess("foreign")])
        with self.assertRaises(KeyboardInterrupt):
            with cli.session(path=PROJ):
                self.fail("取消后停止，不能进入编辑")
        self.assertEqual(signal.pthread_sigmask(signal.SIG_BLOCK, set()), old)
        self.assertEqual(cli.closed, ["new-1"])
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    def test_unwritable_registry_releases_only_just_opened_window(self):
        cli = FakeCli([sess("foreign")])
        with mock.patch.object(ecli, "_sessions_dir", return_value=Path(self.tmp.name)/"file"):
            (Path(self.tmp.name)/"file").write_text("busy")
            with self.assertRaises(FileExistsError):
                with cli.session(path=PROJ):
                    self.fail("未登记不能继续改板")
        self.assertEqual(cli.closed, ["new-1"])

    def test_pid_alive(self):
        self.assertTrue(ecli._pid_alive(os.getpid()))
        self.assertFalse(ecli._pid_alive(None))
        self.assertFalse(ecli._pid_alive(999999))


class NoPourRecordTest(unittest.TestCase):
    """去孤岛禁止覆铜区按 PCB 记录图元 ID（按名称读回不可靠），下次补孔前、重新排布时据此删除。"""

    def test_remember_replace_and_clear(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ecli, "state_dir", lambda: Path(d)):
            self.assertEqual(ecli.no_pour_ids("pcbA", Path(d)), [])
            ecli.remember_no_pour("pcbA", ["r1", "r2"], Path(d))
            ecli.remember_no_pour("pcbB", ["r9"], Path(d))
            self.assertEqual(ecli.no_pour_ids("pcbA", Path(d)), ["r1", "r2"])
            ecli.remember_no_pour("pcbA", ["r3"], Path(d))                 # 新一轮替换旧记录
            self.assertEqual(ecli.no_pour_ids("pcbA", Path(d)), ["r3"])
            ecli.remember_no_pour("pcbA", [], Path(d))                     # 清掉
            self.assertEqual(ecli.no_pour_ids("pcbA", Path(d)), [])
            self.assertEqual(ecli.no_pour_ids("pcbB", Path(d)), ["r9"])    # 别的板不受影响


if __name__ == "__main__":
    unittest.main()
