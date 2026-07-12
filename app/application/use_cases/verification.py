"""Fix-PR verification loop use case.

After create_fix_pr opens a PR (the finding carries fix_pr_branch + fix_pr_url),
this use case confirms — best-effort — that the fix actually addresses the finding,
using GitHub + existing data only. It performs no new scan and creates no commit,
then persists a fix_status and returns a FixVerificationDTO.

Two heuristic strategies are applied:

- Dependency findings (trivy / dependencycheck / snyk): parse the affected package
  and fixed version from the finding message, read package.json on the fix branch,
  and compare the installed version against the fixed version.
- Code findings: compare the flagged file's region around line_number on the fix
  branch vs the base branch; a content change at that location is treated as the
  fix landing.

Limitation: this verification is heuristic. Definitive proof that the vulnerability
class is gone requires the next CI scan. A rescan cross-check (matching the finding
against a newer CI run) is documented future work and is not implemented here.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from app.application.dto.verification import FixVerificationDTO
from app.application.ports.ports import CodeContextGateway
from app.infrastructure.repositories.finding_repository import SqlAlchemyFindingRepository

# Tools whose findings describe a vulnerable dependency that a version bump fixes.
DEPENDENCY_TOOLS = {"trivy", "dependencycheck", "snyk"}

# Candidate manifest locations, checked in order (monorepo backend / frontend / root).
PACKAGE_FILES = ("be/package.json", "fe/package.json", "package.json")

# How many lines of context on each side of the flagged line to compare.
CODE_WINDOW = 5


def version_ge(installed: str, required: str) -> bool:
    """True if installed version >= required version.

    Tolerates prefixes like ^, ~, >=, v and trailing junk. Compares the dotted
    numeric components (the leading integer of each component). On any parse
    failure, or if either side has no numeric component, returns False.
    """
    inst = _parse_version(installed)
    req = _parse_version(required)
    if not inst or not req:
        return False
    width = max(len(inst), len(req))
    inst += [0] * (width - len(inst))
    req += [0] * (width - len(req))
    return tuple(inst) >= tuple(req)


def _parse_version(raw: str) -> list[int]:
    """Strip a leading run of non-digits, split on '.', and take the leading
    integer of each component. Returns an empty list when nothing numeric is found.
    """
    if not raw:
        return []
    text = str(raw).strip()
    # Drop a leading run of non-digit characters (handles ^, ~, >=, v, etc.).
    text = re.sub(r"^[^0-9]+", "", text)
    if not text:
        return []
    components: list[int] = []
    for part in text.split("."):
        match = re.match(r"\d+", part)
        if match is None:
            break
        components.append(int(match.group(0)))
    return components


def _parse_dependency(message: str) -> tuple[str, str] | None:
    """Parse (package_name, fixed_version) from a dependency finding message.

    Prefers the upstream Trivy format (`Package: <name>` / `Fixed Version: <ver>`),
    then falls back to a generic pattern. Returns None when nothing parses.
    """
    if not message:
        return None
    pkg_match = re.search(r"Package:\s*([^\s,;]+)", message, re.IGNORECASE)
    fixed_match = re.search(r"Fixed\s*Version:\s*([^\s,;]+)", message, re.IGNORECASE)
    if pkg_match and fixed_match:
        return pkg_match.group(1).strip(), fixed_match.group(1).strip()
    # Generic fallback: "<name> ... fixed in <version>".
    generic = re.search(
        r"([A-Za-z0-9._@/\-]+).*?fixed(?:\s+in)?[:\s]+v?([0-9][0-9A-Za-z.\-]*)",
        message,
        re.IGNORECASE | re.DOTALL,
    )
    if generic:
        return generic.group(1).strip(), generic.group(2).strip()
    return None


class VerifyFixUseCase:
    """Confirm that an opened fix PR addresses its finding, then persist fix_status."""

    def __init__(self, repo: SqlAlchemyFindingRepository, code_ctx: CodeContextGateway) -> None:
        self._repo = repo
        self._code_ctx = code_ctx

    async def execute(self, finding_id: int) -> FixVerificationDTO:
        f = await self._repo.get(finding_id)
        if f is None:
            return FixVerificationDTO(
                finding_id=finding_id,
                fix_status="verification_failed",
                detail="Không tìm thấy finding.",
                method="none",
            )

        if not f.fix_pr_branch:
            return FixVerificationDTO(
                finding_id=finding_id,
                fix_status="verification_failed",
                detail="Chưa có PR fix để kiểm chứng.",
                pr_url=f.fix_pr_url,
                method="none",
            )

        tool = (f.tool or "").lower()
        try:
            if tool in DEPENDENCY_TOOLS:
                status, detail, method = await self._verify_dependency(f)
            else:
                status, detail, method = await self._verify_code(f)
        except Exception as exc:  # noqa: BLE001 - never raise to the caller.
            status = "verification_failed"
            detail = f"Lỗi không mong đợi khi kiểm chứng fix: {exc}"
            method = "dependency" if tool in DEPENDENCY_TOOLS else "code_diff"

        await self._repo.update_fields(
            finding_id,
            fix_status=status,
            fix_verified_at=datetime.now(timezone.utc),
        )
        return FixVerificationDTO(
            finding_id=finding_id,
            fix_status=status,
            detail=detail,
            pr_url=f.fix_pr_url,
            method=method,
        )

    async def _verify_dependency(self, f) -> tuple[str, str, str]:
        """Dependency strategy: compare installed vs fixed version in package.json."""
        parsed = _parse_dependency(f.message or "")
        if parsed is None:
            return (
                "verification_failed",
                "Không phân tích được tên package và phiên bản đã sửa từ nội dung finding.",
                "dependency",
            )
        pkg, fixed = parsed

        for pkg_path in PACKAGE_FILES:
            content = await self._code_ctx.get_file(pkg_path, f.fix_pr_branch)
            if not content:
                continue
            try:
                data = json.loads(content)
            except (json.JSONDecodeError, ValueError):
                continue
            installed = None
            for section in ("dependencies", "devDependencies"):
                deps = data.get(section)
                if isinstance(deps, dict) and pkg in deps:
                    installed = deps[pkg]
                    break
            if installed is None:
                # Package not in this manifest; keep looking in the next one.
                continue
            # First manifest that contains the package is authoritative; stop here.
            if version_ge(installed, fixed):
                return (
                    "verified_resolved",
                    f"`{pkg}` đã được nâng lên {installed} (>= {fixed}).",
                    "dependency",
                )
            return (
                "still_present",
                f"`{pkg}` vẫn ở phiên bản {installed} (chưa đạt {fixed}).",
                "dependency",
            )

        return (
            "verification_failed",
            f"Không tìm thấy package `{pkg}` trong bất kỳ package.json nào trên nhánh fix.",
            "dependency",
        )

    async def _verify_code(self, f) -> tuple[str, str, str]:
        """Code strategy: compare the region around line_number across branches."""
        if not f.file_path:
            return (
                "verification_failed",
                "Finding không có file_path để so sánh.",
                "code_diff",
            )

        default = await self._code_ctx.get_default_branch()
        base = await self._code_ctx.get_file(f.file_path, default)
        head = await self._code_ctx.get_file(f.file_path, f.fix_pr_branch)

        if head is None:
            return (
                "verification_failed",
                f"Không tìm thấy file `{f.file_path}` trên nhánh fix.",
                "code_diff",
            )
        if base is None:
            return (
                "verification_failed",
                f"Không có bản gốc của `{f.file_path}` trên nhánh `{default}` để so sánh.",
                "code_diff",
            )

        base_window = _window(base, f.line_number)
        head_window = _window(head, f.line_number)

        if base_window != head_window:
            where = f"quanh dòng {f.line_number}" if f.line_number else "trong file"
            return (
                "verified_resolved",
                f"Vùng code {where} đã thay đổi trên nhánh fix.",
                "code_diff",
            )
        return (
            "still_present",
            "Vùng code quanh finding chưa thay đổi.",
            "code_diff",
        )


def _window(text: str, line_number: int | None) -> list[str]:
    """Lines around line_number (1-based, +/- CODE_WINDOW). Whole file when None."""
    lines = text.splitlines()
    if not line_number:
        return lines
    start = max(0, line_number - 1 - CODE_WINDOW)
    end = line_number - 1 + CODE_WINDOW + 1
    return lines[start:end]
