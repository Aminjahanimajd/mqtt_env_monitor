import json
from pathlib import Path
import tempfile
import unittest

from lab import campaign as c, reproduce, soak


class CampaignTests(unittest.TestCase):
    def test_fifo_bypass(self):
        jobs = [(0,False),(250,False),(500,True)]
        def pick(p, budget=2, now=500, streak=0):
            return c.choose([0,1,2],jobs,p,budget,now,streak)
        self.assertEqual(pick("reserve"),2)
        self.assertEqual(pick("reserve",3),0)
        self.assertEqual(pick("reserve",2,20000),0)
        self.assertEqual(pick("fifo"),0)
        self.assertEqual(pick("both",3),2)
        self.assertEqual(pick("wrr",3,500,3),0)
        self.assertEqual(pick("edf"),2)
        self.assertIsNone(c.choose([0],jobs,"both",1,500,1))

    def test_schedule_and_accounting(self):
        for p in c.POLICIES:
            jobs = c.workload(42,6)
            args = jobs,p,[3]*24,6000,"variable",42
            row,events = c.run(*args)
            self.assertEqual((row,events),c.run(*args))
            self.assertLessEqual(row["confirmed"],row["stored"])
            self.assertLessEqual(row["d2000"],row["alarms"])
            self.assertTrue(all(not(5000<=t<11000 or 14000<=t<15000) for _,t,*_ in events))
            self.assertEqual(row["attempts"],len(events))

    def test_clock_bounds(self):
        self.assertEqual(soak.clock_bounds(10,[15,16],20),
                         dict(stamps=[10,15,16,20],lower=-4,upper=5))
        for pair in (None,[5],[20,10],[3,40]):
            self.assertIsNone(soak.clock_bounds(10,pair,20))

    def test_tamper(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            artifact = root/"test"
            artifact.write_text("original")
            (root/"manifest.json").write_text(json.dumps(reproduce.manifest(root)))
            artifact.write_text("changed")
            with self.assertRaisesRegex(ValueError,"manifest"):
                reproduce.verify(root)


    def test_six_arm_order(self):
        from lab.ablation import factorial_design
        orders = factorial_design(648)
        self.assertEqual(len(orders),12)
        for order in orders:
            self.assertCountEqual(order,c.POLICIES)
        for column in zip(*orders):
            self.assertCountEqual(column,2*c.POLICIES)

    def test_gate_retry_only_on_transient_failure(self):
        import httpx
        from lab.live_cpu import checked_permission
        for reason,expected,count in [("ReadTimeout","idle",2),("invalid_runs","unknown",1)]:
            attempts = []
            def handler(req):
                attempts.append(req)
                if len(attempts)==1:
                    return httpx.Response(200,json=dict(mode="unknown",reason=reason))
                return httpx.Response(200,json=dict(mode="idle"))
            with httpx.Client(base_url="http://test",transport=httpx.MockTransport(handler)) as api:
                self.assertEqual(checked_permission(api,{}),expected)
            self.assertEqual(len(attempts),count)
