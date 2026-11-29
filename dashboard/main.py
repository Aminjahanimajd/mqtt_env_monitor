from asyncio import create_task, sleep
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict, fields
from datetime import UTC, datetime
from io import StringIO
import asyncio
import csv
import logging
import os
from pathlib import Path
from time import monotonic, perf_counter

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import httpx

from dashboard.monitor import KeyStatus, QkdMonitor, SensorMonitor, StatusEvent
from dashboard.qkd_mock import Scenario


STATIC = Path(__file__).with_name("static")
QKD_STATUS_PATH = "/api/v1/keys/demo-peer/status"
PROBE_INTERVAL_SECONDS = 1
LOGGER = logging.getLogger(__name__)


async def poll_qkd(client: httpx.AsyncClient, qkd: QkdMonitor):
    while True:
        start = perf_counter()
        status = None
        response_ms = None
        try:
            response = await client.get(QKD_STATUS_PATH)
            response.raise_for_status()
            status = KeyStatus.model_validate_json(response.content)
            response_ms = round((perf_counter() - start) * 1000, 2)
        except (httpx.HTTPError, ValueError) as error:
            LOGGER.debug("QKD status probe failed: %s", type(error).__name__)

        qkd.observe(status, at=datetime.now(UTC), tick=monotonic(), response_ms=response_ms)
        await sleep(PROBE_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    sensor = SensorMonitor()
    qkd = QkdMonitor()
    mqtt_client = sensor.connect(os.getenv("MQTT_HOST", "localhost"), int(os.getenv("MQTT_PORT", "1883")))
    try:
        async with httpx.AsyncClient(
            base_url=os.getenv("QKD_MOCK_URL", "http://127.0.0.1:8001"),
            timeout=httpx.Timeout(1.5, connect=0.75),
            trust_env=False,
        ) as http:
            app.state.sensor = sensor
            app.state.qkd = qkd
            app.state.qkd_http = http
            poller = create_task(poll_qkd(http, qkd))
            try:
                yield
            finally:
                poller.cancel()
                with suppress(asyncio.CancelledError):
                    await poller
    finally:
        mqtt_client.disconnect()
        mqtt_client.loop_stop()


app = FastAPI(title="Edge and QKD monitor", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/api/overview")
async def overview(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    qkd = request.app.state.qkd
    return {
        "sensor": request.app.state.sensor.snapshot(),
        "qkd": qkd.snapshot(),
        "events": [asdict(event) for event in qkd.events],
    }


@app.get("/api/readings/latest")
async def latest_reading(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    snapshot = request.app.state.sensor.snapshot()
    return {name: snapshot[name] for name in ("state", "broker_state", "latest")}


@app.put("/api/demo/scenario", response_model=Scenario)
async def change_scenario(scenario: Scenario, request: Request):
    client = request.app.state.qkd_http
    try:
        response = await client.put("/scenario", json=scenario.model_dump())
        response.raise_for_status()
    except httpx.HTTPError as error:
        raise HTTPException(503, "The simulator is unreachable. Check that qkd-mock is running.") from error
    return scenario


@app.get("/api/events.csv")
async def download_events(request: Request):
    output = StringIO()
    names = [field.name for field in fields(StatusEvent)]
    writer = csv.DictWriter(output, fieldnames=names)
    writer.writeheader()
    for event in reversed(request.app.state.qkd.events):
        row = asdict(event)
        row["recorded_at"] = event.recorded_at.isoformat()
        writer.writerow(row)
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": 'attachment; filename="qkd-session-events.csv"',
        },
    )
