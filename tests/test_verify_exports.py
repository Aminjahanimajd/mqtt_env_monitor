import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from lab.verify_exports import verify


class VerificationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / str(uuid4())
        self.folder.mkdir()
        (self.folder/"manifest.json").write_text(json.dumps({"id": self.folder.name}))
        for fmt in ("csv", "json"):
            (self.folder/("report."+fmt)).write_bytes(fmt.encode())

    def test_detects_extra_byte(self):
        def fetch(path, limit):
            return (path.split("/")[-1].encode()+b"!")[:limit]
        self.assertEqual([row["check"] for row in verify(self.root, fetch)], ["different"]*2)

    def test_records_failure_and_continues(self):
        def fetch(path, limit):
            if path.endswith("/json"):
                raise TimeoutError
            return b"csv"
        self.assertEqual([row["check"] for row in verify(self.root, fetch)], ["TimeoutError","ok"])

    def test_rejects_mixed_folders_before_contact(self):
        (self.folder/"manifest.json").write_text(json.dumps({"id": str(uuid4())}))
        with self.assertRaises(ValueError):
            verify(self.root, self.fail)
