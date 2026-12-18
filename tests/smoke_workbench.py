"""Run four short experiments on the local Compose demo and verify their evidence."""

import argparse
import csv
from io import StringIO
import json
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


def check(condition, explanation):
    if not condition:
        raise AssertionError(explanation)


def exercise(base, output=None):
    base = base.rstrip("/")
    # Compose can publish the port before either Python service is ready.
    deadline = time.monotonic() + 30
    while True:
        try:
            with urlopen(f"{base}/api/runs", timeout=2) as response:
                check(isinstance(json.load(response), list), "Expected a recorder history list")
            break
        except OSError as error:
            if time.monotonic() >= deadline or (isinstance(error, HTTPError) and error.code < 500):
                raise
            time.sleep(0.3)
    for scenario in ("link", "service", "reserve", "normal"):
        rid = str(uuid4())
        url = f"{base}/api/runs/{rid}"
        body = json.dumps({"name": f"Validation · {scenario}", "scenario": scenario, "pair": "B",
                           "duration": 12, "interval": 1, "threshold": 8, "recorder_resources": True,
                           "minimum_messages": 10000 if scenario == "reserve" else 1}).encode()
        request = Request(url, body, {"Content-Type": "application/json"}, method="PUT")
        with urlopen(request, timeout=5) as response:
            check(json.load(response)["state"] == "running", "Recorder must start")
        with urlopen(request, timeout=5) as response:
            check(json.load(response)["id"] == rid, "Retry must return the original run")
        with urlopen(Request(url + "/mark", method="POST"), timeout=5) as response:
            check(response.status == 200, "Manual capture must be accepted")

        offline = False
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                with urlopen(url, timeout=4) as response:
                    report = json.load(response)
            except HTTPError as error:
                if error.code != 503 or scenario != "link":
                    raise
                offline = True
            else:
                if report["state"] == "completed":
                    break
            time.sleep(0.3)
        else:
            raise AssertionError("Timed out waiting for a completed run")

        summary = report["summary"]
        expected_check = "failed" if scenario == "reserve" else "passed"
        check(report["capture_test"]["result"] == expected_check, "Unexpected evidence assertion outcome")
        check((scenario == "link") == offline, "Evidence endpoint availability mismatched the fixture")
        check(summary["observed_probes"] == summary["expected_probes"] == 12, "Incomplete probe series")
        check(summary["mqtt_received"] > 0, "No real MQTT delivery observed")
        check(summary["mqtt_unnumbered"] == 0, "Expected numbered publisher messages")
        check(any(r["kind"] == "marker" and "sensor_state" in r for r in report["evidence"]),
              "The manual snapshot must include the sensor state")
        for row in report["evidence"]:
            if row["kind"] == "probe":
                check("recorder_memory_bytes" in row and "recorder_cpu_usec" in row, "Missing resource fields")
            if row["kind"] == "mqtt":
                check(0 <= row["received_elapsed_s"] < 12, "MQTT receipt falls outside the experiment")
        check(summary["unknown_probes"] == 0, "Unexpected transport or payload failure")
        for key, expected in (("buffered_probes", "link"), ("service_errors", "service"), ("low_reserve", "reserve")):
            check((summary[key] > 0) == (scenario == expected), f"{key} mismatch")
        check(report["optical_health"] == "unknown", "Optical health must remain unmeasured")
        with urlopen(url + "/export/json", timeout=4) as response:
            check(json.load(response) == report, "Archived JSON must match the run snapshot")
        with urlopen(url + "/export/csv", timeout=4) as response:
            raw_csv = response.read()
            rows = list(csv.DictReader(StringIO(raw_csv.decode())))
        if output:
            folder = output / rid
            folder.mkdir(parents=True)
            (folder / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            (folder / "report.csv").write_bytes(raw_csv)
        check(len(rows) == len(report["evidence"]), "CSV must contain every recorded observation")
        check(all(row["run_id"] == rid for row in rows), "Unexpected run in CSV")
        for row, original in zip(rows, report["evidence"], strict=True):
            if original["kind"] == "mqtt":
                check(float(row["received_elapsed_s"]) == original["received_elapsed_s"], "CSV receipt time drift")
        print(scenario, rid, summary, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    exercise(args.url, args.output)
