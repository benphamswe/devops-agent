"""
PR Review Bot — triggered when a GitHub PR is opened or updated.

Flow:
  1. Get list of files changed in the PR
  2. Query DB for existing findings matching those file paths
  3. LLM generates a review comment (Vietnamese)
  4. Post the comment on the PR via GitHub API
"""
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import select

from app.infrastructure.databases.engine import AsyncSessionLocal
from app.infrastructure.llm.factory import get_llm
from app.domain.entities.finding import Finding
from app.infrastructure.integrations.github_client import get_pr_files, post_pr_comment

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """Bạn là DevSec Agent — bot review bảo mật tự động.
Nhiệm vụ: phân tích các findings bảo mật liên quan đến PR và viết comment review.

Format comment:
- Tiếng Việt, dùng Markdown
- Bắt đầu bằng header tóm tắt (có/không có vấn đề bảo mật)
- Liệt kê findings theo severity: 🔴 critical → 🟠 high → 🟡 medium
- Với mỗi finding: tên rule, file bị ảnh hưởng, tóm tắt ngắn, gợi ý fix
- Kết thúc bằng khuyến nghị: merge được hay nên fix trước
- Tối đa 1500 ký tự"""


async def _query_findings_for_files(file_paths: list[str]) -> list[dict]:
    """Query DB for findings matching any of the changed file paths."""
    if not file_paths:
        return []
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Finding).where(
                Finding.file_path.in_(file_paths),
                Finding.status.in_(["pending_review", "ai_analyzed"]),
            ).order_by(Finding.severity)
        )
        rows = result.scalars().all()
    return [
        {
            "id": f.id,
            "rule_id": f.rule_id,
            "tool": f.tool,
            "severity": f.severity,
            "message": (f.message or "")[:200],
            "file_path": f.file_path,
            "line_number": f.line_number,
            "owasp_category": f.owasp_category,
            "cwe_id": f.cwe_id,
        }
        for f in rows
    ]


def _build_review_prompt(pr_title: str, pr_author: str, changed_files: list[str], findings: list[dict]) -> str:
    files_summary = "\n".join(f"  - {f}" for f in changed_files[:30])
    if not findings:
        findings_text = "Không tìm thấy findings bảo mật nào liên quan đến các file trong PR này."
    else:
        lines = []
        for f in findings:
            sev_icon = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}.get(f["severity"], "⚪")
            lines.append(
                f"{sev_icon} [{f['severity'].upper()}] #{f['id']} `{f['rule_id']}` "
                f"— {f['file_path']}:{f['line_number'] or '?'}\n"
                f"  {f['message'][:150]}"
            )
        findings_text = "\n".join(lines)

    return f"""PR: "{pr_title}" bởi @{pr_author}

Files thay đổi ({len(changed_files)} files):
{files_summary}

Findings bảo mật liên quan:
{findings_text}

Viết comment review bảo mật cho PR này."""


async def review_pr(
    pr_number: int,
    pr_title: str,
    pr_author: str,
    owner: str = "",
    repo: str = "",
) -> str | None:
    """Run PR review: query findings, generate LLM comment, post to GitHub. Returns comment URL or None."""
    try:
        pr_files = await get_pr_files(pr_number, owner=owner, repo=repo)
        changed_paths = [f["filename"] for f in pr_files]
        logger.info("PR #%d: %d files changed", pr_number, len(changed_paths))

        findings = await _query_findings_for_files(changed_paths)
        logger.info("PR #%d: %d related findings found", pr_number, len(findings))

        prompt = _build_review_prompt(pr_title, pr_author, changed_paths, findings)
        llm = get_llm(temperature=0)
        response = await llm.ainvoke([
            SystemMessage(content=_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ])
        comment_body = response.content

        # Prepend a header so it's clear this is an automated review
        severity_counts = {}
        for f in findings:
            severity_counts[f["severity"]] = severity_counts.get(f["severity"], 0) + 1
        summary = ", ".join(f"{v} {k}" for k, v in severity_counts.items()) if findings else "không có findings"

        full_comment = (
            f"## 🤖 DevSec Agent — Security Review\n\n"
            f"**Findings liên quan:** {summary}\n\n"
            f"---\n\n"
            f"{comment_body}\n\n"
            f"---\n"
            f"*Tự động bởi DevSec Agent • `/explain <id>` để xem chi tiết*"
        )

        url = await post_pr_comment(pr_number, full_comment, owner=owner, repo=repo)
        logger.info("PR #%d review comment posted: %s", pr_number, url)
        return url

    except Exception:
        logger.exception("PR review failed for PR #%d", pr_number)
        return None
