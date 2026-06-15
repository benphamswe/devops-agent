"""
Direct Gemini call for /explain — structured Vietnamese output.
Not the agent loop; this is a single-turn analysis call.
"""
import json
import logging

from google import genai

from ..core.config import settings
from ..core.db import AsyncSessionLocal
from ..models.entities import Finding

logger = logging.getLogger(__name__)

_client: genai.Client | None = None


def _gemini_client() -> genai.Client:
    """Lazily build the google-genai client so import never requires a Gemini key.

    Pin to the Gemini Developer API with an explicit key. Without a key the SDK would
    fall back to ADC/OAuth and the Developer API rejects OAuth tokens with a confusing
    ACCESS_TOKEN_TYPE_UNSUPPORTED 401 — fail loudly instead.
    """
    global _client
    if _client is None:
        if not settings.gemini_api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Get a key (starts with 'AIza') from "
                "https://aistudio.google.com/apikey"
            )
        _client = genai.Client(api_key=settings.gemini_api_key, vertexai=False)
    return _client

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
            response = await _gemini_client().aio.models.generate_content(
                model=settings.gemini_model, contents=prompt
            )
            raw = (response.text or "").strip().lstrip("```json").rstrip("```").strip()
            analysis = json.loads(raw)
        except Exception:
            logger.exception("Gemini explain failed for finding %s", finding_id)
            return "❌ Gemini phân tích thất bại. Vui lòng thử lại."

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
