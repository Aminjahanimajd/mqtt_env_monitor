"""Single-node experiment recorder. Run as one worker with a persistent data directory."""

import asyncio
from contextlib import asynccontextmanager, closing, suppress
import csv
from datetime import UTC, datetime
from io import StringIO
import json
import logging
import os
from pathlib import Path
import sqlite3
from time import monotonic, perf_counter
from typing import Literal
from uuid import UUID

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from dashboard.monitor import KeyStatus, SensorMonitor


FINALIZE_RETRY_SECONDS = 5


class Recipe(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(default="Service continuity test", min_length=1, max_length=80, pattern=r"\S")
    pair: Literal["A", "B"] = "A"
    scenario: Literal["link", "service", "reserve", "normal"] = "link"
    duration: Literal[12, 24, 48] = 12
    interval: Literal[1, 2, 4] = 1
    threshold: int = Field(default=8, ge=1, le=64, strict=True)
    temperatures: bool = True
    recorder_resources: bool = False
    minimum_messages: int = Field(default=1, ge=0, le=10000, strict=True)


def utc():
    return datetime.now(UTC).isoformat()


def middle(seconds, duration):
    return duration / 3 <= seconds < 2 * duration / 3


def local_resources(root=Path("/sys/fs/cgroup")):
    """Raw cumulative CPU time and current memory for the recorder's cgroup v2."""
    try:
        stats = dict(line.split() for line in (root / "cpu.stat").read_text().splitlines())
        cpu = int(stats["usage_usec"])
    except (OSError, ValueError, KeyError):
        cpu = None
    try:
        memory = int((root / "memory.current").read_text())
    except (OSError, ValueError):
        memory = None
    return {"recorder_cpu_usec": cpu, "recorder_memory_bytes": memory}


def delivery_counts(rows):
    streams = {}
    received = duplicates = unnumbered = 0
    for row in rows:
        if row["kind"] != "mqtt":
            continue
        received += 1
        if row["sequence"] is None:
            unnumbered += 1
            continue
        seen = streams.setdefault(row["stream_id"], set())
        duplicates += row["sequence"] in seen
        seen.add(row["sequence"])
    internal_gaps = sum(max(seen) - min(seen) + 1 - len(seen) for seen in streams.values())
    return {"mqtt_received": received, "mqtt_duplicates": duplicates, "mqtt_unnumbered": unnumbered,
            "mqtt_missing_within_observed_sequences": internal_gaps}


class Recorder:
    def __init__(self, path, sensor, client):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, recipe TEXT NOT NULL, started TEXT NOT NULL,
                state TEXT NOT NULL, ended TEXT);
            CREATE TABLE IF NOT EXISTS evidence (
                run TEXT REFERENCES runs(id) ON DELETE CASCADE,
                ordinal INTEGER PRIMARY KEY, body TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS by_run ON evidence(run, ordinal);
        """)
        with self.db:
            self.db.execute("UPDATE runs SET state='interrupted', ended=? WHERE state='running'", (utc(),))
        self.sensor = sensor
        self.client = client
        self.active = None
        self.task = None
        self.finish_retry = None
        self.last_marker = None
        self.last_probe = None

    @staticmethod
    def metadata(row):
        return {**dict(row), "recipe": json.loads(row["recipe"])}

    def get(self, rid):
        if rid == self.active:
            self.check_finalization()
        row = self.db.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
        if row is None:
            raise HTTPException(404, "Unknown run.")
        return self.metadata(row)

    def history(self):
        self.check_finalization()
        rows = self.db.execute("SELECT * FROM runs ORDER BY rowid DESC LIMIT 100")
        return [self.metadata(row) for row in rows]

    def start(self, rid, recipe):
        previous = self.db.execute("SELECT recipe FROM runs WHERE id=?", (rid,)).fetchone()
        if previous:
            if Recipe.model_validate_json(previous["recipe"]) != recipe:
                raise HTTPException(409, "This request ID already belongs to another recipe.")
            return self.get(rid)
        if self.active:
            self.check_finalization()
            raise HTTPException(409, "The recorder is busy. Open the current run to follow it.")
        if self.db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] >= 500:
            raise HTTPException(409, "Archive and remove an old run before starting another.")
        with self.db:
            self.db.execute("INSERT INTO runs VALUES(?,?,?,'running',NULL)", (rid, recipe.model_dump_json(), utc()))
        self.active = rid
        self.started = monotonic()
        self.deadline = self.started + recipe.duration
        self.stop_state = "interrupted"
        self.last_marker = None
        self.last_probe = None
        self.task = asyncio.create_task(self.collect(rid, recipe, self.sensor.cursor()))
        return self.get(rid)

    def check_finalization(self):
        if self.finish_retry is not None:
            raise HTTPException(503, "Recording stopped. The recorder is retrying its final database update.",
                                headers={"Retry-After": str(FINALIZE_RETRY_SECONDS)})

    def finish(self, rid, state, ended=None):
        if ended is None:
            ended = utc()
        try:
            with self.db:
                self.db.execute("UPDATE runs SET state=?, ended=? WHERE id=? AND state='running'", (state, ended, rid))
        except sqlite3.Error:
            if self.finish_retry is None:
                logging.exception("Could not save final state for run %s, will retry", rid)
            self.finish_retry = asyncio.get_running_loop().call_later(FINALIZE_RETRY_SECONDS, self.finish, rid, state, ended)
            return
        self.finish_retry = None
        self.active = None

    def record(self, rid, kind, **fields):
        entry = {"kind": kind, "at": utc(), "elapsed_s": round(monotonic() - self.started, 3), **fields}
        self.db.execute("INSERT INTO evidence(run,body) VALUES(?,?)", (rid, json.dumps(entry),))

    def capture_sensor(self, rid, cursor, temperatures):
        cursor, readings, lost, broker = self.sensor.read_since(cursor)
        for reading in readings:
            if reading.received_tick >= self.deadline:
                break
            self.record(rid, "mqtt", received_at=reading.received_at.isoformat(),
                        received_elapsed_s=round(reading.received_tick - self.started, 6), stream_id=reading.stream_id,
                        sequence=reading.sequence, temperature_c=reading.temperature_c if temperatures else None)
        if lost:
            self.record(rid, "gap", stream="mqtt", count=lost, reason="local reading buffer overflow")
        return cursor, broker

    async def collect(self, rid, recipe, cursor):
        state = "interrupted"
        try:
            for tick in range(0, recipe.duration, recipe.interval):
                await asyncio.sleep(max(0, self.started + tick - monotonic()))
                elapsed = monotonic() - self.started
                if elapsed >= tick + recipe.interval:
                    with self.db:
                        self.record(rid, "gap", stream="qkd", count=1, scheduled_s=tick, reason="sampling deadline missed")
                    continue
                during = middle(elapsed, recipe.duration)
                mode = {"reserve": "low_keys", "service": "outage"}.get(recipe.scenario, "healthy") if during else "healthy"
                start = perf_counter()
                code = keys = None
                result = "no_response"
                try:
                    response = await self.client.get(f"/fixtures/{recipe.pair}/status", params={"mode": mode})
                    code = response.status_code
                    if response.is_success:
                        keys = KeyStatus.model_validate_json(response.content).stored_key_count
                        result = "low_reserve" if keys < recipe.threshold else "available"
                    else:
                        result = "service_error"
                except httpx.RequestError:
                    pass
                except ValueError:
                    result = "invalid_status"
                latency = round((perf_counter() - start) * 1000, 2)
                with self.db:
                    next_cursor, broker = self.capture_sensor(rid, cursor, recipe.temperatures)
                    resources = local_resources() if recipe.recorder_resources else {}
                    self.record(rid, "probe", scheduled_s=tick, request_elapsed_s=round(elapsed, 3), http_status=code,
                                stored_keys=keys, response_ms=latency, outcome=result, broker=broker,
                                observation_path="local_buffer" if during and recipe.scenario=="link" else "online",
                                **resources)
                cursor = next_cursor
                self.last_probe = tick
            await asyncio.sleep(max(0, self.started + recipe.duration - monotonic()))
            state = "completed"
        except asyncio.CancelledError:
            state = self.stop_state
            raise
        except Exception:
            logging.exception("Recorder failed during run %s", rid)
        finally:
            try:
                with self.db:
                    self.capture_sensor(rid, cursor, recipe.temperatures)
            except sqlite3.Error:
                logging.exception("Could not persist final MQTT observations for run %s", rid)
                state = "interrupted"
            self.finish(rid, state)

    def guard_read_link(self, rid, recipe):
        if rid == self.active and recipe["scenario"] == "link" and middle(monotonic()-self.started, recipe["duration"]):
            raise HTTPException(503, "Simulated monitoring link is offline. Last displayed evidence may be stale.")

    def report(self, rid):
        run = self.get(rid)
        recipe = run["recipe"]
        self.guard_read_link(rid, recipe)
        rows = [json.loads(r[0]) for r in self.db.execute("SELECT body FROM evidence WHERE run=? ORDER BY ordinal", (rid,))]
        probes = [r for r in rows if r["kind"] == "probe"]
        counts = delivery_counts(rows)
        minimum = recipe.get("minimum_messages", 1)
        full_series = len(probes) == recipe["duration"] // recipe["interval"]
        assertion = "pending" if run["state"] == "running" else "incomplete"
        if run["state"] == "completed":
            assertion = "passed" if counts["mqtt_received"] >= minimum and full_series else "failed"
        return {**run, "schema_version": 1, "simulated": True, "optical_health": "unknown",
                "capture_test": {"result": assertion, "minimum_mqtt_receipts": minimum, "full_probe_series": full_series},
                "source": {"qkd": f"simulated Alice {recipe['pair']} / Bob {recipe['pair']}",
                           "mqtt": "sensor/temperature, synthetic publisher via Mosquitto",
                           "timing": "recorder monotonic elapsed time and UTC observation timestamps"},
                "summary": {**counts, "expected_probes": recipe["duration"] // recipe["interval"],
                            "observed_probes": len(probes),
                            "buffered_probes": sum(r["observation_path"]=="local_buffer" for r in probes),
                            "service_errors": sum(r["outcome"]=="service_error" for r in probes),
                            "low_reserve": sum(r["outcome"]=="low_reserve" for r in probes),
                            "unknown_probes": sum(r["outcome"] in ("no_response","invalid_status") for r in probes),
                            "local_mqtt_overflow": sum(r["count"] for r in rows if r["kind"]=="gap" and r["stream"]=="mqtt")},
                "evidence": rows}


@asynccontextmanager
async def lifespan(app):
    path = Path(os.getenv("RECORDER_DB", "run-data/experiments.sqlite3"))
    path.parent.mkdir(exist_ok=True, parents=True)
    sensor = SensorMonitor()
    mqtt = sensor.connect(os.getenv("MQTT_HOST", "localhost"), int(os.getenv("MQTT_PORT", "1883")))
    try:
        async with httpx.AsyncClient(base_url=os.getenv("QKD_MOCK_URL", "http://localhost:8001"),
                                     timeout=1.5, trust_env=False) as client:
            recorder = Recorder(path, sensor, client)
            app.state.recorder = recorder
            with closing(recorder.db):
                try:
                    yield
                finally:
                    if recorder.task and not recorder.task.done():
                        recorder.task.cancel()
                        with suppress(asyncio.CancelledError):
                            await recorder.task
                    if recorder.finish_retry is not None:
                        recorder.finish_retry.cancel()
    finally:
        mqtt.disconnect()
        mqtt.loop_stop()


app = FastAPI(title="Local experiment recorder", lifespan=lifespan)


@app.get("/runs")
async def history():
    return app.state.recorder.history()


@app.put("/runs/{run_id}")
async def start(run_id: UUID, recipe: Recipe):
    return app.state.recorder.start(str(run_id), recipe)


@app.get("/runs/{run_id}")
async def report(run_id: UUID):
    return app.state.recorder.report(str(run_id))


@app.post("/runs/{run_id}/mark")
async def mark(run_id: UUID):
    rec = app.state.recorder
    rid = str(run_id)
    run = rec.get(rid)
    rec.guard_read_link(rid, run["recipe"])
    if rec.active != rid:
        raise HTTPException(409, "Capture is available during a running experiment.")
    second = int(monotonic()-rec.started)
    if second == rec.last_marker:
        raise HTTPException(429, "A snapshot was already saved in this run second. Try again in one second.",
                            headers={"Retry-After": "1"})
    sensor = rec.sensor.snapshot()
    latest = sensor["latest"]
    with rec.db:
        rec.record(rid, "marker", reason="Manual snapshot", broker=sensor["broker_state"],
                   sensor_state=sensor["state"], received_at=latest["received_at"].isoformat() if latest else None,
                   stream_id=latest["stream_id"] if latest else None, sequence=latest["sequence"] if latest else None,
                   temperature_c=latest["temperature_c"] if latest and run["recipe"]["temperatures"] else None,
                   last_probe_s=rec.last_probe)
    rec.last_marker = second
    return {"marked": True}


@app.post("/runs/{run_id}/cancel")
async def cancel(run_id: UUID):
    rid = str(run_id)
    rec = app.state.recorder
    run = rec.get(rid)
    rec.guard_read_link(rid, run["recipe"])
    if rec.active == rid:
        rec.stop_state = "cancelled"
        rec.task.cancel()
        with suppress(asyncio.CancelledError):
            await rec.task
        if rec.active == rid and rec.finish_retry is None:
            rec.finish(rid, "cancelled")
    return rec.get(rid)


@app.delete("/runs/{run_id}")
async def remove(run_id: UUID):
    rec = app.state.recorder
    run = rec.get(str(run_id))
    if run["state"] == "running":
        raise HTTPException(409, "A running experiment cannot be removed.")
    with rec.db:
        rec.db.execute("DELETE FROM runs WHERE id=?", (str(run_id),))
    return Response(status_code=204)


@app.get("/runs/{run_id}/export/{format}")
async def export(run_id: UUID, format: Literal["csv", "json"]):
    report = app.state.recorder.report(str(run_id))
    headers = {"Content-Disposition": f'attachment; filename="experiment-{run_id}.{format}"'}
    if format == "json":
        return JSONResponse(report, headers=headers)
    output = StringIO()
    fields = ["run_id", "pair", "scenario", "kind", "at", "elapsed_s", "received_at", "stream_id", "sequence",
              "temperature_c", "scheduled_s", "request_elapsed_s", "http_status", "stored_keys", "response_ms", "outcome",
              "broker", "observation_path", "stream", "count", "reason", "sensor_state", "last_probe_s", "received_elapsed_s",
              "recorder_cpu_usec", "recorder_memory_bytes"]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for row in report["evidence"]:
        writer.writerow({**row, "run_id": str(run_id), "pair": report["recipe"]["pair"], "scenario": report["recipe"]["scenario"]})
    return Response(output.getvalue(), media_type="text/csv", headers=headers)
