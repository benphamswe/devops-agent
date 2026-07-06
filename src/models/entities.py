from datetime import datetime, timezone

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from ..core.config import settings
from ..core.db import Base


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rule_id: Mapped[str] = mapped_column(String(256))
    tool: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(32))   # critical/high/medium/low/info
    message: Mapped[str] = mapped_column(Text)
    file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    line_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cwe_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cvss_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    owasp_category: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending_review")
    # pending_review → ai_analyzed → approved / revoked
    github_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dedup_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)

    # AI analysis output
    ai_explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_remediation_diff: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_confidence: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Autonomous triage (advisory — never changes status; a human still confirms)
    ai_triage_verdict: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # likely_true_positive / likely_false_positive / uncertain
    ai_triage_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    triaged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Fix-PR verification loop
    fix_pr_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    fix_pr_branch: Mapped[str | None] = mapped_column(String(256), nullable=True)
    fix_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # pr_open / verified_resolved / still_present / verification_failed
    fix_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Cross-finding correlation — shared root-cause key
    correlation_group: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    # RAG: pgvector embedding of the finding's text (rule + message + context).
    # Dimension follows settings.embedding_dim (default 768 for gemini text-embedding-004).
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(settings.embedding_dim), nullable=True
    )

    # Audit
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class PentestScan(Base):
    """Tracks the lifecycle of a pentest scan request."""
    __tablename__ = "pentest_scans"

    scan_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    target_url: Mapped[str] = mapped_column(String(2048))
    status: Mapped[str] = mapped_column(String(32), default="pending")
    # pending / running / completed / failed
    scan_mode: Mapped[str] = mapped_column(String(32), default="quick")
    # quick / standard / full
    total_findings: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(128))
    report_html_path: Mapped[str | None] = mapped_column(String(512), nullable=True)


class AgentMemory(Base):
    """Cross-session episodic memory for the agent.

    Stores decisions and triage verdicts keyed by rule/finding identifiers so
    the agent can recall them in future Slack threads.
    """
    __tablename__ = "agent_memories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    # e.g. "rule:semgrep.sql-injection" or "finding:42:verdict"
    value: Mapped[str] = mapped_column(Text, nullable=False)  # decision summary
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    thread_id: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
