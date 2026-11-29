"""Exercise the demo through its HTTP API after Docker Compose starts it."""

import argparse
import csv
import io
import json
from time import monotonic, sleep
from urllib.request import Request, urlopen


def check(condition, description):
    if not condition:
        raise RuntimeError(description)


def run(base_url):
    def request(path, payload=None):
        kwargs = {}
        if payload is not None:
            kwargs = {
                "data": json.dumps(payload).encode(),
                "headers": {"Content-Type": "application/json"},
                "method": "PUT",
            }
        with urlopen(Request(base_url + path, **kwargs), timeout=3) as response:
            return response.read()

    def wait_for(predicate, description):
        deadline = monotonic() + 15
        while monotonic() < deadline:
            try:
                view = json.loads(request("/api/overview"))
            except OSError:
                sleep(0.3)
                continue
            if predicate(view):
                return view
            sleep(0.3)
        raise RuntimeError("Timed out waiting for " + description)

    wait_for(lambda view: view["sensor"]["state"] == "fresh", "an MQTT reading")
    latest = json.loads(request("/api/readings/latest"))["latest"]
    check(latest and latest["received_at"], "Latest reading must include its reception time.")

    def set_scenario(mode, state):
        request("/api/demo/scenario", {"mode": mode})
        return wait_for(lambda view: view["qkd"]["state"] == state, state)

    set_scenario("healthy", "healthy")
    try:
        low = set_scenario("low_keys", "low_keys")
        check(low["qkd"]["keys"]["stored_key_count"] == 4, "Expected four keys in the low-key scenario.")
        outage = set_scenario("outage", "unavailable")
        check(outage["qkd"]["key_data_stale"], "Last known keys must be marked stale.")
        check(outage["qkd"]["keys"]["stored_key_count"] == 4, "Last known key count should be retained.")
        check(outage["sensor"]["state"] == "fresh", "MQTT readings should keep arriving.")
    finally:
        recovered = set_scenario("healthy", "healthy")

    check(not recovered["qkd"]["key_data_stale"], "Recovered status must be fresh.")
    rows = list(csv.DictReader(io.StringIO(request("/api/events.csv").decode())))
    check(
        [row["state"] for row in rows[-3:]] == ["low_keys", "unavailable", "healthy"],
        "CSV should record the last three transitions in order.",
    )
    recovery = rows[-1]["recovery_seconds"]
    check(recovery and float(recovery) >= 0, "Recovery should record an elapsed time.")
    print("MQTT, QKD scenario transitions, stale status, recovery and CSV export passed.")
    print("Observed outage interval in this run:", recovery, "s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    run(parser.parse_args().url.rstrip("/"))
