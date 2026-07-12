"""
Single-turn LLM call for /explain — structured Vietnamese output.
Uses the active LLM_PROVIDER (deepseek/openai/anthropic/gemini) via get_llm(),
so it respects the same provider as the agent graph.
"""
import json
import logging

from langchain_core.messages import HumanMessage

from app.infrastructure.databases.engine import AsyncSessionLocal
from app.infrastructure.llm.factory import get_llm
from app.domain.entities.finding import Finding

logger = logging.getLogger(__name__)

EXPLAIN_PROMPT = """Phân tích lỗ hổng bảo mật sau và trả về JSON với các trường:
- explanation: giải thích lỗ hổng bằng tiếng Việt (2-3 câu)
- impact: tác động nếu bị khai thác
- remediation: hướng dẫn khắc phục ngắn gọn
- remediation_diff: unified diff minh họa cách fix (nếu có file_path)
- confidence: high/medium/low

Finding:
{finding_json}

Trả về JSON thuần, không markdown.
"""


async def explain_finding(finding_id: int) -> str:
    async with AsyncSessionLocal() as db:
        f = await db.get(Finding, finding_id)
        if not f:
            return f"❌ Không tìm thấy finding #{finding_id}"

        prompt = EXPLAIN_PROMPT.format(finding_json=json.dumps({
            "rule_id": f.rule_id,
            "tool": f.tool,
            "severity": f.severity,
            "message": f.message,
            "file_path": f.file_path,
            "line_number": f.line_number,
            "cwe_id": f.cwe_id,
        }, ensure_ascii=False))

        try:
            llm = get_llm(temperature=0)
            response = await llm.ainvoke([HumanMessage(content=prompt)])
            raw = (response.content or "").strip().lstrip("```json").rstrip("```").strip()
            analysis = json.loads(raw)
        except Exception:
            logger.exception("explain_finding failed for finding %s", finding_id)
            return "❌ LLM phân tích thất bại. Vui lòng thử lại."

        # Persist analysis
        f.ai_explanation = analysis.get("explanation")
        f.ai_remediation_diff = analysis.get("remediation_diff")
        f.ai_confidence = analysis.get("confidence")
        f.status = "ai_analyzed"
        await db.commit()

        icon = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}.get(f.severity, "⚪")
        return (
            f"{icon} *Finding #{finding_id}* — `{f.rule_id}` ({f.tool})\n\n"
            f"*Giải thích:* {analysis.get('explanation', '')}\n\n"
            f"*Tác động:* {analysis.get('impact', '')}\n\n"
            f"*Khắc phục:* {analysis.get('remediation', '')}\n\n"
            + (f"```diff\n{analysis['remediation_diff']}\n```" if analysis.get('remediation_diff') else "")
            + f"\n_Confidence: {analysis.get('confidence', 'N/A')}_"
        )
