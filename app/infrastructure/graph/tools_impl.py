"""
Agent tool definitions — each function is exposed to Gemini as a callable tool.
The agent decides which tools to call based on user intent.
"""
import json
import logging
import re
from datetime import datetime, timezone

import httpx
import yaml

from google import genai
from sqlalchemy import func, select

from app.shared.config import settings
from app.infrastructure.databases.engine import AsyncSessionLocal
from app.domain.entities.finding import Finding
from app.infrastructure.integrations import github_client as gh
from app.infrastructure.graph.hitl import request_confirmation

logger = logging.getLogger(__name__)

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
    logger.debug("list_findings severity=%r status=%r limit=%d", severity, status, limit)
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
    logger.debug("get_finding id=%d", finding_id)
    async with AsyncSessionLocal() as db:
        f = await db.get(Finding, finding_id)
        return _finding_to_dict(f) if f else None


async def approve_finding(finding_id: int, reason: str, approved_by: str = "agent") -> dict:
    """Approve a finding after human confirmation."""
    logger.info("approve_finding id=%d by=%r reason=%.80r", finding_id, approved_by, reason)
    async with AsyncSessionLocal() as db:
        f = await db.get(Finding, finding_id)
        if not f:
            logger.warning("approve_finding id=%d not found", finding_id)
            return {"ok": False, "error": "not_found"}
        if f.status == "approved":
            logger.warning("approve_finding id=%d already approved", finding_id)
            return {"ok": False, "error": "already_approved"}
        f.status = "approved"
        f.approved_by = approved_by
        f.approved_at = datetime.now(timezone.utc)
        f.approval_reason = reason
        await db.commit()
        logger.info("approve_finding id=%d committed", finding_id)
        return {"ok": True, "finding_id": finding_id, "status": "approved"}


async def revoke_finding(finding_id: int, reason: str, revoked_by: str = "agent") -> dict:
    """Revoke a previously approved finding."""
    logger.info("revoke_finding id=%d by=%r reason=%.80r", finding_id, revoked_by, reason)
    async with AsyncSessionLocal() as db:
        f = await db.get(Finding, finding_id)
        if not f:
            logger.warning("revoke_finding id=%d not found", finding_id)
            return {"ok": False, "error": "not_found"}
        if f.status == "revoked":
            logger.warning("revoke_finding id=%d already revoked", finding_id)
            return {"ok": False, "error": "already_revoked"}
        f.status = "revoked"
        f.approval_reason = f"[revoked by {revoked_by}] {reason}"
        await db.commit()
        logger.info("revoke_finding id=%d committed", finding_id)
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
    logger.info("create_fix_pr id=%d requested_by=%r", finding_id, requested_by)

    # 1. Load finding first so we can surface a meaningful confirmation prompt.
    async with AsyncSessionLocal() as db:
        f = await db.get(Finding, finding_id)
        if not f:
            logger.warning("create_fix_pr id=%d not found", finding_id)
            return {"ok": False, "error": "finding_not_found"}

        if f.fix_status in ("pr_open", "pr_merged"):
            logger.info(
                "create_fix_pr id=%d blocked: fix_status=%r pr_url=%r",
                finding_id, f.fix_status, f.fix_pr_url,
            )
            return {
                "ok": False,
                "error": "pr_already_exists",
                "fix_status": f.fix_status,
                "fix_pr_url": f.fix_pr_url,
            }

    request_confirmation(
        "create_fix_pr",
        f"Tạo PR fix finding #{finding_id} — {f.rule_id} ({f.severity})",
    )

    # Reload after resume (graph may have been suspended for a while).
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
    logger.info("create_fix_pr id=%d tool=%r branch=%r", finding_id, tool, branch_name)
    if tool in ("trivy", "dependencycheck", "snyk"):
        result = await _fix_dependency(f, branch_name, finding_dict)
    else:
        result = await _fix_code(f, branch_name, finding_dict)

    if not result["ok"]:
        logger.warning("create_fix_pr id=%d fix failed: %s", finding_id, result.get("error"))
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
        logger.info("create_fix_pr id=%d pr_url=%r", finding_id, pr_url)
        return {"ok": True, "pr_url": pr_url, "branch": branch_name}
    except Exception as e:
        logger.exception("create_fix_pr id=%d pr_creation_failed", finding_id)
        return {"ok": False, "error": f"pr_creation_failed: {e}"}


