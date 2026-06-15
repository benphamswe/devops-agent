"""
Agent tool definitions — each function is exposed to Gemini as a callable tool.
The agent decides which tools to call based on user intent.
"""
import json
import re
from datetime import datetime, timezone

from google import genai
from sqlalchemy import select

from ..core.config import settings
from ..core.db import AsyncSessionLocal
from ..models.entities import Finding
from ..services import github_client as gh

_client: genai.Client | None = None


def _gemini_client() -> genai.Client:
    """Lazily build the google-genai client so importing this module never
    requires a Gemini key (Gemini is only a fallback for dependency parsing)."""
    global _client
    if _client is None:
        _client = genai.Client(api_key=settings.gemini_api_key or None)
    return _client


async def _gemini_generate(prompt: str) -> str:
    """Run a one-shot Gemini completion and return its text."""
    resp = await _gemini_client().aio.models.generate_content(
        model=settings.gemini_model, contents=prompt
    )
    return (resp.text or "").strip()

# --- Tool implementations ---

async def list_findings(severity: str | None = None, status: str | None = None, limit: int = 10) -> list[dict]:
    """Return findings filtered by severity and/or status."""
    async with AsyncSessionLocal() as db:
        q = select(Finding)
        if severity:
            q = q.where(Finding.severity == severity.lower())
        if status:
            q = q.where(Finding.status == status)
        q = q.order_by(Finding.created_at.desc()).limit(limit)
        rows = (await db.execute(q)).scalars().all()
        return [_finding_to_dict(f) for f in rows]


async def get_finding(finding_id: int) -> dict | None:
    """Return full detail of a single finding."""
    async with AsyncSessionLocal() as db:
        f = await db.get(Finding, finding_id)
        return _finding_to_dict(f) if f else None


async def approve_finding(finding_id: int, reason: str, approved_by: str = "agent") -> dict:
    """Approve a finding after human confirmation."""
    async with AsyncSessionLocal() as db:
        f = await db.get(Finding, finding_id)
        if not f:
            return {"ok": False, "error": "not_found"}
        if f.status == "approved":
            return {"ok": False, "error": "already_approved"}
        f.status = "approved"
        f.approved_by = approved_by
        f.approved_at = datetime.now(timezone.utc)
        f.approval_reason = reason
        await db.commit()
        return {"ok": True, "finding_id": finding_id, "status": "approved"}


async def revoke_finding(finding_id: int, reason: str, revoked_by: str = "agent") -> dict:
    """Revoke a previously approved finding."""
    async with AsyncSessionLocal() as db:
        f = await db.get(Finding, finding_id)
        if not f:
            return {"ok": False, "error": "not_found"}
        if f.status == "revoked":
            return {"ok": False, "error": "already_revoked"}
        f.status = "revoked"
        f.approved_by = revoked_by
        f.approved_at = datetime.now(timezone.utc)
        f.approval_reason = reason
        await db.commit()
        return {"ok": True, "finding_id": finding_id, "status": "revoked"}


def _affected_area_section(file_path: str | None, fix_description: str) -> str:
    """Render the template's 'Affected area' checklist, checking the box that the
    fixed path falls under (be/ -> Backend, fe/ -> Frontend, .github/ -> CI/CD)."""
    hay = f"{file_path or ''} {fix_description or ''}".lower()
    be = "be/" in hay
    fe = "fe/" in hay
    ci = ".github/" in hay

    def box(checked: bool) -> str:
        return "x" if checked else " "

    return (
        f"- [{box(be)}] Backend (`be/` — NestJS API / WebSocket / RAG)\n"
        f"- [{box(fe)}] Frontend (`fe/` — Next.js App Router)\n"
        f"- [{box(ci)}] CI/CD or infrastructure (`.github/`)\n"
        f"- [ ] Docs only"
    )


