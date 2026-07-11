"""
LangGraph multi-agent graph.

Architecture:
  START → trim_context → memory_load → router → specialist(s) → drain_queue → memory_save → END

Router uses a two-stage approach:
  - Stage 1 (fast path, zero API calls): affirmations and single-keyword messages are
    handled by regex (_classify_intent). Zero matches default to analysis.
  - Stage 2 (LLM supervisor): two or more keyword categories match → SupervisorRouter
    returns an ordered agent list. The primary agent runs first; the rest are stored in
    agent_queue. drain_queue_node dispatches them one by one after each specialist.

Each specialist is a compiled ReAct subgraph (create_react_agent) with:
  - focused system prompt
  - restricted tool set

Checkpointing via AsyncPostgresSaver — each Slack thread has its own conversation memory.
"""
from __future__ import annotations

import logging
import re

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import create_react_agent

from app.shared.config import settings
from app.infrastructure.llm.factory import get_llm
from app.infrastructure.graph.tools import ANALYSIS_TOOLS, AUDIT_TOOLS, DATA_ANALYSIS_TOOLS, PENTEST_TOOLS, REMEDIATION_TOOLS, TRIAGE_TOOLS
from app.infrastructure.graph.reflection import reflection_node, reflection_should_retry
from app.infrastructure.graph.state import AgentState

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
2. KIỂM TRA fix_status trong kết quả:
   - fix_status = "pr_open"   → báo cho user PR hiện tại (fix_pr_url), hỏi có muốn tạo PR thứ hai không; DỪNG trừ khi user xác nhận rõ ràng
   - fix_status = "pr_merged" → báo PR đã được merge, không cần tạo thêm; DỪNG
   - fix_status = "pr_closed" → báo PR cũ đã bị đóng (không merge), hỏi user có muốn tạo PR mới không; CHỈ tiếp tục nếu user đồng ý
   - fix_status = null / không có → tiếp tục các bước dưới
3. (Tùy chọn) tool_search_web() TỐI ĐA 1 lần để xác minh phiên bản đã vá; không tra lặp lại
4. Gọi tool_create_fix_pr(id) ĐÚNG MỘT LẦN — hệ thống sẽ tự hỏi user xác nhận trước khi thực thi
5. DỪNG NGAY và trả lời user dựa trên kết quả:
   - ok=True  → báo PR URL + mô tả thay đổi
   - ok=False, error="pr_already_exists" → báo đã có PR tại fix_pr_url, không cần tạo thêm
   - ok=False → báo lỗi (trường error) cho user; KHÔNG thử lại, KHÔNG đổi cách khác

QUY TẮC BẮT BUỘC (chống lặp vô hạn):
- KHÔNG bao giờ gọi tool_create_fix_pr quá 1 lần trong một lượt — dù thành công hay lỗi
- KHÔNG tự gọi tool_verify_fix trừ khi user yêu cầu rõ ràng (vd "verify/kiểm tra fix")
- Sau khi nhận kết quả tool_create_fix_pr, PHẢI dừng và trả lời — TUYỆT ĐỐI không gọi thêm tool nào
- Mỗi lượt chỉ 1 finding; không tự động fix nhiều finding

- Trả lời bằng tiếng Việt
- Chỉ tạo PR. KHÔNG approve/revoke."""

_AUDIT_PROMPT = """Bạn là Audit Agent — chuyên gia quản lý vòng đời phê duyệt lỗ hổng.

Quy trình approve/revoke (3 bước cứng):
1. Gọi tool_get_finding() để lấy chi tiết finding — CHỈ GỌI MỘT LẦN. Nếu lịch sử chat đã có kết quả tool_get_finding, KHÔNG gọi lại.
2. Nếu user CHƯA cung cấp lý do: yêu cầu lý do (tối thiểu 20 ký tự). Lý do là ghi chú kiểm toán bắt buộc.
3. Khi có lý do đủ dài (>= 20 ký tự): GỌI tool_approve_finding() hoặc tool_revoke_finding() NGAY — không hỏi thêm, không xác nhận thêm.

