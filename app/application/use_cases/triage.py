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
from datetime import datetime, timezone

from app.shared.config import settings
from app.application.dto.triage import TriageResultDTO
from app.infrastructure.repositories.finding_repository import SqlAlchemyFindingRepository
from app.infrastructure.repositories.finding_retriever import LexicalFindingRetriever
from app.application.ports.ports import (
    CodeContextGateway,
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
        retriever: LexicalFindingRetriever,
    ) -> None:
        self._repo = repo
        self._code_ctx = code_ctx
        self._llm = llm
        self._retriever = retriever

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

            ctx = await self._code_ctx.get_context(
                finding.file_path,
                finding.line_number,
                radius=settings.triage_code_context_lines,
            )
            similars = await self._retriever.find_similar(
                finding, k=settings.similarity_top_k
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

            prompt = self._build_prompt(finding, ctx, similars)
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

    def _build_prompt(self, finding, ctx, similars) -> str:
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

        return (
            "Bạn là chuyên gia bảo mật ứng dụng đang phân loại một cảnh báo bảo mật "
            "(security finding) để xác định đây là vấn đề thật sự (true positive) hay "
            "báo động giả (false positive).\n\n"
            "Thông tin finding:\n"
            f"{finding_block}\n\n"
            f"{code_block}\n\n"
            f"{precedent_block}\n\n"
            "Hãy đánh giá, cân nhắc các yếu tố sau:\n"
            "- Đoạn mã có thực sự được gọi tới / có thể bị khai thác hay không "
            "(reachable / exploitable).\n"
            "- Đây có phải là mã test, fixture, hay dữ liệu mẫu hay không.\n"
            "- Các finding tương tự trước đây đã được xử lý như thế nào.\n\n"
            "Trả về DUY NHẤT một đối tượng JSON hợp lệ (không kèm giải thích bên "
            "ngoài JSON), theo đúng cấu trúc:\n"
            "{\n"
            '  "verdict": "likely_true_positive | likely_false_positive | uncertain",\n'
            '  "confidence": "high | medium | low",\n'
            '  "reasoning": "lý do bằng tiếng Việt, 2-4 câu",\n'
            '  "recommended_action": "approve | revoke | human_review"\n'
            "}"
        )
