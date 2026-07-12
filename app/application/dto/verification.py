"""DTOs for the fix-PR verification boundary."""
from __future__ import annotations

from pydantic import BaseModel


class FixVerificationDTO(BaseModel):
    finding_id: int
    fix_status: str   # pr_open | verified_resolved | still_present | verification_failed
    detail: str       # human-readable explanation
    pr_url: str | None = None
    method: str = "none"  # dependency | code_diff | rescan | none
