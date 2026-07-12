from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.databases.engine import get_db
from app.domain.entities.finding import Finding

router = APIRouter(prefix="/findings", tags=["findings"])


class FindingOut(BaseModel):
    id: int
    rule_id: str
    tool: str
    severity: str
    message: str
    file_path: str | None
    line_number: int | None
    cwe_id: str | None
    cvss_score: float | None
    status: str
    github_run_id: str | None
    ai_explanation: str | None
    approved_by: str | None

    model_config = {"from_attributes": True}


@router.get("/", response_model=list[FindingOut])
async def list_findings(
    severity: str | None = None,
    status: str | None = None,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
):
    q = select(Finding)
    if severity:
        q = q.where(Finding.severity == severity)
    if status:
        q = q.where(Finding.status == status)
    q = q.order_by(Finding.created_at.desc()).limit(limit)
    rows = (await db.execute(q)).scalars().all()
    return rows


@router.get("/{finding_id}", response_model=FindingOut)
async def get_finding(finding_id: int, db: AsyncSession = Depends(get_db)):
    f = await db.get(Finding, finding_id)
    if not f:
        raise HTTPException(status_code=404, detail="Not found")
    return f
