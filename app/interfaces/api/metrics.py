"""GET /metrics — aggregate statistics for thesis evaluation and monitoring."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.databases.engine import get_db
from app.domain.entities.finding import Finding

router = APIRouter(prefix="/metrics", tags=["metrics"])


class MetricsOut(BaseModel):
    total: int
    by_severity: dict[str, int]
    by_status: dict[str, int]
    by_verdict: dict[str, int]
    triage_coverage_pct: float
    fp_suppression_rate_pct: float


@router.get("/", response_model=MetricsOut)
async def get_metrics(db: AsyncSession = Depends(get_db)) -> MetricsOut:
    total_row = await db.execute(select(func.count()).select_from(Finding))
    total = total_row.scalar_one()

    sev_rows = await db.execute(
        select(Finding.severity, func.count().label("n"))
        .group_by(Finding.severity)
    )
    by_severity: dict[str, int] = {r.severity: r.n for r in sev_rows}

    status_rows = await db.execute(
        select(Finding.status, func.count().label("n"))
        .group_by(Finding.status)
    )
    by_status: dict[str, int] = {r.status: r.n for r in status_rows}

    verdict_rows = await db.execute(
        select(
            func.coalesce(Finding.ai_triage_verdict, "untriaged").label("verdict"),
            func.count().label("n"),
        ).group_by(func.coalesce(Finding.ai_triage_verdict, "untriaged"))
    )
    by_verdict: dict[str, int] = {r.verdict: r.n for r in verdict_rows}

    triaged = total - by_verdict.get("untriaged", 0)
    triage_coverage_pct = round(triaged / total * 100, 1) if total else 0.0

    fp_count = by_verdict.get("likely_false_positive", 0)
    fp_suppression_rate_pct = (
        round(fp_count / triaged * 100, 1) if triaged else 0.0
    )

    return MetricsOut(
        total=total,
        by_severity=by_severity,
        by_status=by_status,
        by_verdict=by_verdict,
        triage_coverage_pct=triage_coverage_pct,
        fp_suppression_rate_pct=fp_suppression_rate_pct,
    )
