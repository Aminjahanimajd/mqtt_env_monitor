from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel
from fastapi.responses import JSONResponse

ScenarioName = Literal["healthy", "low_keys", "empty", "outage"]
SCENARIO_KEY_COUNTS = {"healthy": 42, "low_keys": 4, "empty": 0}
MOCK_CAPACITY = 64


class Scenario(BaseModel):
    mode: ScenarioName


app = FastAPI(title="Simulated QKD status")
app.state.mode = "healthy"


@app.get("/api/v1/keys/{slave_sae_id}/status")
async def status(slave_sae_id: str, response: Response):
    """ETSI GS QKD 014 v1.1.1 status shape only, with fictional identifiers."""
    if slave_sae_id != "demo-peer":
        raise HTTPException(404, "Unknown simulated peer")
    response.headers["Cache-Control"] = "no-store"
    mode = app.state.mode
    if mode == "outage":
        return JSONResponse({"message": "Simulated QKD service outage"},
                            status_code=503, headers={"Cache-Control": "no-store"})
    return {
        "source_KME_ID": "demo-kme-a",
        "target_KME_ID": "demo-kme-b",
        "master_SAE_ID": "demo-client",
        "slave_SAE_ID": slave_sae_id,
        "key_size": 256,
        "min_key_size": 128,
        "max_key_size": 512,
        "max_key_per_request": 4,
        "max_SAE_ID_count": 0,
        "stored_key_count": SCENARIO_KEY_COUNTS[mode],
        "max_key_count": MOCK_CAPACITY,
    }


@app.put("/scenario", response_model=Scenario)
async def set_scenario(scenario: Scenario):
    app.state.mode = scenario.mode
    return scenario


@app.get("/fixtures/{pair}/status")
async def fixture_status(pair: Literal["A", "B"], mode: ScenarioName = "healthy"):
    """Each experiment chooses an isolated, simulated status response for its pair."""
    if mode == "outage":
        raise HTTPException(503, "Simulated service interruption")
    return {"stored_key_count": SCENARIO_KEY_COUNTS[mode], "max_key_count": MOCK_CAPACITY}
