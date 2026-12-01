import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from dashboard.main import app


class RecorderGatewayTests(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limited_snapshot_propagates_retry_after(self):
        run_id = uuid4()

        def recorder(request):
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.path, f"/runs/{run_id}/mark")
            return httpx.Response(429, json={"detail": "Snapshot rate limited"}, headers={"Retry-After": "3"})

        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(recorder), base_url="http://recorder") as upstream,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://dashboard") as dashboard,
        ):
            with patch.object(app.state, "recorder_http", upstream, create=True):
                result = await dashboard.post(f"/api/runs/{run_id}/mark")

        self.assertEqual(result.status_code, 429)
        self.assertEqual(result.headers["Retry-After"], "3")
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        self.assertEqual(result.json(), {"detail": "Snapshot rate limited"})
