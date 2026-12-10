import json
import unittest
from easyboard.digest import _route_job_notes


class RouteJobSummaryTest(unittest.TestCase):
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
