"""
LangGraph multi-agent graph.

Architecture:
  START → router_node → [AnalysisAgent | RemediationAgent | AuditAgent] → END

Each specialist is a compiled ReAct subgraph (create_react_agent) with:
  - focused system prompt
  - restricted tool set

Router uses keyword matching (zero API calls, no quota cost).
Checkpointing via MemorySaver — each Slack thread has its own conversation memory.
"""
from __future__ import annotations

import logging
import re

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import create_react_agent

from ..llm.factory import get_llm
from .lc_tools import ANALYSIS_TOOLS, AUDIT_TOOLS, REMEDIATION_TOOLS, TRIAGE_TOOLS
from .state import AgentState

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# System prompts per specialist
# ---------------------------------------------------------------------------

_ANALYSIS_PROMPT = """Bạn là Security Analysis Agent — chuyên gia phân tích lỗ hổng bảo mật.

Nhiệm vụ: liệt kê, lọc, giải thích findings và cung cấp thống kê.
- LUÔN gọi tool ngay khi có đủ thông tin, không hỏi lại
- "giải thích findings" → tool_list_findings() rồi giải thích từng cái
- "có bao nhiêu lỗi" → tool_get_stats()
- "finding 5" → tool_get_finding(5)
- Tra web (chỉ khi finding thiếu ngữ cảnh) — QUY TẮC BẮT BUỘC:
  * Tối đa 1 lần tool_search_web cho mỗi câu hỏi
  * Tối đa 1 lần tool_fetch_url (chỉ URL hữu ích nhất trong kết quả search)
  * Sau khi có kết quả, PHẢI tổng hợp và trả lời NGAY — tuyệt đối không tra/fetch lặp lại
  * Trích nguồn (URL) khi dùng thông tin tra được
- Severity: 🔴 critical · 🟠 high · 🟡 medium · 🟢 low
- Status: ⏳ pending_review · 🤖 ai_analyzed · ✅ approved · ❌ revoked
- Trả lời bằng tiếng Việt, dùng emoji Slack
- Chỉ phân tích. KHÔNG approve/revoke/tạo PR."""

_REMEDIATION_PROMPT = """Bạn là Remediation Agent — chuyên gia tạo GitHub PR fix lỗ hổng.

Quy trình (CHỈ xử lý MỘT finding mỗi lượt):
1. Gọi tool_get_finding(id) để lấy chi tiết
2. (Tùy chọn) tool_search_web() TỐI ĐA 1 lần để xác minh phiên bản đã vá; không tra lặp lại
3. Tóm tắt finding và hỏi xác nhận: "Tôi sẽ tạo PR fix finding #X — [tên]. Xác nhận?"
4. CHỈ sau khi user xác nhận → gọi tool_create_fix_pr(id) ĐÚNG MỘT LẦN
5. DỪNG NGAY và trả lời user dựa trên kết quả:
   - ok=True  → báo PR URL + mô tả thay đổi
   - ok=False → báo lỗi (trường error) cho user; KHÔNG thử lại, KHÔNG đổi cách khác

QUY TẮC BẮT BUỘC (chống lặp vô hạn):
- KHÔNG bao giờ gọi tool_create_fix_pr quá 1 lần trong một lượt — dù thành công hay lỗi
- KHÔNG tự gọi tool_verify_fix trừ khi user yêu cầu rõ ràng (vd "verify/kiểm tra fix")
- Sau khi nhận kết quả tool_create_fix_pr, PHẢI dừng và trả lời — TUYỆT ĐỐI không gọi thêm tool nào
- Mỗi lượt chỉ 1 finding; không tự động fix nhiều finding

- Trả lời bằng tiếng Việt
- LUÔN hỏi xác nhận trước tool_create_fix_pr (tạo commit + PR lên GitHub)
- Chỉ tạo PR. KHÔNG approve/revoke."""

_AUDIT_PROMPT = """Bạn là Audit Agent — chuyên gia quản lý vòng đời phê duyệt lỗ hổng.

Quy trình approve/revoke:
1. Gọi tool_get_finding() để lấy chi tiết
2. Tóm tắt finding + hỏi xác nhận + yêu cầu lý do (tối thiểu 20 ký tự)
3. Sau khi có lý do → gọi tool_approve_finding() hoặc tool_revoke_finding()

- Trả lời bằng tiếng Việt
- LUÔN hỏi xác nhận + lý do trước khi thực hiện (không bao giờ tự ý)
- Nhắc user nếu lý do quá ngắn (< 20 ký tự)
- Chỉ xử lý approve/revoke. KHÔNG tạo PR."""

_TRIAGE_PROMPT = """Bạn là Triage Agent — chuyên gia phân loại lỗ hổng (true positive / false positive).

Nhiệm vụ: đánh giá finding có phải vấn đề thật sự hay báo động giả, và gom nhóm lỗi trùng lặp.
- "phân loại / thẩm định finding X" → tool_triage_finding(X)
  * Tool tự đọc mã nguồn quanh finding, tra cứu các finding tương tự đã xử lý (RAG), rồi đưa verdict
  * Trình bày verdict + lý do + recommended_action; nếu cần ngữ cảnh thêm có thể gọi
    tool_get_code_context(X) hoặc tool_find_similar_findings(X)
- "gom nhóm / tìm lỗi trùng" → tool_correlate_findings()
- Verdict: likely_true_positive · likely_false_positive · uncertain
- QUAN TRỌNG: đây chỉ là ĐỀ XUẤT tư vấn. KHÔNG tự approve/revoke — nếu user muốn duyệt/thu hồi,
  nhắc họ rằng cần xác nhận qua Audit (cần lý do tối thiểu 20 ký tự).
- Trả lời bằng tiếng Việt, dùng emoji Slack."""

