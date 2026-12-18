import unittest
from unittest.mock import patch

import httpx
from lab.run import wait_for_api

from lab.analyze import reconcile, recovery, resources


def receipt(stream, number, at=1):
    return dict(kind="mqtt", stream_id=stream, sequence=number, received_elapsed_s=at)


def sent(stream, number, at=1):
    return dict(event="accepted", stream=stream, sequence=number, seconds=at)


class LabTests(unittest.TestCase):
    @patch("lab.run.sleep")
    def test_api_cold_start(self, sleep):
        codes = iter([None, 503, 200])

        def serve(request):
            code = next(codes)
            if code is None:
                raise httpx.RemoteProtocolError("starting")
            return httpx.Response(code, json=[])

        with httpx.Client(base_url="http://test", transport=httpx.MockTransport(serve)) as api:
            wait_for_api(api)
        self.assertEqual(sleep.call_count, 2)

    def test_api_unreachable(self):
        transport = httpx.MockTransport(lambda req: httpx.Response(503))
        with httpx.Client(base_url="http://test", transport=transport) as api:
            with self.assertRaises(RuntimeError):
                wait_for_api(api, timeout=0)

    def test_loss_at_edges_duplicate_and_restart(self):
        events = [sent("a", i) for i in range(1,5)] + [sent("b", 1)]
        rows = [receipt("a", 3), receipt("a", 2), receipt("a", 2), receipt("b", 1)]
        counts = reconcile(events, rows)
        self.assertEqual(counts["missing_ids"], [("a", 1), ("a", 4)])
        self.assertEqual(counts["matched"], 3)
        self.assertEqual(counts["matched_pct"], 60)
        self.assertEqual(counts["duplicate_receipts"], 1)

    def test_no_accepted_sends_has_no_delivery_ratio(self):
        counts = reconcile([{"event":"skipped"}, {"event":"rejected"}, {"event":"late"}],
                           [receipt("foreign", 1)])
        self.assertIsNone(counts["matched_pct"])
        self.assertEqual(counts["unexpected_receipts"], 1)
        self.assertEqual(counts["missing"], 0)
        self.assertEqual((counts["skipped"], counts["rejected"], counts["late"]), (1,1,1))

    def test_recovery_excludes_pre_fault_readings_and_foreign_streams(self):
        events = [sent("a", 1), dict(event="before_marker", seconds=91.0),
                  dict(event="restore", seconds=91.01), sent("a", 2, 91.2)]
        rows = [dict(kind="marker", elapsed_s=32), receipt("a", 1, 32.01),
                receipt("foreign", 2, 32.02), receipt("a", 2, 32.25)]
        self.assertEqual(recovery(events, rows), (0.239, 0.251))
        self.assertEqual(recovery(events, rows[:-1]), (None, None))
        self.assertEqual(recovery(events, rows[1:]), (None, None))

    def test_resource_deltas_and_counter_reset(self):
        first = dict(elapsed_s=1, recorder_cpu_usec=9000000, recorder_memory_bytes=2**20)
        last = dict(elapsed_s=3, recorder_cpu_usec=10000000, recorder_memory_bytes=2**21)
        self.assertEqual(resources([first, last]), dict(cpu_one_core_pct=50, peak_mib=2))
        self.assertIsNone(resources([first, {**last, "recorder_cpu_usec":1}])["cpu_one_core_pct"])
        self.assertEqual(resources([]), dict(cpu_one_core_pct=None, peak_mib=None))
