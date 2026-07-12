"""DTO for source code context around a finding."""
from __future__ import annotations

from pydantic import BaseModel


class CodeContextDTO(BaseModel):
    file_path: str
    start_line: int
    end_line: int
    snippet: str
    available: bool = True   # False when the file could not be fetched
