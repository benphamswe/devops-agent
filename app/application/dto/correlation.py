"""DTOs for the cross-finding correlation boundary."""
from __future__ import annotations

from pydantic import BaseModel


class CorrelationGroupDTO(BaseModel):
    group_id: str
    root_cause: str
    finding_ids: list[int]
    count: int
    max_severity: str
    cwe_id: str | None = None
    sample_message: str = ""