def _build_pr_body(f: Finding, finding_id: int, result: dict, requested_by: str) -> str:
    """Build the PR description following .github/pull_request_template.md.

    Auto-fills Summary/Why/Changes from the finding, ticks the matching Affected
    area box, leaves the Testing checkboxes unchecked (the bot does not run tests),
    and notes the automated origin under Risks / Notes.
    """
    desc = (result.get("description") or "").strip() or "Cập nhật tự động để khắc phục lỗ hổng."
    msg = " ".join((f.message or "").split())[:300]
    context_bits = [b for b in (f.owasp_category, f.cwe_id) if b]
    context = f" ({', '.join(context_bits)})" if context_bits else ""

    return f"""## Summary

- Security fix cho finding #{finding_id}: `{f.rule_id}` — mức độ {f.severity.upper()}

## Why

- {f.tool} phát hiện lỗ hổng mức {f.severity.upper()}{context}.
- {msg or 'Chi tiết xem trong DevSec Agent (`/explain ' + str(finding_id) + '`).'}

## Changes

- {desc}
- File: `{f.file_path or 'N/A'}`

## Affected area

{_affected_area_section(f.file_path, desc)}

## Testing

Backend (`cd be`):

- [ ] `npm run lint`
- [ ] `npm run test`
- [ ] `npm run build`

Frontend (`cd fe`):

- [ ] `npm run lint`
- [ ] `npm run build`

- [ ] Manual verification completed (if behavior changed)

> PR tạo tự động bởi DevSec Agent — chưa chạy test. Vui lòng chạy các bước trên trước khi merge.

## Risks / Notes

- PR được tạo tự động bởi DevSec Agent theo yêu cầu của @{requested_by}; hãy review kỹ diff trước khi merge.

## Checklist

- [ ] PR title is clear and scoped
- [ ] Targets the correct base branch (`develop` for features, `main` for release)
- [ ] Docs updated for user-visible or API changes
- [x] No secrets committed (`.env`, tokens, keys)
- [ ] DB migrations / new env vars documented if added
- [ ] Backward compatibility considered (response envelope, role-based access)
"""


async def create_fix_pr(finding_id: int, requested_by: str = "agent") -> dict:
    """
    Tạo GitHub PR để fix một finding cụ thể.
    - Dependency CVE (Trivy/Snyk): tự parse package + fixed version → update package.json
    - Code finding (Semgrep/CodeQL): dùng Gemini generate patch → tạo PR với diff
    """
    # 1. Load finding
    async with AsyncSessionLocal() as db:
        f = await db.get(Finding, finding_id)
        if not f:
            return {"ok": False, "error": "finding_not_found"}

    finding_dict = _finding_to_dict(f)
    tool = (f.tool or "").lower()
    branch_name = f"fix/devsec-{finding_id}-{f.rule_id.lower().replace('/', '-')[:30]}"
    pr_title = f"fix: [{f.severity.upper()}] {f.rule_id} (finding #{finding_id})"

    try:
        default_branch = await gh.get_default_branch()
        base_sha = await gh.get_branch_sha(default_branch)
        await gh.create_branch(branch_name, base_sha)
    except Exception as e:
        return {"ok": False, "error": f"branch_creation_failed: {e}"}

    # 2. Generate fix
    if tool in ("trivy", "dependencycheck", "snyk"):
        result = await _fix_dependency(f, branch_name, finding_dict)
    else:
        result = await _fix_code(f, branch_name, finding_dict)

    if not result["ok"]:
        return result

    # 3. Create PR
    try:
        pr_body = _build_pr_body(f, finding_id, result, requested_by)
        pr_url = await gh.create_pull_request(pr_title, pr_body, branch_name, default_branch)
        # Record the PR on the finding so the verification loop can re-check it later.
        async with AsyncSessionLocal() as db:
            row = await db.get(Finding, finding_id)
            if row is not None:
                row.fix_pr_url = pr_url
                row.fix_pr_branch = branch_name
                row.fix_status = "pr_open"
                await db.commit()
        return {"ok": True, "pr_url": pr_url, "branch": branch_name}
    except Exception as e:
        return {"ok": False, "error": f"pr_creation_failed: {e}"}


