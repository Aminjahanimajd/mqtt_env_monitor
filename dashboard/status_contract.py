"""Read the demo subset of ETSI GS QKD 014 V1.1.1, section 6.1."""

from typing import Literal

import httpx
from pydantic import Field, model_validator

from dashboard.monitor import KeyStatus


class DemoStatus(KeyStatus):
    # These four identities are pinned to this testbed, not mandated by ETSI.
    source_KME_ID: Literal["demo-kme-a"]
    target_KME_ID: Literal["demo-kme-b"]
    master_SAE_ID: Literal["demo-client"]
    slave_SAE_ID: Literal["demo-peer"]
    key_size: int = Field(strict=True, gt=0)
    min_key_size: int = Field(strict=True, gt=0)
    max_key_size: int = Field(strict=True, gt=0)
    max_key_per_request: int = Field(strict=True, gt=0)
    max_SAE_ID_count: int = Field(strict=True, ge=0)

    @model_validator(mode="after")
    def check_range(self):
        if not self.min_key_size <= self.key_size <= self.max_key_size:
            raise ValueError("Default key size outside advertised range")
        return self


def read_status(response: httpx.Response) -> KeyStatus:
    response.raise_for_status()
    media = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    if response.status_code != 200 or media != "application/json":
        raise ValueError("Expected HTTP 200 with a JSON status")
    data = DemoStatus.model_validate_json(response.content)
    # Keep identifiers and vendor-specific extensions out of monitor snapshots.
    return KeyStatus(stored_key_count=data.stored_key_count, max_key_count=data.max_key_count)