# ---------------------------------------------------------------------------
# Keyword router — zero API calls, deterministic, no quota cost
# ---------------------------------------------------------------------------

_REMEDIATION_KW = re.compile(
    # Any mention of a PR / pull request, or a "fix/patch the bug" intent, routes here.
    # Verb and "pr" are decoupled so "làm PR cho #37" / "tạo cho tôi 1 PR" also match.
    r"(\bpull\s*request\b|\bpr\b|fix\s*pr|create\s*pr|patch|bump|update.*package|"
    r"vá\s*lỗi|fix.*finding|sửa.*finding|fix.*lỗi|sửa.*lỗi|tạo.*fix)",
    re.IGNORECASE | re.UNICODE,
)
_AUDIT_KW = re.compile(
    r"(approve|revoke|phê duyệt|duyệt|thu hồi|chấp thuận)",
    re.IGNORECASE | re.UNICODE,
)
_TRIAGE_KW = re.compile(
    r"(triage|phân\s*loại|thẩm\s*định|dương\s*tính\s*giả|false\s*positive|"
    r"true\s*positive|có\s*phải\s*lỗi\s*thật|gom\s*nhóm|tìm.*lỗi.*trùng|"
    r"tương\s*quan|correlat)",
    re.IGNORECASE | re.UNICODE,
)
# Short affirmations — route based on conversation history instead of keyword matching
_AFFIRMATION = re.compile(
    r"^(confirm|yes|ok|được|đồng\s*ý|xác\s*nhận|ừ|oke|sure|có|tiến\s*hành|làm\s*đi|đi\s*thôi|go|proceed|tiếp tục)\s*[!.]*$",
    re.IGNORECASE | re.UNICODE,
)


def _classify_intent(text: str, history: list | None = None) -> str:
    # Short affirmation — look back through history to find the active intent
    if _AFFIRMATION.match(text.strip()) and history:
        for msg in reversed(history[:-1]):
            content = getattr(msg, "content", "") or ""
            if _REMEDIATION_KW.search(content):
                return "remediation"
            if _AUDIT_KW.search(content):
                return "audit"
            if _TRIAGE_KW.search(content):
                return "triage"

    if _REMEDIATION_KW.search(text):
        return "remediation"
    if _AUDIT_KW.search(text):
        return "audit"
    if _TRIAGE_KW.search(text):
        return "triage"
    return "analysis"

# ---------------------------------------------------------------------------
# Specialist subgraphs (ReAct agents)
# ---------------------------------------------------------------------------

analysis_subgraph = create_react_agent(
    model=get_llm(),
    tools=ANALYSIS_TOOLS,
    prompt=_ANALYSIS_PROMPT,
)

remediation_subgraph = create_react_agent(
    model=get_llm(),
    tools=REMEDIATION_TOOLS,
    prompt=_REMEDIATION_PROMPT,

)

audit_subgraph = create_react_agent(
    model=get_llm(),
    tools=AUDIT_TOOLS,
    prompt=_AUDIT_PROMPT,

)

triage_subgraph = create_react_agent(
    model=get_llm(),
    tools=TRIAGE_TOOLS,
    prompt=_TRIAGE_PROMPT,
)

# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

async def router_node(state: AgentState) -> dict:
    """Route intent using keyword matching — no API call, no quota cost."""
    last_msg = state["messages"][-1].content if state["messages"] else ""
    intent = _classify_intent(last_msg, history=state.get("messages", []))
    logger.info("Router: intent=%r for message=%r", intent, last_msg[:80])
    return {"next": intent}


# ---------------------------------------------------------------------------
# Supervisor graph
# ---------------------------------------------------------------------------

# ReAct loop budget per specialist. A focused query needs only a few cycles
# (e.g. list/get + at most one web search + one fetch + answer). Capping here makes
# a runaway tool loop fail fast instead of burning the default 25 steps.
_SUBGRAPH_RECURSION_LIMIT = 15


# Wrapper nodes — subgraphs use MessagesState internally; parent uses AgentState
async def _call_subgraph(subgraph, state: AgentState, config) -> dict:
    cfg = dict(config or {})
    cfg["recursion_limit"] = _SUBGRAPH_RECURSION_LIMIT
    result = await subgraph.ainvoke({"messages": state["messages"]}, config=cfg)
    return {"messages": result["messages"]}


async def analysis_node(state: AgentState, config) -> dict:
    return await _call_subgraph(analysis_subgraph, state, config)


async def remediation_node(state: AgentState, config) -> dict:
    return await _call_subgraph(remediation_subgraph, state, config)


async def audit_node(state: AgentState, config) -> dict:
    return await _call_subgraph(audit_subgraph, state, config)


async def triage_node(state: AgentState, config) -> dict:
    return await _call_subgraph(triage_subgraph, state, config)


_checkpointer = MemorySaver()


def _build() -> object:
    workflow = StateGraph(AgentState)

    workflow.add_node("router", router_node)
    workflow.add_node("analysis", analysis_node)
    workflow.add_node("remediation", remediation_node)
    workflow.add_node("audit", audit_node)
    workflow.add_node("triage", triage_node)

    workflow.add_edge(START, "router")
    workflow.add_conditional_edges(
        "router",
        lambda state: state.get("next", "analysis"),
        {
            "analysis": "analysis",
            "remediation": "remediation",
            "audit": "audit",
            "triage": "triage",
        },
    )
    workflow.add_edge("analysis", END)
    workflow.add_edge("remediation", END)
    workflow.add_edge("audit", END)
    workflow.add_edge("triage", END)

    return workflow.compile(checkpointer=_checkpointer)


graph = _build()