async def _fix_dependency(f: Finding, branch: str, finding_dict: dict) -> dict:
    """Parse fixed version từ Trivy/Snyk message và update package.json."""
    msg = f.message or ""

    # Parse package, installed version, and fixed version from Trivy/Snyk message.
    fixed_match = re.search(r"Fixed Version:\s*([\d][^\s,]+)", msg)
    vuln_match  = re.search(r"Installed Version:\s*([\d][^\s,]+)", msg)
    pkg_match   = re.search(r"Package:\s*(\S+)", msg)

    if not fixed_match or not pkg_match:
        # Fall back to Gemini when regex does not match.
        prompt = f"""Extract package name, installed (vulnerable) version, and fixed version from this vulnerability message.
Return JSON only: {{"package": "name", "installed_version": "x.y.z", "fixed_version": "x.y.z"}}
Message: {msg[:500]}"""
        try:
            raw = (await _gemini_generate(prompt)).lstrip("```json").rstrip("```").strip()
            data = json.loads(raw)
            pkg_name    = data.get("package", "")
            fixed_ver   = data.get("fixed_version", "")
            vuln_ver    = data.get("installed_version", "")
        except Exception:
            return {"ok": False, "error": "cannot_parse_fixed_version"}
    else:
        pkg_name  = pkg_match.group(1).strip()
        fixed_ver = fixed_match.group(1).strip()
        vuln_ver  = vuln_match.group(1).strip() if vuln_match else ""

    if not pkg_name or not fixed_ver:
        return {"ok": False, "error": "missing_package_or_version"}

    # Pass 1: package is a direct dependency — bump the declared version.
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

    # Pass 2: transitive dependency — three-strategy fallback.
    return await _fix_transitive_dependency(f, branch, pkg_name, fixed_ver, vuln_ver)


# ---------------------------------------------------------------------------
# Transitive dependency helpers
# ---------------------------------------------------------------------------

# Candidate locations for package.json — checked in priority order.
# Root comes last so monorepos with be/ or fe/ manifests are found first,
# but overrides always land in the first file that actually exists.
_PKG_JSON_PATHS = ("be/package.json", "fe/package.json", "package.json")


def _parse_semver(ver: str) -> tuple[int, int, int]:
    """Parse 'major.minor.patch[-tag]' → (major, minor, patch). Returns (0,0,0) on failure."""
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", ver.strip().lstrip("^~>=<"))
    if not m:
        return (0, 0, 0)
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


async def _detect_lockfile_type(branch: str) -> str:
    """Return 'pnpm', 'yarn', or 'npm' based on which lockfile exists at repo root."""
    for filename, ltype in (
        ("pnpm-lock.yaml", "pnpm"),
        ("yarn.lock", "yarn"),
        ("package-lock.json", "npm"),
    ):
        try:
            await gh.get_file(filename, branch)
            return ltype
        except Exception:
            continue
    return "pnpm"


async def _npm_same_major_fix(pkg_name: str, vulnerable_ver: str) -> str | None:
    """Strategy 1: query npm registry for the lowest patched version in the same major.

    Returns a version string if a same-major fix exists, None otherwise.
    """
    vuln = _parse_semver(vulnerable_ver)
    if vuln == (0, 0, 0):
        return None
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"https://registry.npmjs.org/{pkg_name}",
                headers={"Accept": "application/json"},
            )
            resp.raise_for_status()
            all_versions = resp.json().get("versions", {})
    except Exception:
        return None

    candidates: list[tuple[int, int, int, str]] = []
    for ver_str in all_versions:
        parsed = _parse_semver(ver_str)
        if parsed[0] == vuln[0] and parsed > vuln:
            candidates.append((*parsed, ver_str))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][3]


