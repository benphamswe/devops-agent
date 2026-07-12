"""SQLAlchemy implementation of the FindingRepository port (adapter, layer 3).

Each method is a self-contained unit of work: it opens its own session, so the
returned entities are detached snapshots (expire_on_commit is off, so attributes
read fine after the session closes). Mutations go through update_fields, never by
mutating a returned snapshot.
"""
from __future__ import annotations

from sqlalchemy import or_, select

from app.infrastructure.databases.engine import AsyncSessionLocal
from app.domain.entities.finding import Finding


class SqlAlchemyFindingRepository:
    async def get(self, finding_id: int) -> Finding | None:
        async with AsyncSessionLocal() as db:
            f = await db.get(Finding, finding_id)
            if f is not None:
                db.expunge(f)
            return f

    async def list(
        self, severity: str | None = None, status: str | None = None, limit: int = 200
    ) -> list[Finding]:
        async with AsyncSessionLocal() as db:
            q = select(Finding)
            if severity:
                q = q.where(Finding.severity == severity.lower())
            if status:
                q = q.where(Finding.status == status)
            q = q.order_by(Finding.created_at.desc()).limit(limit)
            rows = list((await db.execute(q)).scalars().all())
            for r in rows:
                db.expunge(r)
            return rows

    async def list_resolved(self, exclude_id: int | None = None, limit: int = 500) -> list[Finding]:
        async with AsyncSessionLocal() as db:
            q = select(Finding).where(
                or_(
                    Finding.status.in_(("approved", "revoked")),
                    Finding.ai_triage_verdict.is_not(None),
                    Finding.fix_status.is_not(None),
                )
            )
            if exclude_id is not None:
                q = q.where(Finding.id != exclude_id)
            q = q.order_by(Finding.created_at.desc()).limit(limit)
            rows = list((await db.execute(q)).scalars().all())
            for r in rows:
                db.expunge(r)
            return rows

    async def get_by_pr_url(self, pr_url: str) -> Finding | None:
        async with AsyncSessionLocal() as db:
            q = select(Finding).where(Finding.fix_pr_url == pr_url)
            f = (await db.execute(q)).scalars().first()
            if f is not None:
                db.expunge(f)
            return f

    async def find_triaged_by_fingerprint(
        self,
        rule_id: str,
        cwe_id: str | None,
        exclude_id: int | None = None,
        limit: int = 5,
    ) -> list[Finding]:
        """Return findings with the same rule_id (+ cwe_id when available) that already
        have an ai_triage_verdict. Used to surface exact-match precedents before LLM triage."""
        async with AsyncSessionLocal() as db:
            q = select(Finding).where(
                Finding.rule_id == rule_id,
                Finding.ai_triage_verdict.is_not(None),
            )
            if cwe_id:
                q = q.where(Finding.cwe_id == cwe_id)
            if exclude_id is not None:
                q = q.where(Finding.id != exclude_id)
            q = q.order_by(Finding.triaged_at.desc()).limit(limit)
            rows = list((await db.execute(q)).scalars().all())
            for r in rows:
                db.expunge(r)
            return rows

    async def update_fields(self, finding_id: int, **fields) -> None:
        async with AsyncSessionLocal() as db:
            f = await db.get(Finding, finding_id)
            if f is None:
                return
            for key, value in fields.items():
                if hasattr(Finding, key):
                    setattr(f, key, value)
            await db.commit()
