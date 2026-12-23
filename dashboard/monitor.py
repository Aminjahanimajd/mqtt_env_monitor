"""Bounded observations for one running demo session."""

from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
import json
import logging
from math import isfinite
import re
from threading import Lock
from time import monotonic

import paho.mqtt.client as mqtt
from pydantic import BaseModel, Field, model_validator


SENSOR_TOPIC = "sensor/temperature"
SENSOR_STALE_AFTER_SECONDS = 10
LOW_KEYS_THRESHOLD = 8
HISTORY_LIMIT = 60
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Reading:
    temperature_c: float
    received_at: datetime
    received_tick: float
    stream_id: str | None
    sequence: int | None

    def snapshot(self):
        return {"temperature_c": self.temperature_c, "received_at": self.received_at,
                "stream_id": self.stream_id, "sequence": self.sequence}


class SensorMonitor:
    def __init__(self, topic=SENSOR_TOPIC):
        self.topic = topic
        self._lock = Lock()
        self._readings = deque(maxlen=HISTORY_LIMIT)
        self._total = 0
        self._broker_state = "connecting"

    def connect(self, host: str, port: int):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_connect_fail = self._on_connect_fail
        client.on_message = self._on_message
        client.connect_async(host, port)
        client.loop_start()
        return client

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self._on_connect_fail(client, userdata)
            return

        client.subscribe(self.topic)
        with self._lock:
            self._broker_state = "connected"

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self._on_connect_fail(client, userdata)

    def _on_connect_fail(self, client, userdata):
        with self._lock:
            self._broker_state = "disconnected"

    def _on_message(self, client, userdata, message):
        try:
            payload = json.loads(message.payload)
            value = payload["temperature"]
            if type(value) not in (int, float) or not isfinite(value):
                raise ValueError("Expected a finite number")
        except (KeyError, ValueError, TypeError, OverflowError):
            LOGGER.debug("Ignored an invalid temperature message")
            return

        stream_id = payload.get("stream_id")
        sequence = payload.get("sequence")
        if (not isinstance(stream_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", stream_id)
                or type(sequence) is not int or not 1 <= sequence <= (1 << 53) - 1):
            stream_id = sequence = None
        with self._lock:
            reading = Reading(float(value), datetime.now(UTC), monotonic(), stream_id, sequence)
            self._readings.append(reading)
            self._total += 1

    def cursor(self):
        with self._lock:
            return self._total

    def read_since(self, cursor):
        with self._lock:
            count = self._total - cursor
            retained = min(count, len(self._readings))
            readings = list(self._readings)[-retained:] if retained else []
            return self._total, readings, count - retained, self._broker_state

    def snapshot(self):
        with self._lock:
            readings = list(self._readings)
            broker_state = self._broker_state
            tick = readings[-1].received_tick if readings else None

        if tick is None:
            state = "waiting"
        elif monotonic() - tick >= SENSOR_STALE_AFTER_SECONDS:
            state = "stale"
        else:
            state = "fresh"
        return {
            "state": state,
            "broker_state": broker_state,
            "latest": readings[-1].snapshot() if readings else None,
            "history": [reading.snapshot() for reading in readings],
            "stale_after_seconds": SENSOR_STALE_AFTER_SECONDS,
        }


class KeyStatus(BaseModel):
    stored_key_count: int = Field(ge=0, strict=True)
    max_key_count: int = Field(gt=0, strict=True)

    @model_validator(mode="after")
    def check_capacity(self):
        if self.stored_key_count > self.max_key_count:
            raise ValueError("Stored key count exceeds capacity")
        return self


@dataclass(frozen=True)
class StatusEvent:
    recorded_at: datetime
    state: str
    stored_key_count: int | None
    response_ms: float | None
    recovery_seconds: float | None


class QkdMonitor:
    def __init__(self):
        self.state = "checking"
        self.last_checked_at = None
        self.last_success_at = None
        self.last_status = None
        self.last_response_ms = None
        self.last_recovery_seconds = None
        self._outage_since = None
        self.events = deque(maxlen=HISTORY_LIMIT)

    def observe(self, status: KeyStatus | None, *, at: datetime, tick: float, response_ms: float | None):
        self.last_checked_at = at
        recovery_seconds = None
        if status is None:
            next_state = "unavailable"
            if self.last_success_at is not None and self._outage_since is None:
                self._outage_since = tick
        else:
            next_state = "healthy"
            if status.stored_key_count < LOW_KEYS_THRESHOLD:
                next_state = "low_keys" if status.stored_key_count else "empty"
            if self._outage_since is not None:
                recovery_seconds = round(tick - self._outage_since, 3)
                self.last_recovery_seconds = recovery_seconds
                self._outage_since = None
            self.last_status = status
            self.last_success_at = at

        self.last_response_ms = response_ms
        if next_state != self.state:
            self.events.appendleft(
                StatusEvent(
                    recorded_at=at,
                    state=next_state,
                    stored_key_count=status.stored_key_count if status is not None else None,
                    response_ms=response_ms,
                    recovery_seconds=recovery_seconds,
                )
            )
        self.state = next_state

    def snapshot(self):
        return {
            "state": self.state,
            "keys": self.last_status.model_dump() if self.last_status is not None else None,
            "key_data_stale": self.state == "unavailable" and self.last_status is not None,
            "last_checked_at": self.last_checked_at,
            "last_success_at": self.last_success_at,
            "response_ms": self.last_response_ms,
            "last_recovery_seconds": self.last_recovery_seconds,
            "low_keys_threshold": LOW_KEYS_THRESHOLD,
        }
