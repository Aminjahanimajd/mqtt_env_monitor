import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import HTTPException
import httpx

from dashboard import recorder
from dashboard.monitor import SensorMonitor


def temperature(sensor, value):
    payload = f'{{"temperature":{value}}}'.encode()
    sensor._on_message(None, None, SimpleNamespace(payload=payload))


class RecorderTimingTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.sensor = SensorMonitor()
        self.client = AsyncMock()
        self.client.get.return_value = httpx.Response(200, json={"stored_key_count": 10, "max_key_count": 64})
        self.recorder = recorder.Recorder(":memory:", self.sensor, self.client)
        self.addCleanup(self.recorder.db.close)
        self.rid = uuid4()
        self.clock = 100.0
        for module in ("dashboard.monitor.monotonic", "dashboard.recorder.monotonic"):
            self.enterContext(patch(module, side_effect=lambda: self.clock))

    async def test_batch_preserves_receipt_times_and_excludes_arrivals_after_deadline(self):
        async def sleep(delay):
            target = self.clock + delay
            if target == 104:
                self.clock = 101
                temperature(self.sensor, 21)
                self.clock = 103
                temperature(self.sensor, 23)
            if target == 112:
                self.clock = 113
                temperature(self.sensor, 99)
            else:
                self.clock = target

        with patch("dashboard.recorder.asyncio.sleep", side_effect=sleep):
            self.recorder.start(str(self.rid), recorder.Recipe(interval=4, scenario="normal"))
            await self.recorder.task
        rows = self.recorder.report(str(self.rid))["evidence"]
        mqtt = [row for row in rows if row["kind"] == "mqtt"]
        self.assertEqual([row["temperature_c"] for row in mqtt], [21, 23])
        self.assertEqual([row["received_elapsed_s"] for row in mqtt], [1, 3])

    async def test_probe_write_failure_keeps_rolled_back_sensor_batch_for_final_flush(self):
        self.recorder.db.execute("""
            CREATE TRIGGER reject_probe BEFORE INSERT ON evidence
            WHEN json_extract(NEW.body, '$.kind') = 'probe'
            BEGIN SELECT RAISE(ABORT, 'test probe write failure'); END
        """)
        async def observe(*args, **kwargs):
            temperature(self.sensor, 21)
            return httpx.Response(200, json={"stored_key_count": 10, "max_key_count": 64})
        self.client.get.side_effect = observe
        self.recorder.start(str(self.rid), recorder.Recipe(scenario="normal"))
        with self.assertLogs(level="ERROR"):
            await self.recorder.task
        report = self.recorder.report(str(self.rid))
        self.assertEqual(report["state"], "interrupted")
        self.assertEqual(report["summary"]["mqtt_received"], 1)

    async def test_failed_final_flush_releases_recorder_and_marks_run_interrupted(self):
        self.recorder.db.execute("""
            CREATE TRIGGER reject_mqtt BEFORE INSERT ON evidence
            WHEN json_extract(NEW.body, '$.kind') = 'mqtt'
            BEGIN SELECT RAISE(ABORT, 'test sample write failure'); END
        """)
        async def observe(*args, **kwargs):
            temperature(self.sensor, 21)
            return httpx.Response(200, json={"stored_key_count": 10, "max_key_count": 64})
        self.client.get.side_effect = observe
        self.recorder.start(str(self.rid), recorder.Recipe(scenario="normal"))
        with self.assertLogs(level="ERROR"):
            await self.recorder.task
        self.assertIsNone(self.recorder.active)
        self.assertEqual(self.recorder.get(str(self.rid))["state"], "interrupted")

    async def test_uncommitted_terminal_update_blocks_new_runs_then_recovers_original_outcome(self):
        db = self.recorder.db
        attempts = []
        db.create_function("record_attempt", 0, lambda: attempts.append(self.clock))
        db.execute("""CREATE TRIGGER reject_terminal BEFORE UPDATE OF state ON runs
                      BEGIN SELECT record_attempt(); SELECT RAISE(ABORT, 'temporarily unavailable storage'); END""")
        rid, next_id = str(self.rid), uuid4()
        recipe = recorder.Recipe(interval=4, scenario="normal")
        async def advance(delay):
            self.clock += delay

        with (
            patch.object(recorder, "FINALIZE_RETRY_SECONDS", 0.05, create=True),
            patch.object(recorder.app.state, "recorder", self.recorder, create=True),
        ):
            ended = "2026-12-01T10:00:12+00:00"
            with (self.assertLogs(level="ERROR"), patch("dashboard.recorder.asyncio.sleep", side_effect=advance),
                  patch.object(recorder, "utc", return_value=ended)):
                self.recorder.start(rid, recipe)
                await self.recorder.task

            for operation in (lambda: self.recorder.start(str(next_id), recipe), self.recorder.history,
                              lambda: self.recorder.report(rid)):
                with self.assertRaises(HTTPException) as unavailable:
                    operation()
                self.assertEqual(unavailable.exception.status_code, 503)
            for action in (recorder.mark, recorder.cancel):
                with self.assertRaises(HTTPException) as unavailable:
                    await action(self.rid)
                self.assertEqual(unavailable.exception.status_code, 503)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 1)
            self.assertEqual(self.recorder.active, rid)
            self.assertEqual(db.execute("SELECT state FROM runs").fetchone()[0], "running")
            self.assertEqual(len(attempts), 1)
            async with asyncio.timeout(1):
                while len(attempts) < 2:
                    await asyncio.sleep(0.01)

            db.execute("DROP TRIGGER reject_terminal")
            async with asyncio.timeout(1):
                while self.recorder.active is not None:
                    await asyncio.sleep(0.01)
            result = self.recorder.report(rid)
            self.assertEqual(result["state"], "completed")
            self.assertEqual(result["ended"], ended)
            self.assertEqual(result["summary"]["observed_probes"], 3)
            self.assertEqual(self.recorder.start(str(next_id), recipe)["state"], "running")
            self.assertEqual((await recorder.cancel(next_id))["state"], "cancelled")

    async def test_cancel_during_terminal_write_failure_reports_unavailable_then_cancelled(self):
        db = self.recorder.db
        db.execute("""CREATE TRIGGER reject_terminal BEFORE UPDATE OF state ON runs
                      BEGIN SELECT RAISE(ABORT, 'temporarily unavailable storage'); END""")
        with (
            patch.object(recorder, "FINALIZE_RETRY_SECONDS", 0.05),
            patch.object(recorder.app.state, "recorder", self.recorder, create=True),
        ):
            request_received = asyncio.Event()
            async def block_probe(*args, **kwargs):
                request_received.set()
                await asyncio.Future()
            self.client.get.side_effect = block_probe
            self.recorder.start(str(self.rid), recorder.Recipe(scenario="normal"))
            await asyncio.wait_for(request_received.wait(), timeout=1)
            with self.assertLogs(level="ERROR"), self.assertRaises(HTTPException) as unavailable:
                await recorder.cancel(self.rid)
            self.assertEqual(unavailable.exception.status_code, 503)
            db.execute("DROP TRIGGER reject_terminal")
            async with asyncio.timeout(1):
                while self.recorder.active is not None:
                    await asyncio.sleep(0.01)
            self.assertEqual((await recorder.cancel(self.rid))["state"], "cancelled")

    async def test_manual_capture_rate_limit_only_reports_success_for_stored_snapshot(self):
        rid = str(self.rid)
        self.recorder.start(rid, recorder.Recipe(scenario="normal"))
        with patch.object(recorder.app.state, "recorder", self.recorder, create=True):
            try:
                self.assertTrue((await recorder.mark(self.rid))["marked"])
                with self.assertRaises(HTTPException) as error:
                    await recorder.mark(self.rid)
                self.assertEqual(error.exception.status_code, 429)
                self.clock += 1
                self.assertTrue((await recorder.mark(self.rid))["marked"])
                markers = [row for row in self.recorder.report(rid)["evidence"] if row["kind"] == "marker"]
                self.assertEqual(len(markers), 2)
            finally:
                await recorder.cancel(self.rid)
