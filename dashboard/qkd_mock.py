from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

ScenarioName = Literal["healthy", "low_keys", "outage"]
SCENARIO_KEY_COUNTS = {"healthy": 42, "low_keys": 4}
MOCK_CAPACITY = 64


class Scenario(BaseModel):
    mode: ScenarioName


app = FastAPI(title="Simulated QKD status")
app.state.mode = "healthy"


@app.get("/api/v1/keys/demo-peer/status")
async def status():
    mode = app.state.mode
    if mode == "outage":
        raise HTTPException(503, "Simulated QKD service outage")
    return {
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
