from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

import httpx

from dashboard.main import live_gate
from dashboard.monitor import SensorMonitor
from lab.live_cpu import permission, temperature


class LiveTests(unittest.IsolatedAsyncioTestCase):
    def test_only_pi_cpu_millidegrees(self):
        with TemporaryDirectory() as folder:
            zone = Path(folder)
            (zone/"type").write_text("cpu-thermal\n")
            (zone/"temp").write_text("51608\n")
            self.assertEqual(temperature(zone), 51.608)
            (zone/"type").write_text("another sensor")
            with self.assertRaises(ValueError):
                temperature(zone)

    def test_topic_separation(self):
        for topic in ("sensor/temperature", "live/pi-a/cpu"):
            client = Mock()
            sensor = SensorMonitor() if topic.startswith("sensor") else SensorMonitor(topic)
            sensor._on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
            client.subscribe.assert_called_once_with(topic)

    async def test_recorder_gate(self):
        api = AsyncMock()
        req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(recorder_http=api)))
        for rows, expected in (([], "idle"), ([{"state":"completed"}], "idle"),
                               ([{"state":"running"}], "paused"), ([{}], "unknown"),
                               ([{"state":"unexpected"}], "unknown")):
            api.get.return_value = httpx.Response(200, json=rows, request=httpx.Request("GET","http://test"))
            self.assertEqual(await live_gate(req), expected)
        api.get.side_effect = httpx.ReadTimeout("offline")
        self.assertEqual(await live_gate(req), "unknown")

    def test_publisher_requires_explicit_idle(self):
        for code, mode, expected in ((200,"idle","idle"), (200,"paused","paused"),
                                     (200,"disabled","unknown"), (503,"idle","unknown")):
            transport = httpx.MockTransport(lambda req: httpx.Response(code,json={"mode":mode}))
            with httpx.Client(base_url="http://test",transport=transport) as api:
                self.assertEqual(permission(api), expected)
