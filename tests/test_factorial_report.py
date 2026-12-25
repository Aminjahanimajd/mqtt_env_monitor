import unittest

from lab import factorial_report as report
from lab.soak import clock_bounds
from lab.study_report import check_run


class PhysicalReportTests(unittest.TestCase):
    def test_exact_paired_inference(self):
        self.assertEqual(report.confidence([0]*12)["p"],1)
        self.assertEqual(report.confidence([1]*12)["p"],2/4096)
        self.assertEqual(report.confidence([1,-1]*6)["effect_pp"],0)
        values = dict(zip(report.POLICIES,[2,6,5,8,1,7]))
        self.assertEqual(report.contrasts(values),(2,4,3,-1,7,1))

    def test_incomplete_block(self):
        with self.assertRaisesRegex(ValueError,"missing blocks"):
            report.compare([dict(repeat=1,policy="both")])

    def test_ack_deduplication_and_clock_tamper(self):
        stamp = clock_bounds(10,[12,13],14)
        events = [dict(event="sample",n=0,alarm=True),dict(event="dispatch",n=0,attempt=1),
                  dict(event="ack",n=0,t=2,at=2,clock_ns=stamp),
                  dict(event="ack",n=0,t=3,at=3,clock_ns=stamp)]
        result = report.extra(events)
        self.assertEqual(result["alarm_2000ms"],1)
        self.assertEqual(result["alarm_1500ms"],0)
        self.assertEqual(result["clock_windows"],2)
        stamp["lower"] = 0
        with self.assertRaisesRegex(ValueError,"clock mismatch"):
            report.extra(events)

    def test_detect_reserve_bypass_and_wrong_edf(self):
        events = [dict(event="start",policy="reserve",t=0,capacity=5,profile="scarce"),
                  dict(event="sample",n=0,t=0,alarm=False),
                  dict(event="sample",n=39,t=9.75,alarm=True),
                  dict(event="dispatch",n=39,t=11,left=3)]
        for policy in ("reserve","edf"):
            events[0]["policy"] = policy
            with self.assertRaisesRegex(ValueError,"queue discipline"):
                check_run(events,True)
        events[0]["policy"] = "both"
        events[-1]["n"]=0
        with self.assertRaisesRegex(ValueError,"queue discipline"):
            check_run(events,True)

