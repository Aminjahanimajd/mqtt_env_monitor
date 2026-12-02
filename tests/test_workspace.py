import asyncio
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

from dashboard.main import app
from dashboard import workspace


class WorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = patch.dict(os.environ, {"EDGE_WORKSPACE": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://lab")
        self.addAsyncCleanup(self.client.aclose)

    async def preview(self, target="sensors/check.py", data=b"print(42)", **params):
        return await self.client.post("/api/workspace/preview", params={"path": target, **params}, content=data)

    async def apply(self, plan, data=b"print(42)", **params):
        return await self.client.put("/api/workspace/apply", content=data, params={
            "path": plan["path"], "expected": plan["expected"], "digest": plan["digest"], **params})

    async def test_preview_then_apply_and_retry(self):
        response = await self.preview()
        self.assertEqual(response.status_code, 200)
        plan = response.json()
        self.assertEqual(plan["operation"], "create")
        self.assertFalse((self.root / plan["path"]).exists())
        self.assertEqual((await self.apply(plan)).status_code, 200)
        self.assertEqual((await self.apply(plan)).json()["operation"], "unchanged")
        listed = (await self.client.get("/api/workspace/files")).json()
        self.assertEqual([entry["path"] for entry in listed["files"]], [plan["path"]])
        downloaded = await self.client.get("/api/workspace/download", params={"path": plan["path"]})
        self.assertEqual(downloaded.content, b"print(42)")
        self.assertIn("attachment", downloaded.headers["content-disposition"])

    async def test_stale_preview_and_changed_upload_preserve_existing_file(self):
        first = (await self.preview()).json()
        other = (await self.preview(data=b"updated")).json()
        self.assertEqual((await self.apply(first, b"changed after preview")).status_code, 409)
        self.assertEqual((await self.apply(other, b"updated")).status_code, 200)
        self.assertEqual((await self.apply(first)).status_code, 409)
        self.assertEqual((self.root / first["path"]).read_bytes(), b"updated")

    async def test_concurrent_different_applies_have_one_winner(self):
        plans = [(await self.preview(data=data)).json() for data in (b"one", b"two")]
        results = await asyncio.gather(self.apply(plans[0], b"one"), self.apply(plans[1], b"two"))
        self.assertEqual(sorted(r.status_code for r in results), [200,409])

    async def test_invalid_targets_missing_target_and_size_limit(self):
        for path in ("../file", "/file", "home/../file", "home//file", "win\\file", ".private", "C:dir"):
            with self.subTest(path=path):
                self.assertEqual((await self.preview(path)).status_code, 422)
        self.assertEqual((await self.preview(data=b"", existing=True)).status_code, 404)
        self.assertEqual((await self.preview(data=b"x" * (1024 * 1024 + 1))).status_code, 413)

    @unittest.skipUnless(os.name == "posix", "POSIX mode changes use a Linux workspace")
    async def test_stored_file_changes_permissions_without_reupload(self):
        plan = (await self.preview()).json()
        await self.apply(plan)
        executable = (await self.preview(data=b"", executable=True, existing=True)).json()
        self.assertEqual(executable["operation"], "permissions")
        response = await self.apply(executable, b"", executable=True, existing=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual((self.root / plan["path"]).stat().st_mode & 0o777, 0o750)

    @unittest.skipUnless(os.name == "posix", "advanced modes use a Linux workspace")
    async def test_advanced_modes_are_applied_exactly_as_previewed(self):
        for mode in ("0600", "0640", "0644", "0700", "0750", "0755"):
            target = f"tools/{mode}.py"
            plan = (await self.preview(target, mode=mode)).json()
            self.assertEqual(plan["mode"], mode)
            self.assertEqual((await self.apply(plan, mode=mode)).status_code, 200)
            self.assertEqual((self.root / target).stat().st_mode & 0o777, int(mode, 8))
        plan = (await self.preview("other", mode="0700")).json()
        self.assertEqual((await self.apply(plan, mode="0750")).status_code, 409)
        self.assertEqual((await self.preview(mode="0777")).status_code, 422)
        self.assertEqual((await self.preview(mode="0700", executable=False)).status_code, 422)

    @unittest.skipUnless(os.name == "posix", "symlink support")
    async def test_link_target_is_rejected(self):
        (self.root / "link").symlink_to("/tmp", target_is_directory=True)
        self.assertEqual((await self.preview("link/test.txt")).status_code, 422)

    async def test_preview_identifies_exact_destination_and_intent(self):
        plan = (await self.preview("a.py")).json()
        self.assertEqual((await self.apply({**plan, "path": "b.py"})).status_code, 409)
        if os.name == "posix":
            self.assertEqual((await self.apply(plan, executable=True)).status_code, 409)
        self.assertFalse(any(self.root.iterdir()))

    async def test_quota_and_reviewed_removal(self):
        with patch.object(workspace, "MAX_FILES", 1):
            plan = (await self.preview()).json()
            await self.apply(plan)
            self.assertEqual((await self.preview("extra.py")).status_code, 409)
            query = {"path": plan["path"]}
            removal = (await self.client.post("/api/workspace/preview-removal", params=query)).json()
            updated = (await self.preview(data=b"new")).json()
            await self.apply(updated, b"new")
            self.assertEqual((await self.client.delete("/api/workspace/file", params={
                **query, "expected": removal["expected"]})).status_code, 409)
            self.assertEqual((self.root / plan["path"]).read_bytes(), b"new")
            removal = (await self.client.post("/api/workspace/preview-removal", params=query)).json()
            self.assertEqual((await self.client.delete("/api/workspace/file", params={
                **query, "expected": removal["expected"]})).json(), {"removed": True})
            self.assertEqual((await self.preview("extra.py")).status_code, 200)

    async def test_slow_stream_releases_upload_slot(self):
        async def hold():
            yield b"start"
            await asyncio.sleep(0.1)
            yield b"end"

        with patch.object(workspace, "UPLOAD_SECONDS", 0.02, create=True):
            results = await asyncio.gather(*(self.preview(f"{n}.txt", data=hold()) for n in range(4)))
        self.assertEqual([r.status_code for r in results], [408] * 4)
        self.assertEqual((await self.preview()).status_code, 200)

    async def test_recipe_accepts_export_and_rejects_bad_data(self):
        for data, status in [(b'{"recipe":{"name":"Lab A","pair":"B"}}', 200),
                             (b'{"unexpected":true}', 422), (b'[]', 422), (b'\xff', 422)]:
            plan = (await self.preview("files/test.json", data=data)).json()
            await self.apply(plan, data)
            result = await self.client.get("/api/workspace/recipe", params={"path": plan["path"]})
            self.assertEqual(result.status_code, status)
            if status == 200:
                self.assertEqual(result.json()["pair"], "B")

    async def test_recovered_temp_files_and_empty_folders_do_not_accumulate(self):
        folder = self.root / "lab"
        folder.mkdir()
        orphan = folder / ".staging-orphan"
        orphan.write_bytes(b"partial")
        # A writer holding the workspace lock cannot race this cleanup.
        await self.client.get("/api/workspace/files")
        self.assertFalse(orphan.exists())
        plan = (await self.preview("lab/nested/record.txt")).json()
        await self.apply(plan)
        path = {"path": plan["path"]}
        removal = (await self.client.post("/api/workspace/preview-removal", params=path)).json()
        await self.client.delete("/api/workspace/file", params={**path, "expected": removal["expected"]})
        self.assertFalse(folder.exists())
