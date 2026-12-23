"""Pi A CPU temperature, independent of the experiment publisher."""
import json
from pathlib import Path
from threading import Event
from time import monotonic, sleep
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


def permission(api):
    try:
        result = api.get("/api/live-state")
        result.raise_for_status()
        mode = result.json()["mode"]
        if mode in ("idle", "paused"):
            return mode
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        pass
    return "unknown"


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
        with httpx.Client(base_url="http://127.0.0.1:28000", timeout=2, trust_env=False) as api:
            while True:
                start = monotonic()
                mode = permission(api) if ready.is_set() else "offline"
                if mode == "idle":
                    sequence += 1
                    payload = dict(temperature=temperature(), stream_id=stream, sequence=sequence)
                    info = client.publish("live/pi-a/cpu", json.dumps(payload), qos=0, retain=False)
                    if info.rc != mqtt.MQTT_ERR_SUCCESS:
                        mode = "offline"
                if mode != previous:
                    print(mode, "sequence", sequence, flush=True)
                    previous = mode
                sleep(max(0.5, start + 5 - monotonic()))
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
