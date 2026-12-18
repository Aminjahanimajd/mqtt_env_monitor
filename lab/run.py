"""Run on the publisher host. Reach both services through local loopback forwards."""
import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import platform
from threading import Event, Lock
from time import monotonic, sleep
from uuid import uuid4

import httpx
import paho.mqtt.client as mqtt

CASES = ("normal", "link", "service", "reserve", "telemetry")


def wait_until(target):
    sleep(max(0, target - monotonic()))


def wait_for_api(api, timeout=60):
    """Retry only the read-only readiness check, never a measured operation."""
    deadline = monotonic() + timeout
    while True:
        try:
            response = api.get("/api/runs")
            if response.status_code not in (502, 503, 504):
                response.raise_for_status()
                response.json()
                return
        except httpx.TransportError:
            pass
        if monotonic() >= deadline:
            raise RuntimeError("Recorder API unavailable. Check B and the API tunnel.")
        sleep(1)


def experiment(options, case, repeat):
    rid = str(uuid4())
    folder = options.output / rid
    folder.mkdir(parents=True)
    stream = uuid4().hex
    duration = options.duration
    url = "/api/runs/" + rid
    recipe = dict(name=f"Bench {case} {repeat}", duration=duration, interval=1,
                  scenario="normal" if case == "telemetry" else case, recorder_resources=True)
    meta = dict(id=rid, case=case, repeat=repeat, recipe=recipe, stream=stream,
                environment=options.environment, transport=options.transport, version=options.version,
                sender_os=platform.system(), architecture=platform.machine(), python=platform.python_version(),
                runner_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                period_s=1, first_tick_s=1, last_tick_s=duration-3,
                planned_fault_s=None if case == "normal" else [duration//3, 2*duration//3])
    (folder / "manifest.json").write_text(json.dumps(meta, indent=2))
    print(case, repeat, rid, flush=True)
    ready = Event()
    lock = Lock()
    origin = monotonic()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    with (folder / "sender.jsonl").open("x", encoding="utf-8") as log, httpx.Client(
            base_url=f"http://127.0.0.1:{options.api_port}", timeout=3, trust_env=False) as api:
        def record(event, **fields):
            with lock:
                row = dict(id=rid, stream=stream, event=event, seconds=monotonic()-origin,
                           utc=datetime.now(timezone.utc).isoformat(), **fields)
                print(json.dumps(row), file=log, flush=True)

        def connected(client, userdata, flags, reason, properties):
            record("connect", success=not reason.is_failure)
            if not reason.is_failure:
                ready.set()

        def disconnected(*args):
            ready.clear()
            record("disconnect")

        def connect():
            client.connect("127.0.0.1", options.mqtt_port, keepalive=15)
            client.loop_start()
            if not ready.wait(5):
                raise RuntimeError("MQTT connection unavailable")

        def disconnect():
            client.disconnect()
            client.loop_stop()
            ready.clear()

        client.on_connect = connected
        client.on_disconnect = disconnected
        started = False
        try:
            wait_for_api(api)
            connect()
            api.put(url, json=recipe).raise_for_status()
            started = True
            start = monotonic()
            record("start", anchor=start-origin)
            while True:
                probes = api.get(url).raise_for_status().json()["evidence"]
                if any(p["kind"] == "probe" and p["broker"] == "connected" for p in probes):
                    break
                if monotonic()-start > 0.9:
                    raise RuntimeError("Recorder MQTT not ready before first tick")
                sleep(0.05)
            sequence = 0
            for tick in range(1, duration-2):
                wait_until(start+tick)
                if case == "telemetry" and tick == duration//3:
                    record("pause")
                    disconnect()
                if case == "telemetry" and tick == 2*duration//3:
                    # Marker and receipt both use B's monotonic clock. Bracket the marker on A.
                    record("before_marker")
                    api.post(url+"/mark").raise_for_status()
                    record("restore")
                    connect()
                record("tick", tick=tick)
                if monotonic()-start-tick >= 1:
                    record("late", tick=tick)
                elif not ready.is_set():
                    record("skipped", tick=tick)
                else:
                    sequence += 1
                    data = dict(stream_id=stream, sequence=sequence, temperature=20+tick%10/10)
                    record("attempt", tick=tick, sequence=sequence)
                    info = client.publish("sensor/temperature", json.dumps(data), qos=0)
                    record("accepted" if info.rc == mqtt.MQTT_ERR_SUCCESS else "rejected",
                           tick=tick, sequence=sequence, rc=int(info.rc))
                try:
                    response = api.get(url)
                    record("read", tick=tick, status=response.status_code)
                except httpx.RequestError as exc:
                    record("read", tick=tick, status=type(exc).__name__)
            wait_until(start+duration+0.2)
            for _ in range(20):
                response = api.get(url)
                if response.status_code == 200 and response.json()["state"] != "running":
                    break
                sleep(0.5)
            else:
                raise RuntimeError("Recorder did not finish")
            started = False
            for fmt in ("json", "csv"):
                raw = api.get(url+"/export/"+fmt).raise_for_status().content
                (folder / ("report."+fmt)).write_bytes(raw)
            report = json.loads((folder/"report.json").read_bytes())
            rows = list(csv.DictReader(StringIO((folder/"report.csv").read_text())))
            if report != response.json() or len(rows) != len(report["evidence"]) or any(
                    row["run_id"] != rid for row in rows):
                raise RuntimeError("Inconsistent exports")
            record("end", state=report["state"])
        except BaseException as exc:
            record("aborted", reason=type(exc).__name__)
            if started:
                try:
                    record("cancel", status=api.post(url+"/cancel").status_code)
                except httpx.RequestError:
                    record("cancel_unconfirmed")
            raise
        finally:
            disconnect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=int, default=28000)
    parser.add_argument("--mqtt-port", type=int, default=28883)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--environment", required=True, help="Hardware and OS labels without hostnames")
    parser.add_argument("--transport", required=True)
    parser.add_argument("--duration", choices=[12,24,48], type=int, default=48)
    parser.add_argument("--repeat", type=int, choices=range(1,11), default=1)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    options = parser.parse_args()
    for repeat in range(1, options.repeat+1):
        for case in options.cases:
            experiment(options, case, repeat)
