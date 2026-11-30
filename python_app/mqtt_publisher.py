import json
import logging
import os
import random
import signal
from threading import Event
from uuid import uuid4

import paho.mqtt.client as mqtt


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    stop = Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.connect_async(os.getenv("MQTT_HOST", "localhost"), int(os.getenv("MQTT_PORT", "1883")))
    client.loop_start()
    stream_id = uuid4().hex
    sequence = 0
    try:
        while not stop.is_set():
            if client.is_connected():
                sequence += 1
                temperature = {"temperature": round(random.uniform(18.0, 30.0), 2),
                               "stream_id": stream_id, "sequence": sequence}
                device = {"device_id": f"sensor_{random.randint(1, 5)}", "network_id": "env_net_1"}
                for topic, payload in (("sensor/temperature", temperature), ("network/device", device)):
                    result = client.publish(topic, json.dumps(payload))
                    if result.rc == mqtt.MQTT_ERR_SUCCESS:
                        logging.info("Published to %s: %s", topic, payload)
            stop.wait(3)
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
