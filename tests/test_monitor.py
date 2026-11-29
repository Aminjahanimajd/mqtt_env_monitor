from datetime import UTC, datetime
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from dashboard.monitor import KeyStatus, QkdMonitor, SensorMonitor


NOW = datetime(2026, 11, 29, tzinfo=UTC)


class QkdMonitorTests(unittest.TestCase):
    def test_outage_retains_stale_keys_and_reports_one_recovery(self):
        monitor = QkdMonitor()
        keys = KeyStatus(stored_key_count=42, max_key_count=64)
        monitor.observe(keys, at=NOW, tick=1, response_ms=2.5)
        monitor.observe(None, at=NOW, tick=2, response_ms=None)
        monitor.observe(None, at=NOW, tick=3, response_ms=None)

        self.assertEqual(monitor.state, "unavailable")
        self.assertEqual(monitor.snapshot()["keys"]["stored_key_count"], 42)
        self.assertTrue(monitor.snapshot()["key_data_stale"])
        self.assertEqual(len(monitor.events), 2)

        monitor.observe(KeyStatus(stored_key_count=4, max_key_count=64), at=NOW, tick=5, response_ms=3)

        self.assertEqual(monitor.state, "low_keys")
        self.assertFalse(monitor.snapshot()["key_data_stale"])
        self.assertEqual(monitor.last_recovery_seconds, 3)
        self.assertEqual(monitor.events[0].recovery_seconds, 3)

    def test_first_success_does_not_claim_recovery_from_startup(self):
        monitor = QkdMonitor()
        monitor.observe(None, at=NOW, tick=1, response_ms=None)
        monitor.observe(KeyStatus(stored_key_count=8, max_key_count=64), at=NOW, tick=2, response_ms=5)

        self.assertEqual(monitor.state, "healthy")
        self.assertIsNone(monitor.last_recovery_seconds)

    def test_bad_count_is_rejected(self):
        for keys in (True, "4", -1, 65):
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                KeyStatus(stored_key_count=keys, max_key_count=64)


class SensorMonitorTests(unittest.TestCase):
    def test_malformed_messages_do_not_replace_latest_reading(self):
        monitor = SensorMonitor()
        with patch("dashboard.monitor.monotonic", return_value=3):
            for payload in (b'{"temperature":22.5}', b"[]", b'{"temperature":NaN}', bytes([255])):
                monitor._on_message(None, None, SimpleNamespace(payload=payload))
            result = monitor.snapshot()

        self.assertEqual(result["latest"]["temperature_c"], 22.5)
        self.assertEqual(len(result["history"]), 1)
        self.assertEqual(result["state"], "fresh")
        with patch("dashboard.monitor.monotonic", return_value=13):
            self.assertEqual(monitor.snapshot()["state"], "stale")


if __name__ == "__main__":
    unittest.main()
