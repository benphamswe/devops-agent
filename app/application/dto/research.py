"""DTOs for the web-research boundary (agent tools <-> use cases)."""
from pydantic import BaseModel


class SearchResultDTO(BaseModel):
    title: str
    url: str
    snippet: str


class CVEResearchResultDTO(BaseModel):
    query: str
    summary: str
    patch_available: bool | None = None
    poc_available: bool | None = None
    affected_versions: str = ""
    fix_version: str = ""
    cvss_score: float | None = None
    citations: list[str] = []