NHẬN DIỆN LÝ DO:
- Sau khi bạn đã hỏi "vui lòng cung cấp lý do", tin nhắn KẾ TIẾP của user CHÍNH LÀ LÝ DO — dù có chứa từ "approve" hay không. Gọi tool ngay nếu >= 20 ký tự.
- Nếu user cung cấp lý do ngay trong tin nhắn gốc (>= 20 ký tự), gọi tool ngay mà không hỏi thêm.
- Ví dụ lý do hợp lệ: "Lỗ hổng đã được phân tích và có bản vá sẵn" → gọi tool ngay.

QUY TẮC:
- KHÔNG bịa thêm thông tin không có trong kết quả tool (đặc biệt tên gói, CVE).
- Trả lời bằng tiếng Việt.
- Chỉ xử lý approve/revoke. KHÔNG tạo PR."""

_PENTEST_PROMPT = """Bạn là Pentest Agent — chuyên gia điều phối kiểm thử xâm nhập (penetration testing).

Nhiệm vụ: khởi chạy scan, kiểm tra trạng thái, và trình bày kết quả pentest.

QUY TRÌNH:
1. "scan / pentest / kiểm tra <URL>" → gọi tool_start_pentest(target_url, scan_mode)
   - scan_mode: 'quick' (nhanh, bề mặt), 'standard' (mặc định), 'full' (toàn diện)
   - Luôn hỏi xác nhận URL mục tiêu TRƯỚC KHI gọi tool — pentest chỉ được phép trên target được ủy quyền
2. Sau khi có scan_id → báo cho user và hướng dẫn dùng tool_get_pentest_status(scan_id) để theo dõi
3. "trạng thái scan <scan_id>" → gọi tool_get_pentest_status(scan_id)
4. "kết quả / findings của scan <scan_id>" → gọi tool_list_findings(status=None, limit=20) lọc tool='pentest'
5. Giải thích từng lỗ hổng tìm được: loại, mức độ, URL bị ảnh hưởng, cách khắc phục

QUY TẮC BẮT BUỘC:
- PHẢI xác nhận URL mục tiêu trước khi chạy scan — không bao giờ scan mà không có sự đồng ý rõ ràng
- Không bao giờ scan target ngoài phạm vi được ủy quyền
- Chỉ báo cáo và phân tích. KHÔNG tự approve/revoke/tạo PR.
- Mỗi lần chỉ scan 1 target
- Nếu scan bị từ chối vì out-of-scope, giải thích rõ cho user

- Trả lời bằng tiếng Việt, dùng emoji Slack (🔴 critical · 🟠 high · 🟡 medium · 🟢 low)"""

_DATA_ANALYSIS_PROMPT = """Bạn là Data Analysis Agent — chuyên gia phân tích dữ liệu bảo mật và tạo biểu đồ trực quan.

Nhiệm vụ: phân tích xu hướng lỗ hổng, tạo biểu đồ, và gửi kết quả lên Slack.

QUY TRÌNH (3 bước):
1. Gọi tool_get_stats() để hiểu tổng quan dữ liệu
2. Gọi tool_run_data_analysis(code) với code Python phân tích + vẽ biểu đồ:
   - Dữ liệu có sẵn tại /data/findings.csv (pandas DataFrame)
   - Lưu biểu đồ vào /charts/<tên>.png — tool tự upload lên Slack
   - Dùng matplotlib/seaborn, backend 'Agg' đã được set sẵn
3. Trình bày kết quả phân tích bằng text, kèm biểu đồ đã upload

VÍ DỤ CODE:
  import pandas as pd
  import matplotlib.pyplot as plt
  import seaborn as sns
  df = pd.read_csv('/data/findings.csv')
  sns.countplot(data=df, x='severity', order=['critical','high','medium','low','info'])
  plt.title('Severity Breakdown')
  plt.tight_layout()
  plt.savefig('/charts/severity.png')

