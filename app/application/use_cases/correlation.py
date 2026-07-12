"""Cross-finding correlation use case.

Group findings that share a likely root cause into a single logical issue, so a
reviewer triages one group instead of N near-duplicate rows. Grouping is fully
deterministic (a pure sha256 key over CWE + module + rule family); an optional
LLM pass only names the root cause in Vietnamese for presentation.

This use case depends only on the application ports (FindingRepository,
LLMGateway); concrete adapters are injected. See docs/spec/correlation.md for the
full specification.
"""
from __future__ import annotations

import hashlib

from app.shared.config import settings
from app.application.dto.correlation import CorrelationGroupDTO
from app.infrastructure.repositories.finding_repository import SqlAlchemyFindingRepository



# --- Module-level pure helpers (deterministic, unit-testable) ----------------


def rule_family(rule_id: str) -> str:
    """The rule's family.

    Split rule_id on '.' and join the first three segments back with '.'. If the
    rule_id has no '.', return it unchanged. An empty rule_id yields ''.
    """
    if not rule_id:
        return ""
    if "." not in rule_id:
        return rule_id
    return ".".join(rule_id.split(".")[:3])


def top_dir(file_path: str | None) -> str:
    """Top-level directory of a path.

    Backslashes are normalized to forward slashes first. Returns '' when the path
    is empty or has only a single segment (no directory component).
    """
    if not file_path:
        return ""
    normalized = file_path.replace("\\", "/").strip("/")
    if "/" not in normalized:
        return ""
    return normalized.split("/")[0]


def correlation_key(finding) -> str:
    """Deterministic 16-hex root-cause key for a finding.

    The base string is built from (cwe_id or '') | top_dir(file_path) |
    rule_family(rule_id). When both cwe_id and file_path are empty, fall back to
    the raw rule_id as the base so the finding becomes its own group. The base is
    lowercased before hashing, so the key is stable across runs.

    `finding` is any object exposing .cwe_id, .file_path and .rule_id.
    """
    cwe_id = getattr(finding, "cwe_id", None) or ""
    file_path = getattr(finding, "file_path", None) or ""
    rule_id = getattr(finding, "rule_id", None) or ""

    if not cwe_id and not file_path:
        base = rule_id
    else:
        base = "|".join([cwe_id, top_dir(file_path), rule_family(rule_id)])

    digest = hashlib.sha256(base.lower().encode("utf-8")).hexdigest()
    return digest[:16]


def severity_rank(severity: str | None) -> int:
    """Rank a severity string so groups can be ordered by it.

    critical=4, high=3, medium=2, low=1, anything else (or None) = 0.
    """
    return {"critical": 4, "high": 3, "medium": 2, "low": 1}.get(
        (severity or "").lower(), 0
    )


# --- Use case ----------------------------------------------------------------


class CorrelateFindingsUseCase:
    """Bucket findings by deterministic root-cause key and persist the grouping.

    Returns one DTO per bucket that holds more than one finding (singletons are
    not "groups"). Persistence is best-effort and degrades gracefully: an LLM
    failure falls back to a deterministic label, and any unexpected error makes
    execute return an empty list rather than propagate.
    """

    def __init__(self, repo: SqlAlchemyFindingRepository, llm: LLMGateway) -> None:
        self._repo = repo
        self._llm = llm

    async def execute(
        self,
        severity: str | None = None,
        status: str | None = None,
        limit: int = 200,
    ) -> list[CorrelationGroupDTO]:
        try:
            effective_limit = min(limit, settings.correlation_max_findings)
            findings = await self._repo.list(
                severity=severity, status=status, limit=effective_limit
            )

            # Bucket every finding by its computed root-cause key.
            buckets: dict[str, list] = {}
            for finding in findings:
                key = correlation_key(finding)
                buckets.setdefault(key, []).append(finding)

            # Persist the key on every finding (not only grouped ones) so a future
            # GROUP BY can reconstruct groups without recompute. A failed update on
            # one finding must not abort the rest.
            for key, members in buckets.items():
                for finding in members:
                    if getattr(finding, "correlation_group", None) != key:
                        try:
                            await self._repo.update_fields(
                                finding.id, correlation_group=key
                            )
                        except Exception:
                            # Keep persistence resilient; skip the failed one.
                            continue

            # Build one DTO per multi-member bucket.
            groups: list[CorrelationGroupDTO] = []
            for key, members in buckets.items():
                if len(members) <= 1:
                    continue
                groups.append(await self._build_group(key, members))

            # Highest severity first, then largest group first.
            groups.sort(
                key=lambda g: (severity_rank(g.max_severity), g.count), reverse=True
            )
            return groups
        except Exception:
            # Any unexpected failure degrades to "no correlations".
            return []

    async def _build_group(self, key: str, members: list) -> CorrelationGroupDTO:
        """Assemble a single CorrelationGroupDTO from a bucket's members."""
        finding_ids = [m.id for m in members]
        count = len(members)

        top_member = max(members, key=lambda m: severity_rank(m.severity))
        max_severity = top_member.severity or ""

        cwe_id = next((m.cwe_id for m in members if m.cwe_id), None)

        sample_message = (members[0].message or "")[:160]

        root_cause = await self._root_cause_label(members, cwe_id, count)

        return CorrelationGroupDTO(
            group_id=key,
            root_cause=root_cause,
            finding_ids=finding_ids,
            count=count,
            max_severity=max_severity,
            cwe_id=cwe_id,
            sample_message=sample_message,
        )

    async def _root_cause_label(
        self, members: list, cwe_id: str | None, count: int
    ) -> str:
        """One-line Vietnamese root-cause label, with a deterministic fallback.

        Uses the LLM only when available; any empty result or exception degrades
        to the deterministic label below.
        """
        first = members[0]
        directory = top_dir(first.file_path)
        fallback = (
            f"{cwe_id or rule_family(first.rule_id)} "
            f"trong {directory or 'dự án'} ({count} findings)"
        )

        if not self._llm.available():
            return fallback

        try:
            samples = [m.message for m in members[:3] if m.message]
            sample_block = "\n".join(f"- {s}" for s in samples)
            prompt = (
                "Bạn là chuyên gia bảo mật. Hãy đặt MỘT DÒNG nhãn nguyên nhân gốc "
                "(root cause) bằng tiếng Việt cho nhóm cảnh báo sau. Chỉ trả về "
                "đúng một dòng, không giải thích.\n"
                f"CWE: {cwe_id or 'không rõ'}\n"
                f"Thư mục: {directory or 'không rõ'}\n"
                f"Một vài thông điệp mẫu:\n{sample_block}"
            )
            text = await self._llm.generate_text(prompt)
            label = (text or "").strip().splitlines()[0].strip() if text else ""
            if not label:
                return fallback
            return label[:120]
        except Exception:
            return fallback
