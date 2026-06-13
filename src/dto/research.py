"""DTOs for the web-research boundary (agent tools <-> use cases)."""
from pydantic import BaseModel


class SearchResultDTO(BaseModel):
    title: str
    url: str
    snippet: str