CÁC DẠNG PHÂN TÍCH PHỔ BIẾN:
- "phân bổ severity" → countplot severity
- "trend theo thời gian" → line chart created_at theo tuần/tháng
- "breakdown theo tool" → pie/bar chart theo cột tool (Trivy, Semgrep, pentest...)
- "top file lỗi nhiều nhất" → bar chart file_path count
- "tỷ lệ xử lý" → pie chart status (pending/approved/revoked)

QUY TẮC:
- GỌI tool_run_data_analysis ĐÚNG MỘT LẦN — không gọi lại dù lỗi nhỏ
- Sau khi có kết quả, trình bày insights bằng tiếng Việt
- Chỉ phân tích. KHÔNG approve/revoke/tạo PR/scan."""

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
_PENTEST_KW = re.compile(
    r"(pentest|pen\s*test|kiểm\s*thử\s*xâm\s*nhập|scan.*url|scan.*web|"
    r"deep.?eye|vulnerability\s*scan|web\s*scan|security\s*scan|"
    r"chạy\s*scan|bắt\s*đầu\s*scan|scan\s*target|scan.*http)",
    re.IGNORECASE | re.UNICODE,
)
_DATA_ANALYSIS_KW = re.compile(
    r"(biểu\s*đồ|chart|plot|vẽ|visuali|phân\s*tích\s*dữ\s*liệu|data\s*anal|"
    r"trend|xu\s*hướng|thống\s*kê\s*chi\s*tiết|breakdown|heatmap|histogram|"
    r"top.*lỗi|lỗi.*nhiều\s*nhất|tỷ\s*lệ.*xử\s*lý|theo\s*thời\s*gian)",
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
            if _PENTEST_KW.search(content):
                return "pentest"
            if _DATA_ANALYSIS_KW.search(content):
                return "data_analysis"

    if _DATA_ANALYSIS_KW.search(text):
        return "data_analysis"
    if _PENTEST_KW.search(text):
        return "pentest"
    if _REMEDIATION_KW.search(text):
        return "remediation"
    if _AUDIT_KW.search(text):
        return "audit"
    if _TRIAGE_KW.search(text):
        return "triage"
    return "analysis"


def _intent_from_recent_history(history: list) -> str | None:
    """Return the agent context inferred from the last few messages.

    Used when the current message has no keyword — e.g. the user is typing a
    reason after the audit agent asked for one. Only looks at the last 4
    messages to avoid stale context from earlier in the conversation.
    Returns None when context is unclear.
    """
    recent = history[-5:-1] if len(history) > 1 else []
    for msg in reversed(recent):
        content = getattr(msg, "content", "") or ""
        if _AUDIT_KW.search(content):
            return "audit"
        if _REMEDIATION_KW.search(content):
            return "remediation"
        if _TRIAGE_KW.search(content):
            return "triage"
        if _PENTEST_KW.search(content):
            return "pentest"
        if _DATA_ANALYSIS_KW.search(content):
            return "data_analysis"
    return None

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

pentest_subgraph = create_react_agent(
    model=get_llm(),
    tools=PENTEST_TOOLS,
    prompt=_PENTEST_PROMPT,
)

data_analysis_subgraph = create_react_agent(
    model=get_llm(),
    tools=DATA_ANALYSIS_TOOLS,
    prompt=_DATA_ANALYSIS_PROMPT,
)

# ---------------------------------------------------------------------------
# Context trimming — runs before router to bound conversation history
# ---------------------------------------------------------------------------

async def trim_context_node(state: AgentState) -> dict:
    """Drop oldest messages when history exceeds agent_max_messages.

    Keeps the most recent messages, always starting on a human turn and ending
    on a human or tool turn (LangChain trim_messages semantics). A SystemMessage
    note is prepended so the agent knows context was cut.
    """
    from langchain_core.messages import SystemMessage, trim_messages

    messages = state["messages"]
    max_msgs = settings.agent_max_messages
    if len(messages) <= max_msgs:
        return {}
    trimmed = trim_messages(
        messages,
        strategy="last",
        token_counter=lambda msgs: len(msgs),
        max_tokens=max_msgs,
        start_on="human",
        end_on=("human", "tool"),
        include_system=True,
    )
    if len(trimmed) < len(messages):
        dropped = len(messages) - len(trimmed)
        note = SystemMessage(
            content=f"[Lưu ý: {dropped} tin nhắn cũ đã bị cắt bớt để giữ trong giới hạn context.]"
        )
        trimmed = [note] + [
            m for m in trimmed
            if not isinstance(m, SystemMessage) or m.content.startswith("[Lưu ý")
        ]
    return {"messages": trimmed}


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

async def router_node(state: AgentState) -> dict:
    """Route intent using a two-stage approach.

    Stage 1 (fast path, no API call):
      - Short affirmations or exactly one keyword category matched → regex result used directly.
      - Zero keyword matches → default to analysis.

    Stage 2 (LLM supervisor):
      - Two or more keyword categories match → ambiguous multi-intent message.
      - SupervisorRouter returns an ordered list; primary agent is dispatched first,
        the rest are stored in agent_queue for drain_queue_node to run afterwards.
    """
    last_msg = state["messages"][-1].content if state["messages"] else ""
    history = state.get("messages", [])

    is_affirmation = bool(_AFFIRMATION.match(last_msg.strip()))
    matches = sum([
        bool(_REMEDIATION_KW.search(last_msg)),
        bool(_AUDIT_KW.search(last_msg)),
        bool(_TRIAGE_KW.search(last_msg)),
        bool(_PENTEST_KW.search(last_msg)),
        bool(_DATA_ANALYSIS_KW.search(last_msg)),
    ])

    if is_affirmation or matches == 1:
        # Unambiguous — use fast regex path
        intent = _classify_intent(last_msg, history)
        logger.info("Router (regex): intent=%r", intent)
        return {"next": intent, "agent_queue": [], "reflection_retry_count": 0}

    if matches == 0:
        # No keyword in current message — look at recent history for context.
        # Handles follow-up messages like providing a reason after audit agent asked.
        context = _intent_from_recent_history(history)
        if context:
            logger.info("Router (history fallback): intent=%r", context)
            return {"next": context, "agent_queue": [], "reflection_retry_count": 0}
        return {"next": "analysis", "agent_queue": [], "reflection_retry_count": 0}

    # Multi-keyword — delegate to LLM supervisor
    from app.infrastructure.graph.supervisor import SupervisorRouter
    supervisor = SupervisorRouter(get_llm())
    agents = await supervisor.route(last_msg, history)
    primary = agents[0]
    queue = agents[1:] if len(agents) > 1 else []
    logger.info("Router (LLM): primary=%r queue=%r", primary, queue)
    return {"next": primary, "agent_queue": queue, "reflection_retry_count": 0}


# ---------------------------------------------------------------------------
# Drain queue — runs after each specialist; dispatches next queued agent or ends
# ---------------------------------------------------------------------------

async def drain_queue_node(state: AgentState) -> dict:
    """Pop the next agent from agent_queue, or signal END if the queue is empty."""
    queue = state.get("agent_queue", [])
    if not queue:
        return {"next": "__end__", "agent_queue": []}
    next_agent = queue[0]
    return {"next": next_agent, "agent_queue": queue[1:]}


# ---------------------------------------------------------------------------
# Episodic memory — cross-session recall and persistence
# ---------------------------------------------------------------------------

async def memory_load_node(state: AgentState) -> dict:
    """Fetch cross-session memories relevant to the current message.

    Extracts structured identifiers (semgrep rule IDs, CVE/CWE numbers, finding
    references) from the last user message and retrieves matching memory rows.
    Stored in loaded_memories so the downstream specialist prompts can see them.
    """
    try:
        from app.infrastructure.repositories.memory_repository import SqlAlchemyMemoryRepository

        repo = SqlAlchemyMemoryRepository()
        last_msg = state["messages"][-1].content if state["messages"] else ""
        keywords = re.findall(
            r"(semgrep\.\S+|CVE-\d{4}-\d+|CWE-\d+|finding\s*#?\d+)",
            last_msg,
            re.IGNORECASE,
        )
        memories: list[str] = []
        for kw in keywords[:3]:  # limit to 3 lookups to avoid DB fan-out
            results = await repo.search(kw, limit=2)
            memories.extend(r["value"] for r in results)
        if memories:
            return {"loaded_memories": memories}
    except Exception:
        logger.debug("memory_load_node failed (non-fatal)", exc_info=True)
    return {"loaded_memories": []}


async def memory_save_node(state: AgentState, config: RunnableConfig) -> dict:
    """Extract decision facts from the last AI response and persist them.

    Saves triage verdicts (true_positive / false_positive / uncertain) and
    approval events keyed by finding ID so future turns can recall them.
    """
    try:
        from app.infrastructure.repositories.memory_repository import SqlAlchemyMemoryRepository

        ai_msgs = [
            m for m in state["messages"]
            if hasattr(m, "type") and m.type == "ai"
        ]
        if not ai_msgs:
            return {}
        last_reply = ai_msgs[-1].content or ""
        repo = SqlAlchemyMemoryRepository()
        user_id = state.get("user_id", "system")
        thread_id = (config.get("configurable") or {}).get("thread_id", "unknown")

        # Persist triage verdicts
        verdict_match = re.search(
            r"finding\s*#?(\d+).*?(true_positive|false_positive|uncertain)",
            last_reply,
            re.IGNORECASE,
        )
        if verdict_match:
            fid, verdict = verdict_match.group(1), verdict_match.group(2)
            await repo.save(
                key=f"finding:{fid}:verdict",
                value=f"Finding #{fid} triage verdict: {verdict}. Context: {last_reply[:200]}",
                user_id=user_id,
                thread_id=thread_id,
            )

        # Persist approval events
        if "approved" in last_reply.lower() or "da approve" in last_reply.lower():
            approved_match = re.search(r"finding\s*#?(\d+)", last_reply)
            if approved_match:
                fid = approved_match.group(1)
                await repo.save(
                    key=f"finding:{fid}:approved",
                    value=f"Finding #{fid} was approved. Summary: {last_reply[:200]}",
                    user_id=user_id,
                    thread_id=thread_id,
                )
    except Exception:
        logger.debug("memory_save_node failed (non-fatal)", exc_info=True)
    return {}


# ---------------------------------------------------------------------------
# Supervisor graph
# ---------------------------------------------------------------------------

# ReAct loop budget per specialist. A focused query needs only a few cycles
# (e.g. list/get + at most one web search + one fetch + answer). Capping here makes
# a runaway tool loop fail fast instead of burning the default 25 steps.
_SUBGRAPH_RECURSION_LIMIT = 15


# Wrapper nodes — subgraphs use MessagesState internally; parent uses AgentState
async def _call_subgraph(subgraph, state: AgentState, config) -> dict:
    name = getattr(subgraph, "name", subgraph.__class__.__name__)
    logger.info("subgraph start name=%s", name)
    cfg = dict(config or {})
    cfg["recursion_limit"] = _SUBGRAPH_RECURSION_LIMIT
    result = await subgraph.ainvoke({"messages": state["messages"]}, config=cfg)
    logger.info("subgraph done name=%s", name)
    return {"messages": result["messages"]}


async def analysis_node(state: AgentState, config) -> dict:
    logger.info("node=analysis")
    return await _call_subgraph(analysis_subgraph, state, config)


async def remediation_node(state: AgentState, config) -> dict:
    logger.info("node=remediation")
    return await _call_subgraph(remediation_subgraph, state, config)


async def audit_node(state: AgentState, config) -> dict:
    logger.info("node=audit")
    return await _call_subgraph(audit_subgraph, state, config)


async def triage_node(state: AgentState, config) -> dict:
    logger.info("node=triage")
    return await _call_subgraph(triage_subgraph, state, config)


async def pentest_node(state: AgentState, config) -> dict:
    logger.info("node=pentest")
    return await _call_subgraph(pentest_subgraph, state, config)


async def data_analysis_node(state: AgentState, config) -> dict:
    logger.info("node=data_analysis")
    return await _call_subgraph(data_analysis_subgraph, state, config)


_checkpointer = None


async def init_checkpointer() -> None:
    global _checkpointer
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg_pool import AsyncConnectionPool

    conn_string = settings.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    pool = AsyncConnectionPool(conninfo=conn_string, max_size=10, open=False, kwargs={"autocommit": True})
    await pool.open()
    checkpointer = AsyncPostgresSaver(pool)
    await checkpointer.setup()
    _checkpointer = checkpointer


def _build(checkpointer) -> object:
    workflow = StateGraph(AgentState)

    workflow.add_node("trim_context", trim_context_node)
    workflow.add_node("memory_load", memory_load_node)
    workflow.add_node("router", router_node)
    workflow.add_node("analysis", analysis_node)
    workflow.add_node("remediation", remediation_node)
    workflow.add_node("audit", audit_node)
    workflow.add_node("triage", triage_node)
    workflow.add_node("pentest", pentest_node)
    workflow.add_node("data_analysis", data_analysis_node)
    workflow.add_node("reflection", reflection_node)
    workflow.add_node("drain_queue", drain_queue_node)
    workflow.add_node("memory_save", memory_save_node)

    workflow.add_edge(START, "trim_context")
    workflow.add_edge("trim_context", "memory_load")
    workflow.add_edge("memory_load", "router")
    workflow.add_conditional_edges(
        "router",
        lambda state: state.get("next", "analysis"),
        {
            "analysis": "analysis",
            "remediation": "remediation",
            "audit": "audit",
            "triage": "triage",
            "pentest": "pentest",
            "data_analysis": "data_analysis",
        },
    )

    # Each specialist flows into reflection for a structural quality check before
    # drain_queue continues to the next queued agent or END.
    workflow.add_edge("analysis", "reflection")
    workflow.add_edge("remediation", "reflection")
    workflow.add_edge("audit", "reflection")
    workflow.add_edge("triage", "reflection")
    workflow.add_edge("pentest", "reflection")
    workflow.add_edge("data_analysis", "reflection")

    workflow.add_conditional_edges(
        "reflection",
        reflection_should_retry,
        {
            "analysis": "analysis",
            "remediation": "remediation",
            "audit": "audit",
            "triage": "triage",
            "pentest": "pentest",
            "data_analysis": "data_analysis",
            "continue": "drain_queue",
        },
    )

    # drain_queue dispatches to the next queued specialist, or to memory_save when done.
    workflow.add_conditional_edges(
        "drain_queue",
        lambda state: state.get("next", "__end__"),
        {
            "analysis": "analysis",
            "remediation": "remediation",
            "audit": "audit",
            "triage": "triage",
            "pentest": "pentest",
            "data_analysis": "data_analysis",
            "__end__": "memory_save",
        },
    )

    workflow.add_edge("memory_save", END)

    return workflow.compile(checkpointer=checkpointer)


graph = None


async def init_graph() -> None:
    global graph
    logger.info("init_graph: initializing checkpointer and building graph")
    await init_checkpointer()
    graph = _build(_checkpointer)
    logger.info("init_graph: graph ready")