async def _fix_dependency(f: Finding, branch: str, finding_dict: dict) -> dict:
    """Parse fixed version từ Trivy/Snyk message và update package.json."""
    msg = f.message or ""

    # Parse fixed version từ Trivy message format
    fixed_match = re.search(r"Fixed Version:\s*([\d.]+)", msg)
    pkg_match = re.search(r"Package:\s*(\S+)", msg)

    if not fixed_match or not pkg_match:
        # Dùng Gemini để extract nếu regex không match
        prompt = f"""Extract package name and fixed version from this vulnerability message.
Return JSON only: {{"package": "name", "fixed_version": "x.y.z"}}
Message: {msg[:500]}"""
        try:
            raw = (await _gemini_generate(prompt)).lstrip("```json").rstrip("```").strip()
            data = json.loads(raw)
            pkg_name = data.get("package", "")
            fixed_ver = data.get("fixed_version", "")
        except Exception:
            return {"ok": False, "error": "cannot_parse_fixed_version"}
    else:
        pkg_name = pkg_match.group(1).strip()
        fixed_ver = fixed_match.group(1).strip()

    if not pkg_name or not fixed_ver:
        return {"ok": False, "error": "missing_package_or_version"}

    # Tìm package.json trong repo (thử be/ và fe/ trước)
    for pkg_path in ("be/package.json", "fe/package.json", "package.json"):
        try:
            file_data = await gh.get_file(pkg_path, branch)
            pkg_json = json.loads(file_data["content"])

            updated = False
            for section in ("dependencies", "devDependencies"):
                if pkg_name in pkg_json.get(section, {}):
                    pkg_json[section][pkg_name] = f"^{fixed_ver}"
                    updated = True
                    break

            if not updated:
                continue

            new_content = json.dumps(pkg_json, indent=2) + "\n"
            await gh.update_file(
                pkg_path, branch, new_content, file_data["sha"],
                f"fix(deps): bump {pkg_name} to {fixed_ver} (#{f.id} {f.rule_id})"
            )
            return {
                "ok": True,
                "description": f"Bumped `{pkg_name}` → `^{fixed_ver}` in `{pkg_path}`"
            }
        except Exception:
            continue

    return {"ok": False, "error": "package_not_found_in_any_package_json"}


async def _fix_code(f: Finding, branch: str, finding_dict: dict) -> dict:
    """Dùng Gemini generate patch cho code finding, commit vào branch."""
    if not f.file_path:
        return {"ok": False, "error": "no_file_path"}

    # Lấy file content
    try:
        default_branch = await gh.get_default_branch()
        file_data = await gh.get_file(f.file_path, default_branch)
    except Exception as e:
        return {"ok": False, "error": f"cannot_fetch_file: {e}"}

    prompt = f"""Bạn là security engineer. Fix lỗ hổng bảo mật sau trong file TypeScript/JavaScript.

Finding:
- Rule: {f.rule_id}
- Tool: {f.tool}
- Line: {f.line_number}
- Message: {f.message}

File content (first 100 lines):
{chr(10).join(file_data["content"].splitlines()[:100])}

Trả về JSON: {{"fixed_content": "<toàn bộ nội dung file sau khi fix>", "description": "<mô tả ngắn thay đổi>"}}
Chỉ fix đúng lỗ hổng, không thay đổi logic khác."""

    try:
        raw = (await _gemini_generate(prompt)).lstrip("```json").rstrip("```").strip()
        data = json.loads(raw)
        fixed_content = data.get("fixed_content", "")
        description = data.get("description", "AI-generated fix")
    except Exception as e:
        return {"ok": False, "error": f"gemini_fix_failed: {e}"}

    if not fixed_content or fixed_content == file_data["content"]:
        return {"ok": False, "error": "no_change_generated"}

    try:
        await gh.update_file(
            f.file_path, branch, fixed_content, file_data["sha"],
            f"fix(security): {f.rule_id} at line {f.line_number} (finding #{f.id})"
        )
        return {"ok": True, "description": description}
    except Exception as e:
        return {"ok": False, "error": f"commit_failed: {e}"}


