"""Autonomous-triage use case.

Business rules for deciding whether a security finding is a likely true positive
or a false positive. The use case reads the source code around the finding, recalls
how similar past findings were resolved (RAG), asks an LLM for a verdict, and
persists that verdict as ADVISORY metadata only.

Hard invariant: triage is advisory. It NEVER changes status, approved_by, or
approval_reason -- only the human approval flow may touch those. See
docs/spec/triage.md for the full specification.

This use case depends only on the application ports (FindingRepository,
CodeContextGateway, LLMGateway, FindingRetriever); concrete adapters are injected.
"""
import asyncio
from datetime import datetime, timezone

from app.shared.config import settings
from app.application.dto.research import CVEResearchResultDTO
from app.application.dto.triage import TriageResultDTO
from app.infrastructure.repositories.finding_repository import SqlAlchemyFindingRepository
from app.application.ports.ports import (
    CodeContextGateway,
    DeepResearchGateway,
    FindingRetriever,
    LLMGateway,
)

_VALID_VERDICTS = {"likely_true_positive", "likely_false_positive", "uncertain"}
_VALID_CONFIDENCE = {"high", "medium", "low"}
_VALID_ACTIONS = {"approve", "revoke", "human_review"}

_DEFAULT_REASONING = "Không đủ căn cứ để kết luận; cần con người xem xét."


