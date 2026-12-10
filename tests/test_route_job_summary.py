import json
import unittest
from easyboard.digest import _route_job_notes


class RouteJobSummaryTest(unittest.TestCase):
    def test_drc_zero_reports_failed_voltage_without_stopping_local_flow(self):
        import io
        from contextlib import redirect_stdout
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from easyboard.pipeline import RunLog
        from easyboard.digest import digest
        with TemporaryDirectory() as td, redirect_stdout(io.StringIO()) as output:
            log=RunLog(Path(td),"sim-test")
            with log.step("simulate") as step:
                step.update(advisory=True,summary="VBUS2 4.676 V")
            self.assertTrue(log.steps[0]["ok"])
            self.assertIn("⚠",output.getvalue())
            log.save("report.json",{"ok":True,"steps":log.steps,"pcbDrc":{"byCategory":{}},
                     "simulation":{"ok":False,"failed":["VBUS1 4.676 V","VBUS2 4.676 V"],"error":None}})
            summary=digest(log.dir)
            self.assertIn("流程完成，仿真有未通过项",summary.splitlines()[0])
            self.assertIn("VBUS1 4.676 V",summary)
            self.assertIn("VBUS2 4.676 V",summary)
            self.assertIn("0 个错误",summary)

    def test_placement_failure_points_to_the_current_run_footprints(self):
        from easyboard.digest import _details
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            run=Path(tmp);(run/"steps").mkdir()
            (run/"steps/24_check_pcb.json").write_text('{"output":{"rules":[]}}')
            prep=run/"steps/21_pcb_prepare.json"
            prep.write_text('{"output":{"footprints":{}}}')
            out=_details(run,{"name":"check_pcb","error":"P6b"})
            self.assertIn(str(prep),out[-1])
            self.assertIn("--stage placement",out[-1])

    def test_worker_failure_preserves_its_actual_cluster_and_exception(self):
        data={"status":{"jobId":"board","state":"failed"},
              "log":{"logs":[{"at":1000,"message":"board model ready"},
                             {"at":537000,"message":"535.5 cluster USB_DN2_DP no solution"},
                             {"at":630000,"message":"Cannot read properties of undefined (reading 'minComps')"}]}}
        lines=_route_job_notes("EXECUTION_ERROR: 多层板 ultra 布线未完成："+json.dumps(data,separators=(",",":")))
        self.assertIn("minComps",lines[0])
        self.assertIn("USB_DN2_DP",lines[-1])

    def test_real_activity_and_failures_survive_a_coarse_progress_value(self):
        rows=[{"at":1000,"message":"读取板模型 2%"},
              {"at":430000,"message":"432.5 net round 0 open RBIAS USB_DN2_DP"},
              {"at":433000,"message":"435.4 cluster RBIAS no solution"}]
        error="本次 ultra 作业未完成："+json.dumps({"jobId":"current","finalStatus":{"progress":20},"log":{"logs":rows}})
        self.assertIn("第 432 秒"," ".join(_route_job_notes(error)))
        self.assertIn("RBIAS USB_DN2_DP"," ".join(_route_job_notes(error)))
        self.assertIn("原生局部寻路无解的网络 RBIAS",_route_job_notes(error)[-1])
        self.assertEqual(_route_job_notes("没有启动该作业"),[])
    def test_incomplete_native_record_reports_decode_failure(self):
        text='作业未完成：{"jobId":"xyz",'
        self.assertIn("无法解析"," ".join(_route_job_notes(text)))