def _parents_from_pnpm(content: str, pkg_name: str) -> list[str]:
    """Return package names that directly depend on pkg_name in a pnpm lockfile."""
    try:
        data = yaml.safe_load(content)
    except Exception:
        return []
    parents: list[str] = []
    for section_key in ("packages", "snapshots"):
        for pkg_key, pkg_data in (data.get(section_key) or {}).items():
            if not isinstance(pkg_data, dict):
                continue
            if pkg_name in (pkg_data.get("dependencies") or {}):
                # pkg_key is like "/express@4.18.0" or "express@4.18.0"
                name = pkg_key.lstrip("/").split("@")[0].split("/")[-1]
                if name and name != pkg_name:
                    parents.append(name)
    return list(dict.fromkeys(parents))


def _parents_from_npm(content: str, pkg_name: str) -> list[str]:
    """Return package names that directly depend on pkg_name in a package-lock.json."""
    try:
        data = json.loads(content)
    except Exception:
        return []
    parents: list[str] = []
    for path, pkg_data in (data.get("packages") or {}).items():
        if not isinstance(pkg_data, dict):
            continue
        deps = {**pkg_data.get("dependencies", {}), **pkg_data.get("requires", {})}
        if pkg_name in deps:
            name = path.rstrip("/").split("/")[-1]
            if name and name != pkg_name:
                parents.append(name)
    return list(dict.fromkeys(parents))


def _parents_from_yarn(content: str, pkg_name: str) -> list[str]:
    """Return package names that directly depend on pkg_name in a yarn.lock."""
    parents: list[str] = []
    current: str | None = None
    in_deps = False
    for line in content.splitlines():
        if line and not line.startswith(" ") and not line.startswith("#") and line.endswith(":"):
            current = line.split("@")[0].lstrip('"').strip() or None
            in_deps = False
        elif line.strip() == "dependencies:":
            in_deps = True
        elif in_deps and line.startswith("    "):
            dep_name = line.strip().split(" ")[0].strip('"')
            if dep_name == pkg_name and current and current != pkg_name:
                parents.append(current)
        elif not line.strip():
            in_deps = False
    return list(dict.fromkeys(parents))


async def _find_direct_parent(branch: str, pkg_name: str) -> str | None:
    """Strategy 2: find the direct dependency (declared in package.json) that
    transitively pulls in pkg_name by cross-referencing the lockfile parents."""
    lockfile_parsers = [
        ("pnpm-lock.yaml", _parents_from_pnpm),
        ("yarn.lock", _parents_from_yarn),
        ("package-lock.json", _parents_from_npm),
    ]
    lockfile_parents: list[str] = []
    for filename, parser in lockfile_parsers:
        try:
            file_data = await gh.get_file(filename, branch)
            lockfile_parents = parser(file_data["content"], pkg_name)
            break
        except Exception:
            continue

    if not lockfile_parents:
        return None

    # Find which of those parents is a *direct* dependency in package.json.
    for pkg_path in _PKG_JSON_PATHS:
        try:
            file_data = await gh.get_file(pkg_path, branch)
            pkg_json = json.loads(file_data["content"])
            direct = {
                **pkg_json.get("dependencies", {}),
                **pkg_json.get("devDependencies", {}),
            }
            for parent in lockfile_parents:
                if parent in direct:
                    return parent
        except Exception:
            continue
    return None