class TriageFindingUseCase:
    """Run autonomous triage for a single finding and persist an advisory verdict."""

    def __init__(
        self,
        repo: SqlAlchemyFindingRepository,
        code_ctx: CodeContextGateway,
        llm: LLMGateway,
        retriever: FindingRetriever,
        deep_research: DeepResearchGateway | None = None,
    ) -> None:
        self._repo = repo
        self._code_ctx = code_ctx
        self._llm = llm
        self._retriever = retriever
        self._deep_research = deep_research

    async def execute(self, finding_id: int) -> TriageResultDTO:
        try:
            finding = await self._repo.get(finding_id)
            if finding is None:
                return TriageResultDTO(
                    finding_id=finding_id,
                    verdict="uncertain",
                    confidence="low",
                    reasoning="Không tìm thấy finding.",
                    recommended_action="human_review",
                    similar_count=0,
                )

            # Run code context, similar-finding retrieval, fingerprint precedents,
            # and deep CVE research in parallel to minimise latency.
            tasks: list = [
                self._code_ctx.get_context(
                    finding.file_path,
                    finding.line_number,
                    radius=settings.triage_code_context_lines,
                ),
                self._retriever.find_similar(finding, k=settings.similarity_top_k),
                self._repo.find_triaged_by_fingerprint(
                    finding.rule_id,
                    finding.cwe_id,
                    exclude_id=finding_id,
                ),
            ]
            if self._deep_research is not None:
                tasks.append(
                    self._deep_research.research_cve(_make_research_query(finding))
                )

            results = await asyncio.gather(*tasks, return_exceptions=True)

            ctx = results[0] if not isinstance(results[0], Exception) else None
            similars = results[1] if not isinstance(results[1], Exception) else []
            fingerprint_verdicts = (
                results[2] if not isinstance(results[2], Exception) else []
            )
            cve_research: CVEResearchResultDTO | None = (
                results[3]
                if len(results) > 3 and not isinstance(results[3], Exception)
                else None
            )

            if not self._llm.available():
                return TriageResultDTO(
                    finding_id=finding_id,
                    verdict="uncertain",
                    confidence="low",
                    reasoning=(
                        "LLM hiện không khả dụng nên không thể phân loại tự động; "
                        "cần con người xem xét."
                    ),
                    recommended_action="human_review",
                    similar_count=len(similars),
                )

            prompt = self._build_prompt(finding, ctx, similars, cve_research, fingerprint_verdicts)
            data = await self._llm.generate_json(prompt)

            verdict, confidence, action, reasoning = self._normalize(data)

            # Persist ADVISORY metadata only. Never touch status / approved_by /
            # approval_reason -- those belong to the human approval flow.
            await self._repo.update_fields(
                finding_id,
                ai_triage_verdict=verdict,
                ai_triage_reason=reasoning,
                triaged_at=datetime.now(timezone.utc),
            )

            return TriageResultDTO(
                finding_id=finding_id,
                verdict=verdict,
                confidence=confidence,
                reasoning=reasoning,
                recommended_action=action,
                similar_count=len(similars),
            )
        except Exception:
            # Triage must never raise to the caller; degrade to human review.
            return TriageResultDTO(
                finding_id=finding_id,
                verdict="uncertain",
                confidence="low",
                reasoning=(
                    "Đã xảy ra lỗi không mong đợi trong quá trình phân loại tự động; "
                    "cần con người xem xét."
                ),
                recommended_action="human_review",
                similar_count=0,
            )

    def _normalize(self, data: dict) -> tuple[str, str, str, str]:
        """Validate and coerce the raw LLM JSON into a safe verdict tuple."""
        if not isinstance(data, dict):
            data = {}

        verdict = str(data.get("verdict") or "").strip()
        if verdict not in _VALID_VERDICTS:
            verdict = "uncertain"

        confidence = str(data.get("confidence") or "").strip()
        if confidence not in _VALID_CONFIDENCE:
            confidence = "medium"

        action = str(data.get("recommended_action") or "").strip()
        if action not in _VALID_ACTIONS:
            action = "human_review"

        # Enforce that destructive/auto actions match the verdict.
        if action == "revoke" and verdict != "likely_false_positive":
            action = "human_review"
        if action == "approve" and verdict != "likely_true_positive":
            action = "human_review"

        reasoning = str(data.get("reasoning") or "").strip()
        if not reasoning:
            reasoning = _DEFAULT_REASONING

        return verdict, confidence, action, reasoning

    def _build_prompt(
        self,
        finding,
        ctx,
        similars,
        cve_research: "CVEResearchResultDTO | None" = None,
        fingerprint_verdicts: list | None = None,
    ) -> str:
        """Build the Vietnamese triage prompt fed to the LLM."""
        location = finding.file_path or "không rõ"
        if finding.line_number is not None:
            location = f"{location}:{finding.line_number}"

        finding_block = "\n".join(
            [
                f"- Rule ID: {finding.rule_id}",
                f"- Công cụ: {finding.tool}",
                f"- Mức độ: {finding.severity}",
                f"- Mô tả: {finding.message}",
                f"- CWE: {finding.cwe_id or 'không có'}",
                f"- Vị trí: {location}",
            ]
        )

        if ctx is not None and getattr(ctx, "available", False):
            code_block = (
                f"Đoạn mã nguồn xung quanh ({ctx.file_path}, dòng "
                f"{ctx.start_line}-{ctx.end_line}):\n```\n{ctx.snippet}\n```"
            )
        else:
            code_block = (
                "Không lấy được mã nguồn xung quanh finding này (file không "
                "khả dụng)."
            )

        if similars:
            lines = []
            for s in similars:
                lines.append(
                    f"- Rule ID: {s.rule_id} | Trạng thái: {s.status} | "
                    f"Cách xử lý: {s.resolution}"
                )
            precedent_block = (
                "Các finding tương tự trong quá khứ và cách chúng đã được xử lý:\n"
                + "\n".join(lines)
            )
        else:
            precedent_block = "Không có finding tương tự nào trong quá khứ."

        if fingerprint_verdicts:
            fp_lines = []
            for f in fingerprint_verdicts:
                verdict_label = f.ai_triage_verdict or "chưa có"
                reason_short = (f.ai_triage_reason or "")[:200]
                fp_lines.append(
                    f"- Finding #{f.id} (tool={f.tool}, severity={f.severity}): "
                    f"verdict={verdict_label} | {reason_short}"
                )
            fingerprint_block = (
                f"Precedent CHÍNH XÁC — cùng rule_id ({finding.rule_id})"
                + (f" và CWE ({finding.cwe_id})" if finding.cwe_id else "")
                + " đã được triage trước đây:\n"
                + "\n".join(fp_lines)
                + "\nHãy ưu tiên nhất quán với các precedent này trừ khi có lý do cụ thể."
            )
        else:
            fingerprint_block = ""

        if cve_research is not None and cve_research.summary:
            patch_str = (
                "có" if cve_research.patch_available
                else "chưa có" if cve_research.patch_available is False
                else "không rõ"
            )
            poc_str = (
                "có" if cve_research.poc_available
                else "chưa có" if cve_research.poc_available is False
                else "không rõ"
            )
            cve_block = (
                "Thông tin nghiên cứu CVE/advisory từ web:\n"
                f"- Tóm tắt: {cve_research.summary}\n"
                f"- Patch: {patch_str}"
                + (f" (fix version: {cve_research.fix_version})" if cve_research.fix_version else "")
                + f"\n- PoC/Exploit công khai: {poc_str}"
                + (f"\n- CVSS: {cve_research.cvss_score}" if cve_research.cvss_score is not None else "")
                + (f"\n- Phiên bản bị ảnh hưởng: {cve_research.affected_versions}" if cve_research.affected_versions else "")
            )
        else:
            cve_block = "Không có thông tin CVE/advisory bổ sung từ web."

        return (
            "Bạn là chuyên gia bảo mật ứng dụng đang phân loại một cảnh báo bảo mật "
            "(security finding) để xác định đây là vấn đề thật sự (true positive) hay "
            "báo động giả (false positive).\n\n"
            "Thông tin finding:\n"
            f"{finding_block}\n\n"
            f"{code_block}\n\n"
            + (f"{fingerprint_block}\n\n" if fingerprint_block else "")
            + f"{precedent_block}\n\n"
            f"{cve_block}\n\n"
            "Hãy đánh giá, cân nhắc các yếu tố sau:\n"
            "- Đoạn mã có thực sự được gọi tới / có thể bị khai thác hay không "
            "(reachable / exploitable).\n"
            "- Đây có phải là mã test, fixture, hay dữ liệu mẫu hay không.\n"
            "- Các finding tương tự trước đây đã được xử lý như thế nào.\n"
            "- Patch và PoC có sẵn hay không (dựa trên thông tin CVE/advisory).\n\n"
            "Trả về DUY NHẤT một đối tượng JSON hợp lệ (không kèm giải thích bên "
            "ngoài JSON), theo đúng cấu trúc:\n"
            "{\n"
            '  "verdict": "likely_true_positive | likely_false_positive | uncertain",\n'
            '  "confidence": "high | medium | low",\n'
            '  "reasoning": "lý do bằng tiếng Việt, 2-4 câu",\n'
            '  "recommended_action": "approve | revoke | human_review"\n'
            "}"
        )


def _make_research_query(finding) -> str:
    """Build a concise research query from a finding's identifiers."""
    parts: list[str] = []
    if finding.rule_id:
        parts.append(finding.rule_id)
    if finding.cwe_id:
        parts.append(finding.cwe_id)
    if finding.message:
        parts.append(finding.message[:120])
    if finding.tool:
        parts.append(finding.tool)
    return " ".join(parts)
