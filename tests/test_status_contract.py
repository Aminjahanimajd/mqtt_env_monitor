import asyncio
import unittest
from unittest.mock import patch

import httpx

from dashboard.main import QKD_STATUS_PATH, poll_qkd
from dashboard.monitor import QkdMonitor
from dashboard.qkd_mock import app
from dashboard.status_contract import read_status


class Contract(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://mock")
        self.addAsyncCleanup(self.client.aclose)
        self.addCleanup(setattr, app.state, "mode", app.state.mode)
        app.state.mode = "healthy"
        self.good = await self.client.get(QKD_STATUS_PATH)

    def reply(self, body, code=200, media="application/json"):
        return httpx.Response(code, json=body, request=self.good.request, headers={"content-type": media})

    async def test_required_fields_and_ranges(self):
        body = self.good.json()
        for field in body:
            with self.subTest(missing=field), self.assertRaises(ValueError):
                read_status(self.reply({k: v for k, v in body.items() if k != field}))
        for field, value in (("slave_SAE_ID", "other"), ("source_KME_ID", "other"),
                             ("master_SAE_ID", "other"), ("target_KME_ID", "other"),
                             ("key_size", 513), ("min_key_size", 257), ("max_key_size", 0),
                             ("max_SAE_ID_count", -1), ("max_key_per_request", False),
                             ("stored_key_count", "4"), ("stored_key_count", 65)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                read_status(self.reply({**body, field: value}))
        for response in (self.reply(body, 202), self.reply(body, media="text/html")):
            with self.assertRaises(ValueError):
                read_status(response)

    async def test_extension_is_not_forwarded(self):
        data = read_status(self.reply(dict(self.good.json(), status_extension={"vendor": 1})))
        self.assertEqual(data.model_dump(), {"stored_key_count": 42, "max_key_count": 64})

    async def test_outage_message(self):
        app.state.mode = "outage"
        response = await self.client.get(QKD_STATUS_PATH)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertTrue(response.json()["message"])

    async def test_poll_rejects_wrong_peer_then_recovers_empty(self):
        monitor = QkdMonitor()
        body = self.good.json()
        answers = iter([self.good, self.reply(dict(body, slave_SAE_ID="other", stored_key_count=7)),
                        self.reply(dict(body, stored_key_count=0))])
        snapshots = []

        async def sample(_):
            snapshots.append(monitor.snapshot())
            if len(snapshots) == 3:
                raise asyncio.CancelledError

        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: next(answers)),
                                    base_url="http://mock") as client:
            with patch("dashboard.main.sleep", sample), self.assertRaises(asyncio.CancelledError):
                await poll_qkd(client, monitor)
        self.assertEqual([s["state"] for s in snapshots], ["healthy", "unavailable", "empty"])
        self.assertTrue(snapshots[1]["key_data_stale"])
        self.assertEqual(snapshots[1]["keys"]["stored_key_count"], 42)
        self.assertFalse(snapshots[2]["key_data_stale"])
