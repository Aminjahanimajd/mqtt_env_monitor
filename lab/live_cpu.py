"""Pi A CPU temperature, independent of the experiment publisher."""
import json
from pathlib import Path
from threading import Event
from time import monotonic, sleep, time_ns
from uuid import uuid4

import httpx
import paho.mqtt.client as mqtt


def temperature(zone=Path("/sys/class/thermal/thermal_zone0")):
    if (zone / "type").read_text().strip() != "cpu-thermal":
        raise ValueError("Expected Pi CPU thermal zone")
    value = int((zone / "temp").read_text()) / 1000
    if not -40 <= value <= 125:
        raise ValueError("Temperature outside sensor range")
    return value


def permission(api, diagnostics=None):
    if diagnostics is None:
        diagnostics = {}
    try:
        result = api.get("/api/live-state")
        result.raise_for_status()
        data = result.json()
        mode = data["mode"]
        diagnostics["gate"] = mode
        diagnostics["reason"] = data.get("reason")
        if mode in ("idle", "paused"):
            return mode
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as error:
        diagnostics["reason"] = type(error).__name__
        if isinstance(error, httpx.HTTPStatusError):
            diagnostics["status"] = error.response.status_code
    return "unknown"


def checked_permission(api, report):
    mode = permission(api,report)
    if mode=="unknown" and report.get("reason") in {
            "RemoteProtocolError","ReadError","ConnectError","ReadTimeout","ConnectTimeout"}:
        report["first_failure"] = report.pop("reason")
        mode = permission(api,report)
    return mode


def main():
    ready = Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    def connected(client, userdata, flags, reason, properties):
        if not reason.is_failure:
            ready.set()
    client.on_connect = connected
    client.on_disconnect = lambda *_: ready.clear()
    client.reconnect_delay_set(1, 10)
    client.connect_async("127.0.0.1", 28883, keepalive=15)
    client.loop_start()
    stream = "cpu-" + uuid4().hex
    previous = None
    sequence = 0
    try:
        with httpx.Client(base_url="http://127.0.0.1:28000", timeout=1.8, trust_env=False,
                          limits=httpx.Limits(max_keepalive_connections=0)) as api:
            while True:
                start = monotonic()
                report = dict(start_ns=time_ns(), stream=stream)
                mode = checked_permission(api, report) if ready.is_set() else "offline"
                report["gate_ms"] = round((monotonic()-start)*1000, 2)
                if mode == "idle":
                    sequence += 1
                    payload = dict(temperature=temperature(), stream_id=stream, sequence=sequence)
                    info = client.publish("live/pi-a/cpu", json.dumps(payload), qos=0, retain=False)
                    report["mqtt_rc"] = int(info.rc)
                    if info.rc != mqtt.MQTT_ERR_SUCCESS:
                        mode = "offline"
                print(json.dumps(dict(report, mode=mode, sequence=sequence, end_ns=time_ns())), flush=True)
                if mode != previous:
                    print(mode, "sequence", sequence, flush=True)
                    previous = mode
                sleep(max(0.5, start + 5 - monotonic()))
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
