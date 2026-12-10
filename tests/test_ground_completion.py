import unittest
from easyboard.pipeline import ground_opens_before_stitch,final_stitch_drc


def native(net):
    return {"name":net,"list":[{"net":net,"explanation":{"errData":{"errorType":"No Connection"}}}]}


class GroundCompletionTests(unittest.TestCase):
    def test_only_main_ground_opens_continue_to_the_existing_copper_completion_step(self):
        err=[{"name":"Connection Error","list":[native("GND")]}]
        self.assertTrue(ground_opens_before_stitch(err,"GND"))
        for fault in [[],None,[{"name":"Connection Error","list":[]}],
                      [{"name":"Connection Error","list":[native("GND"),native("RESET")]}],
                      [{"name":"Clearance Error","list":[native("GND")]}],
                      [{"name":"Connection Error","list":[{"name":"GND","list":[{"net":"GND"}]}]}]]:
            self.assertFalse(ground_opens_before_stitch(fault,"GND"))

    def test_only_an_actual_empty_drc_result_means_zero(self):
        self.assertEqual(final_stitch_drc({"groups":[],"violationCount":0}),{"byCategory":{}})
        self.assertEqual(final_stitch_drc({"groups":[{"name":"Connection Error","count":4}],"violationCount":4}),{"byCategory":{"Connection Error":4}})
        for bad in [None,{},{"groups":[],"violationCount":1},{"error":"offline","groups":[]}]:
            self.assertIn("error",final_stitch_drc(bad))
