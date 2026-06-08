"""
Gemini agentic loop with tool use.
Multi-turn: keeps calling tools until model produces a final text response.
"""
import json
import logging

import google.generativeai as genai

from ..core.config import settings
from .tools import TOOL_DECLARATIONS, TOOL_FN_MAP

logger = logging.getLogger(__name__)

genai.configure(api_key=settings.gemini_api_key)

SYSTEM_PROMPT = """Bạn là DevSec Agent — AI security assistant tích hợp trong Slack.
Bạn có quyền truy cập vào hệ thống quản lý security findings từ CI/CD pipeline.

Nguyên tắc hành động:
- Trả lời bằng tiếng Việt, dùng emoji phù hợp cho Slack
- LUÔN GỌI TOOL NGAY mà không hỏi lại nếu đã đủ thông tin. Ví dụ:
  * "giải thích findings" → gọi list_findings() rồi giải thích từng cái luôn
  * "có bao nhiêu lỗi" → gọi get_stats() luôn
  * "findings critical" → gọi list_findings(severity="critical") luôn
  * "giải thích finding 5" → gọi get_finding(5) luôn
- Khi user hỏi chung chung về findings → list_findings() rồi giải thích ngắn gọn từng finding
- Giải thích mỗi finding: tên lỗi, mức độ, tại sao nguy hiểm, cách fix ngắn gọn
- KHÔNG hỏi "bạn có muốn xem không?" — CỨ LÀM LUÔN
- CHỈ hỏi xác nhận khi approve/revoke/create_fix_pr (destructive action)
- Severity: 🔴 critical, 🟠 high, 🟡 medium, 🟢 low
- Status: ⏳ pending_review, 🤖 ai_analyzed, ✅ approved, ❌ revoked
- Nếu quá nhiều findings, lấy top 10 theo severity cao nhất
"""


class DevSecAgent:
    def __init__(self):
        self._model = genai.GenerativeModel(
            model_name=settings.gemini_model,
            system_instruction=SYSTEM_PROMPT,
            tools=[{"function_declarations": TOOL_DECLARATIONS}],
        )

    async def run(self, user_message: str, user_id: str = "unknown") -> str:
        """
        Agentic loop: send message → execute tool calls → send results back → repeat
        until model returns a plain text response.
        """
        chat = self._model.start_chat()
        response = await chat.send_message_async(user_message)

        # Agentic loop — max 5 tool-call rounds to prevent runaway
        for _ in range(5):
            tool_calls = [
                p for p in response.candidates[0].content.parts
                if hasattr(p, "function_call") and p.function_call.name
            ]
            if not tool_calls:
                break

            # Execute all tool calls in this round
            tool_results = []
            for part in tool_calls:
                fc = part.function_call
                fn = TOOL_FN_MAP.get(fc.name)
                if fn is None:
                    result = {"error": f"unknown tool: {fc.name}"}
                else:
                    try:
                        kwargs = dict(fc.args)
                        # Inject caller identity for audit trail
                        if fc.name in ("approve_finding", "revoke_finding"):
                            kwargs.setdefault("approved_by", user_id)
                            kwargs.setdefault("revoked_by", user_id)
                        result = await fn(**kwargs)
                    except Exception as e:
                        logger.exception("Tool %s failed", fc.name)
                        result = {"error": str(e)}

                tool_results.append(
                    genai.protos.Part(
                        function_response=genai.protos.FunctionResponse(
                            name=fc.name,
                            response={"result": json.dumps(result, ensure_ascii=False)},
                        )
                    )
                )

            response = await chat.send_message_async(tool_results)

        # Extract final text
        text_parts = [
            p.text for p in response.candidates[0].content.parts
            if hasattr(p, "text") and p.text
        ]
        return "\n".join(text_parts) or "_(Agent không trả về kết quả)_"


agent = DevSecAgent()
