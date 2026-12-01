from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from fastapi import HTTPException
from pydantic import ValidationError

from dashboard.monitor import SensorMonitor
from dashboard.recorder import Recorder, Recipe, delivery_counts, local_resources, middle


class RecorderTests(TestCase):
    def test_full_history_page_loads_with_one_query_and_retains_latest_100(self):
        recorder = Recorder(":memory:", None, None)
        self.addCleanup(recorder.db.close)
        recipe = Recipe().model_dump_json()
        with recorder.db:
            recorder.db.executemany("INSERT INTO runs VALUES(?,?,?,'completed',?)",
                                    [(str(i), recipe, "start", "end") for i in range(150)])
        statements = []
        recorder.db.set_trace_callback(statements.append)
        history = recorder.history()
        self.assertEqual([row["id"] for row in history], [str(i) for i in range(149, 49, -1)])
        self.assertEqual(history[0]["recipe"], Recipe().model_dump())
        self.assertEqual(len(statements), 1)

    def test_orphan_run_keeps_evidence_and_is_marked_interrupted(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.db"
            recorder = Recorder(path, None, None)
            with recorder.db:
                recorder.db.execute("INSERT INTO runs VALUES(?,?,?,'running',NULL)",
                                    ("run", Recipe().model_dump_json(), "2026-11-30T10:00:00+00:00"))
                recorder.db.execute("INSERT INTO evidence(run,body) VALUES(?,?)", ("run", '{"kind":"marker"}'))
            recorder.db.close()
            reopened = Recorder(path, None, None)
            try:
                report = reopened.report("run")
                self.assertEqual(report["state"], "interrupted")
                self.assertEqual(report["capture_test"]["result"], "incomplete")
                self.assertEqual(report["evidence"], [{"kind": "marker"}])
                self.assertEqual(report["summary"]["expected_probes"], 12)
                self.assertEqual(reopened.start("run", Recipe())["state"], "interrupted")
                with self.assertRaises(HTTPException) as conflict:
                    reopened.start("run", Recipe(pair="B"))
                self.assertEqual(conflict.exception.status_code, 409)
            finally:
                reopened.db.close()

    def test_numbering_handles_restart_duplicates_and_out_of_order_delivery(self):
        rows = [{"kind":"mqtt", "stream_id":stream, "sequence":n}
                for stream, n in [("a",7),("a",10),("a",8),("a",8),("b",1),(None,None)]]
        self.assertEqual(delivery_counts(rows), {"mqtt_received":6, "mqtt_duplicates":1, "mqtt_unnumbered":1,
                                                "mqtt_missing_within_observed_sequences":1})

    def test_bounded_buffer_reports_overflow_and_cursor_removes_duplicates(self):
        sensor = SensorMonitor()
        cursor = sensor.cursor()
        for _ in range(70):
            sensor._on_message(None, None, SimpleNamespace(payload=b'{"temperature":20}'))
        end, readings, lost, _ = sensor.read_since(cursor)
        self.assertEqual((end, len(readings), lost), (70, 60, 10))
        self.assertEqual(sensor.read_since(end)[1:3], ([], 0))

    def test_optional_resource_measurements_can_be_unavailable(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(local_resources(root)["recorder_cpu_usec"])
            (root / "cpu.stat").write_text("usage_usec 83\nuser_usec 70\n")
            (root / "memory.current").write_text("10240\n")
            self.assertEqual(local_resources(root), {"recorder_cpu_usec":83, "recorder_memory_bytes":10240})

    def test_recipe_rejects_unsupported_settings_and_defines_phase_boundaries(self):
        for kwargs in ({"interval":0}, {"duration":50000}, {"threshold":True}, {"unknown":1}, {"name":"  "}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValidationError):
                Recipe(**kwargs)
        self.assertTrue(middle(4,12))
        self.assertFalse(middle(8,12))