async def get_stats() -> dict:
    """Return aggregate counts by severity and status."""
    async with AsyncSessionLocal() as db:
        all_findings = (await db.execute(select(Finding))).scalars().all()
        stats: dict = {"total": len(all_findings), "by_severity": {}, "by_status": {}}
        for f in all_findings:
            stats["by_severity"][f.severity] = stats["by_severity"].get(f.severity, 0) + 1
            stats["by_status"][f.status] = stats["by_status"].get(f.status, 0) + 1
        return stats


# --- Gemini function declarations (passed to model) ---

TOOL_DECLARATIONS = [
    {
        "name": "list_findings",
        "description": "List security findings, optionally filtered by severity (critical/high/medium/low) and/or status (pending_review/ai_analyzed/approved/revoked).",
        "parameters": {
            "type": "object",
            "properties": {
                "severity": {"type": "string", "description": "Filter by severity level"},
                "status": {"type": "string", "description": "Filter by review status"},
                "limit": {"type": "integer", "description": "Max results to return (default 10)"},
            },
        },
    },
    {
        "name": "get_finding",
        "description": "Get full detail of a finding by its numeric ID.",
        "parameters": {
            "type": "object",
            "properties": {
                "finding_id": {"type": "integer", "description": "Finding ID"},
            },
            "required": ["finding_id"],
        },
    },
    {
        "name": "approve_finding",
        "description": "Mark a finding as approved. MUST only call after explicit user confirmation.",
        "parameters": {
            "type": "object",
            "properties": {
                "finding_id": {"type": "integer"},
                "reason": {"type": "string", "description": "Justification (min 20 chars)"},
                "approved_by": {"type": "string", "description": "Slack user who approved"},
            },
            "required": ["finding_id", "reason"],
        },
    },
    {
        "name": "revoke_finding",
        "description": "Revoke approval of a finding. MUST only call after explicit user confirmation.",
        "parameters": {
            "type": "object",
            "properties": {
                "finding_id": {"type": "integer"},
                "reason": {"type": "string"},
                "revoked_by": {"type": "string"},
            },
            "required": ["finding_id", "reason"],
        },
    },
    {
        "name": "get_stats",
        "description": "Return aggregate security stats: total findings, breakdown by severity and status.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "create_fix_pr",
        "description": (
            "Tạo GitHub Pull Request để fix một finding bảo mật. "
            "Với dependency CVE (Trivy/Snyk): tự update package.json lên version đã fix. "
            "Với code finding (Semgrep): dùng AI generate patch. "
            "PHẢI hỏi xác nhận user trước khi gọi tool này."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "finding_id": {"type": "integer", "description": "Finding ID cần fix"},
                "requested_by": {"type": "string", "description": "Slack user ID người yêu cầu"},
            },
            "required": ["finding_id"],
        },
    },
]

TOOL_FN_MAP = {
    "list_findings": list_findings,
    "get_finding": get_finding,
    "approve_finding": approve_finding,
    "revoke_finding": revoke_finding,
    "get_stats": get_stats,
    "create_fix_pr": create_fix_pr,
}


def _finding_to_dict(f: Finding) -> dict:
    return {
        "id": f.id,
        "rule_id": f.rule_id,
        "tool": f.tool,
        "severity": f.severity,
        "message": f.message,
        "file_path": f.file_path,
        "line_number": f.line_number,
        "cwe_id": f.cwe_id,
        "cvss_score": f.cvss_score,
        "owasp_category": f.owasp_category,
        "status": f.status,
        "github_run_id": f.github_run_id,
        "ai_explanation": f.ai_explanation,
        "ai_remediation_diff": f.ai_remediation_diff,
        "ai_triage_verdict": f.ai_triage_verdict,
        "ai_triage_reason": f.ai_triage_reason,
        "fix_pr_url": f.fix_pr_url,
        "fix_status": f.fix_status,
        "correlation_group": f.correlation_group,
        "approved_by": f.approved_by,
        "approval_reason": f.approval_reason,
        "created_at": f.created_at.isoformat() if f.created_at else None,
    }
