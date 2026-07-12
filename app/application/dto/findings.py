"""DTOs for the findings boundary (use cases <-> agent tools / API).

These mirror the Finding entity's wire shape so no ORM object leaks across a
boundary. A DTO mirroring an entity is intentional (see clean-architecture rule).
"""
from __future__ import annotations

from pydantic import BaseModel


class FindingDTO(BaseModel):
    """Full finding detail for tool / API output."""

    id: int
    rule_id: str
    tool: str
    severity: str
    message: str
    file_path: str | None = None
    line_number: int | None = None
    cwe_id: str | None = None
    cvss_score: float | None = None
    owasp_category: str | None = None
    status: str
    github_run_id: str | None = None
    ai_explanation: str | None = None
    ai_triage_verdict: str | None = None
    ai_triage_reason: str | None = None
    fix_pr_url: str | None = None
    fix_status: str | None = None
    correlation_group: str | None = None
    approved_by: str | None = None
    approval_reason: str | None = None


class SimilarFindingDTO(BaseModel):
    """A historical finding retrieved as a precedent (RAG retrieval result)."""

    finding_id: int
    rule_id: str
    severity: str
    file_path: str | None = None
    status: str
    resolution: str  # how it was handled: approval reason / triage verdict / fix status
    score: float
