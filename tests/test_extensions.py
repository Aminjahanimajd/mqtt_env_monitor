from contextlib import closing
from collections import Counter
from datetime import datetime, UTC
import itertools
import sqlite3
import unittest

import httpx

from dashboard.monitor import KeyStatus, QkdMonitor
from dashboard.qkd_mock import app
from lab import ablation, resilience, soak, study_report
from lab.recorder_checks import paired


class StatusInterface(unittest.IsolatedAsyncioTestCase):
    async def test_empty_unknown_and_recovery(self):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://local")
        monitor = QkdMonitor()
        url="/api/v1/keys/demo-peer/status"
        async with client:
            try:
                for tick,mode in enumerate(("empty","outage","healthy")):
                    self.assertEqual((await client.put("/scenario",json={"mode":mode})).status_code,200)
                    response = await client.get(url)
                    status = None
                    if mode=="outage":
                        self.assertEqual(response.status_code,503)
                    else:
                        data=response.json()
                        self.assertEqual(set(data),{"source_KME_ID","target_KME_ID","master_SAE_ID",
                            "slave_SAE_ID","key_size","stored_key_count","max_key_count",
                            "max_key_per_request","max_key_size","min_key_size","max_SAE_ID_count"})
                        self.assertEqual(data["slave_SAE_ID"],"demo-peer")
                        self.assertLessEqual(data["min_key_size"], data["key_size"])
                        self.assertLessEqual(data["key_size"], data["max_key_size"])
                        self.assertEqual(response.headers["cache-control"],"no-store")
                        status=KeyStatus.model_validate(data)
                    monitor.observe(status, at=datetime.now(UTC), tick=tick, response_ms=1)
                    self.assertEqual(monitor.state,"unavailable" if mode=="outage" else mode)
                    self.assertEqual(monitor.snapshot()["key_data_stale"],mode=="outage")
                    if mode!="healthy":
                        self.assertEqual(monitor.snapshot()["keys"]["stored_key_count"],0)
                self.assertEqual(monitor.last_recovery_seconds,1)
                for other in ("other/status","demo-peer/enc_keys","demo-peer/dec_keys"):
                    self.assertEqual((await client.get("/api/v1/keys/"+other)).status_code,404)
            finally:
                app.state.mode="healthy"


class Scheduling(unittest.TestCase):
    def test_schedule(self):
        self.assertEqual(Counter(ablation.design()),Counter(list(itertools.permutations(ablation.ARMS))*2))
        self.assertEqual(ablation.design(),ablation.design())

    def test_isolate_priority_from_reservation(self):
        with closing(sqlite3.connect(":memory:")) as db:
            resilience.outbox(db)
            for i in [3,39,41]:
                resilience.enqueue(db,resilience.trace(i))
            self.assertEqual([resilience.head(db,p)[0] for p in ablation.ARMS],[3,39,39])
        budget=resilience.Budget("scarce")
        budget.left=2
        self.assertEqual([budget.allow(11,False,p) for p in ablation.ARMS],[True,True,False])
        self.assertTrue(all(budget.allow(11,True,p) for p in ablation.ARMS))

    def test_audit_rejects_mislabeled_priority(self):
        events=[dict(event="start",policy="priority",capacity=5,profile="scarce",t=0),
                dict(event="sample",t=1,n=3,alarm=False),dict(event="sample",t=10,n=39,alarm=True),
                dict(event="dispatch",t=11,n=3,left=1)]
        with self.assertRaisesRegex(ValueError,"queue discipline"):
            study_report.check_run(events)
        events[0]["policy"]="adaptive"
        del events[2]
        with self.assertRaisesRegex(ValueError,"reserve violated"):
            study_report.check_run(events)

    def test_overhead_pairing(self):
        off=dict(enabled=False,cpu_pct=2,peak_rss_mib=34,bytes=2,block=1)
        on=dict(off,enabled=True,cpu_pct=1,bytes=20)
        self.assertEqual(paired([on,off]),[dict(cpu_pct=-1,peak_rss_mib=0,bytes=18,block=1)])
        for rows in ([off],[off,off]):
            with self.assertRaises(ValueError):
                paired(rows)

    def test_soak_gaps_are_not_successes(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("""CREATE TABLE plan(start,slots); INSERT INTO plan VALUES(100,4);
              CREATE TABLE samples(slot,body);
              INSERT INTO samples VALUES(0,'{"api":"offline","throttle":null,"board_c":null,"available_kib":null}');""")
            result=soak.summarize(db,140)
            self.assertTrue(result["window_ended"])
            self.assertEqual((result["api_ok"],result["missed_slots"],result["unknown_flags"]),(0,3,1))
            self.assertFalse(soak.summarize(db,139)["window_ended"])
