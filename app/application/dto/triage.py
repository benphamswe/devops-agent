"""DTOs for the autonomous-triage boundary."""
from __future__ import annotations

from pydantic import BaseModel


class TriageResultDTO(BaseModel):
    finding_id: int
    verdict: str            # likely_true_positive | likely_false_positive | uncertain
    confidence: str         # high | medium | low
    reasoning: str
    recommended_action: str  # approve | revoke | human_review
    similar_count: int = 0
