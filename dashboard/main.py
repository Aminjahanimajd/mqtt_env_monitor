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
from time import monotonic, perf_counter, time_ns
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import httpx

from dashboard.monitor import KeyStatus, QkdMonitor, SensorMonitor, StatusEvent
from dashboard.qkd_mock import Scenario
from dashboard.recorder import Recipe
from dashboard.workspace import router as workspace_router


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
    app.state.cpu_live = os.getenv("PI_CPU_LIVE") == "1"
    sensor = SensorMonitor("live/pi-a/cpu") if app.state.cpu_live else SensorMonitor()
    qkd = QkdMonitor()
    mqtt_client = sensor.connect(os.getenv("MQTT_HOST", "localhost"), int(os.getenv("MQTT_PORT", "1883")))
    try:
        async with httpx.AsyncClient(
            base_url=os.getenv("QKD_MOCK_URL", "http://127.0.0.1:8001"),
            timeout=httpx.Timeout(1.5, connect=0.75),
            trust_env=False,
        ) as http, httpx.AsyncClient(base_url=os.getenv("RECORDER_URL", "http://127.0.0.1:8002"),
                                     timeout=4, trust_env=False) as recorder_http:
            app.state.sensor = sensor
            app.state.qkd = qkd
            app.state.qkd_http = http
            app.state.recorder_http = recorder_http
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
app.include_router(workspace_router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/workbench", include_in_schema=False)
async def workbench():
    return FileResponse(STATIC / "workbench.html", headers={"Cache-Control": "no-cache"})


@app.get("/workspace", include_in_schema=False)
async def workspace():
    return FileResponse(STATIC / "workspace.html", headers={"Cache-Control": "no-cache"})


async def recorder_request(request, method, path, **kwargs):
    try:
        result = await request.app.state.recorder_http.request(method, path, **kwargs)
    except httpx.RequestError as exc:
        raise HTTPException(503, "Recorder unreachable. The last observed state may be stale.") from exc
    headers = {"Cache-Control": "no-store"}
    for name in ("Content-Disposition", "Retry-After"):
        if name in result.headers:
            headers[name] = result.headers[name]
    return Response(content=result.content, status_code=result.status_code,
                    media_type=result.headers.get("content-type"), headers=headers)


@app.get("/api/runs")
async def list_runs(request: Request):
    return await recorder_request(request, "GET", "/runs")


@app.post("/api/recipes/validate", response_model=Recipe)
async def validate_recipe(recipe: Recipe):
    """Validate a declarative JSON experiment without starting a run."""
    return recipe


@app.put("/api/runs/{run_id}")
async def start_run(run_id: UUID, recipe: Recipe, request: Request):
    return await recorder_request(request, "PUT", f"/runs/{run_id}", json=recipe.model_dump())


@app.get("/api/runs/{run_id}")
async def read_run(run_id: UUID, request: Request):
    return await recorder_request(request, "GET", f"/runs/{run_id}")


@app.post("/api/runs/{run_id}/{action}")
async def run_action(run_id: UUID, action: Literal["mark", "cancel"], request: Request):
    return await recorder_request(request, "POST", f"/runs/{run_id}/{action}")


@app.get("/api/runs/{run_id}/export/{format}")
async def export_run(run_id: UUID, format: Literal["csv", "json"], request: Request):
    return await recorder_request(request, "GET", f"/runs/{run_id}/export/{format}")


@app.delete("/api/runs/{run_id}")
async def delete_run(run_id: UUID, request: Request):
    return await recorder_request(request, "DELETE", f"/runs/{run_id}")


@app.get("/health")
async def health():
    return {"status": "ok"}


async def live_gate(request, diagnostics=None):
    if diagnostics is None:
        diagnostics = {}
    diagnostics["reason"] = "invalid_runs"
    try:
        response = await request.app.state.recorder_http.get("/runs", timeout=1.0)
        response.raise_for_status()
        runs = response.json()
        if not isinstance(runs, list):
            return "unknown"
        if any(row["state"] == "running" for row in runs):
            diagnostics.pop("reason", None)
            return "paused"
        if all(row["state"] in {"completed", "cancelled", "interrupted", "failed", "canceled"} for row in runs):
            diagnostics.pop("reason", None)
            return "idle"
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        diagnostics["reason"] = type(error).__name__
    return "unknown"


@app.get("/api/live-state")
async def live_state(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not getattr(request.app.state, "cpu_live", False):
        return {"mode": "disabled"}
    details = {}
    return {"mode": await live_gate(request, details), **details}


@app.get("/api/overview")
async def overview(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    qkd = request.app.state.qkd
    t2 = time_ns()
    sensor = request.app.state.sensor.snapshot()
    sensor["has_factorial"] = (STATIC / "observations" / "factorial.html").is_file()
    sensor["has_study"] = (STATIC / "study.html").is_file()
    if getattr(request.app.state, "cpu_live", False):
        sensor["source"] = "pi-a-cpu"
        sensor["gate"] = await live_gate(request)
        sensor["has_results"] = (STATIC / "resilience.html").is_file()
    return {
        "clock_ns": [t2, time_ns()],
        "sensor": sensor,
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
