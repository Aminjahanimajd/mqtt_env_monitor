"""Independently verify the published synthetic ledger summary."""

import csv
import unittest
from collections import defaultdict
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"


def load(name):
    with (DOCS / name).open(newline="", encoding="utf8") as stream:
        return list(csv.DictReader(stream))


class PairedEvidence(unittest.TestCase):
    def test_generated_tables(self):
        from lab.compare_paths import render

        self.assertEqual(render(), (DOCS / "path-counts.md").read_text(encoding="utf8"))

    def test_summary_from_trace(self):
        self.check_summary("paired")

    def test_paced_retry_trace(self):
        self.check_summary("audit")

    def test_subscription_aware_trace(self):
        self.check_summary("latest")

    def test_dual_trace(self):
        self.check_summary("dual")

    def test_split_trace(self):
        self.check_components("split")

    def test_distributed_split_trace(self):
        self.check_components("distributed")
        probes = load("distributed-clocks.csv")
        self.assertEqual([r["probe"] for r in probes], ["start", "1", "2", "3", "4", "5"])
        self.assertEqual(len({r["applied"] for r in probes}), 1)
        for row in probes:
            self.assertTrue(0 <= float(row["upper"]) - float(row["lower"]) <= 0.18)

    def check_components(self, prefix):
        self.check_summary(prefix)
        parts = load(f"{prefix}-copies.csv")
        indexed = {(r["run"], r["sequence"]): r for r in parts}
        self.assertEqual(len(indexed), 840)
        self.assertEqual(len(parts), 840)
        for row in load(f"{prefix}-trace.csv"):
            if row["policy"] == "split":
                item = indexed.pop((row["run"], row["sequence"]))
                self.assertEqual(
                    int(row["arrival_count"]),
                    int(item["primary"]) + int(item["standby"]),
                )
        self.assertFalse(indexed)

    def check_summary(self, prefix):
        grouped = defaultdict(list)
        for sample in load(f"{prefix}-trace.csv"):
            grouped[sample["run"], sample["policy"]].append(sample)
        rows = load(f"{prefix}-summary.csv")
        self.assertEqual(len(rows), 105)
        self.assertEqual(
            len({(r["block"], r["fault"], r["policy"]) for r in rows}), 105
        )
        for r in rows:
            with self.subTest(run=r["run"], policy=r["policy"]):
                sub = grouped.pop((r["run"], r["policy"]))
                self.assertEqual(len(sub), int(r["issued"]))
                self.assertEqual(
                    sorted(int(v["sequence"]) for v in sub), list(range(1, 25))
                )
                copies = [int(v["arrival_count"]) for v in sub]
                delays = [
                    int(v["confirmation_us"]) for v in sub if v["confirmation_us"]
                ]
                self.assertEqual(sum(v > 0 for v in copies), int(r["stored"]))
                self.assertEqual(
                    sum(max(0, v - 1) for v in copies), int(r["extra_arrivals"])
                )
                self.assertEqual(len(delays), int(r["confirmed"]))
                self.assertEqual(
                    sum(d <= 500000 for d in delays), int(r["within_500ms"])
                )
                self.assertEqual(len(sub) - len(delays), int(r["pending"]))
                self.assertEqual(
                    sum(int(v["attempts"]) for v in sub), int(r["attempts"])
                )
        self.assertFalse(grouped)

    def test_isolated_replay(self):
        import json

        trials = {
            r["run"]: r
            for r in load("paired-summary.csv")
            if r["policy"] == "durable" and int(r["pending"])
        }
        replay = json.loads((DOCS / "paired-replay.json").read_text())
        self.assertEqual(len(replay), len(trials))
        for item in replay:
            before = trials.pop(item["run"])
            self.assertEqual(item["stored_before"], int(before["stored"]))
            self.assertEqual(item["pending_before"], int(before["pending"]))
            self.assertEqual(item["confirmed_after"], item["stored_after"])
            self.assertEqual(item["issued"], int(before["issued"]))
            self.assertEqual(item["stored_after"], item["issued"])
        self.assertFalse(trials)