async def _npm_latest_version(pkg_name: str) -> str | None:
    """Return the latest stable version of a package from the npm registry."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"https://registry.npmjs.org/{pkg_name}/latest",
                headers={"Accept": "application/json"},
            )
            resp.raise_for_status()
            return resp.json().get("version")
    except Exception:
        return None


async def _apply_override(
    f: Finding, branch: str, pkg_name: str, version: str, ltype: str, warn_breaking: bool
) -> dict:
    """Write a version override into the first package.json found in _PKG_JSON_PATHS."""
    file_data: dict | None = None
    found_path: str = ""
    for candidate in _PKG_JSON_PATHS:
        try:
            file_data = await gh.get_file(candidate, branch)
            found_path = candidate
            break
        except Exception:
            continue

    if file_data is None:
        return {
            "ok": False,
            "error": f"cannot_read_root_package_json (tried: {', '.join(_PKG_JSON_PATHS)})",
        }

    pkg_json = json.loads(file_data["content"])

    if ltype == "pnpm":
        pkg_json.setdefault("pnpm", {}).setdefault("overrides", {})[pkg_name] = f"^{version}"
        key_path = "pnpm.overrides"
    elif ltype == "yarn":
        pkg_json.setdefault("resolutions", {})[pkg_name] = f"^{version}"
        key_path = "resolutions"
    else:
        pkg_json.setdefault("overrides", {})[pkg_name] = f"^{version}"
        key_path = "overrides"

    await gh.update_file(
        found_path, branch, json.dumps(pkg_json, indent=2) + "\n", file_data["sha"],
        f"fix(deps): override transitive {pkg_name} to {version} (#{f.id} {f.rule_id})"
    )

    warning = (
        " BREAKING: fixed version is a major bump — test compatibility after merge."
        if warn_breaking else ""
    )
    return {
        "ok": True,
        "description": (
            f"`{pkg_name}` là transitive dependency — đã thêm `{key_path}` "
            f"`^{version}` vào `{found_path}`. Chạy lại lockfile sau khi merge.{warning}"
        ),
    }


async def _fix_transitive_dependency(
    f: Finding, branch: str, pkg_name: str, fixed_ver: str, vulnerable_ver: str = ""
) -> dict:
    """Three-strategy fix for transitive (indirect) dependencies.

    Strategy 1 — Same-major patch: query npm for a fix within the same major
    version as the vulnerable one. Safe to override — no breaking API changes.

    Strategy 2 — Update the parent: find the direct dependency that pulls in
    pkg_name and bump it to latest. The parent owns its internal API contract.

    Strategy 3 — Force override with breaking-change warning: no same-major
    patch and no identifiable parent. Override to the Trivy fixed version and
    warn the developer to verify compatibility.
    """
    ltype = await _detect_lockfile_type(branch)
    vuln_major  = _parse_semver(vulnerable_ver)[0]
    fixed_major = _parse_semver(fixed_ver)[0]

    # Strategy 1: same-major fix exists → safe override.
    if vulnerable_ver and vuln_major == fixed_major:
        return await _apply_override(f, branch, pkg_name, fixed_ver, ltype, warn_breaking=False)

    same_major_ver = await _npm_same_major_fix(pkg_name, vulnerable_ver) if vulnerable_ver else None
    if same_major_ver:
        return await _apply_override(f, branch, pkg_name, same_major_ver, ltype, warn_breaking=False)

    # Strategy 2: bump the direct dependency that pulls in the vulnerable package.
    parent = await _find_direct_parent(branch, pkg_name)
    if parent:
        latest_parent = await _npm_latest_version(parent)
        if latest_parent:
            for pkg_path in ("package.json", "be/package.json", "fe/package.json"):
                try:
                    file_data = await gh.get_file(pkg_path, branch)
                    pkg_json   = json.loads(file_data["content"])
                    updated    = False
                    for section in ("dependencies", "devDependencies"):
                        if parent in pkg_json.get(section, {}):
                            pkg_json[section][parent] = f"^{latest_parent}"
                            updated = True
                            break
                    if not updated:
                        continue
                    await gh.update_file(
                        pkg_path, branch, json.dumps(pkg_json, indent=2) + "\n", file_data["sha"],
                        f"fix(deps): bump {parent} to {latest_parent} to resolve {pkg_name} CVE (#{f.id})"
                    )
                    return {
                        "ok": True,
                        "description": (
                            f"`{pkg_name}` là transitive dependency của `{parent}` — "
                            f"đã bump `{parent}` → `^{latest_parent}` trong `{pkg_path}`. "
                            f"Chạy lại lockfile sau khi merge."
                        ),
                    }
                except Exception:
                    continue

    # Strategy 3: no same-major patch, no identifiable parent — force override with warning.
    return await _apply_override(f, branch, pkg_name, fixed_ver, ltype, warn_breaking=True)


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
        total = (await db.execute(select(func.count()).select_from(Finding))).scalar_one()
        severity_rows = (await db.execute(
            select(Finding.severity, func.count()).group_by(Finding.severity)
        )).all()
        status_rows = (await db.execute(
            select(Finding.status, func.count()).group_by(Finding.status)
        )).all()
        return {
            "total": total,
            "by_severity": {row[0]: row[1] for row in severity_rows},
            "by_status": {row[0]: row[1] for row in status_rows},
        }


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
