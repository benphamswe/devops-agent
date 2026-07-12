"""Unit tests for six quality attributes — no DB, no LLM, no HTTP.

Each test class targets one attribute and demonstrates the key mechanism
with a fake/stub so the committee can see it working in isolation.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage


# ---------------------------------------------------------------------------
# 1. Memory — nodes/memory.py
# ---------------------------------------------------------------------------

class TestMemory:
    """memory_load_node and memory_save_node behave correctly."""

    @pytest.mark.asyncio
    async def test_memory_load_returns_empty_list_when_store_unavailable(self):
        """Graceful degradation when PostgresStore is not initialised."""
        from app.infrastructure.graph import nodes
        import app.infrastructure.graph.nodes.memory as mem_mod

        original = mem_mod.long_term_store
        mem_mod.long_term_store = None  # simulate missing store

        state = {"messages": [HumanMessage(content="triage finding 5")], "user_id": "u1"}
        try:
            result = await mem_mod.memory_load_node(state)
        finally:
            mem_mod.long_term_store = original

        assert result == {"loaded_memories": []}

    @pytest.mark.asyncio
    async def test_memory_load_queries_store_when_available(self):
        """When store is present, memories are returned in loaded_memories."""
        import app.infrastructure.graph.nodes.memory as mem_mod

        fake_result = MagicMock()
        fake_result.key = "cve-2021-44228"
        fake_result.value = {"content": "Log4Shell critical RCE"}

        fake_store = AsyncMock()
        fake_store.asearch = AsyncMock(return_value=[fake_result])

        original = mem_mod.long_term_store
        mem_mod.long_term_store = fake_store

        state = {
            "messages": [HumanMessage(content="CVE-2021-44228")],
            "user_id": "u1",
        }
        try:
            result = await mem_mod.memory_load_node(state)
        finally:
            mem_mod.long_term_store = original

        assert any("Log4Shell" in m for m in result.get("loaded_memories", []))

    @pytest.mark.asyncio
    async def test_memory_save_extracts_verdict(self, monkeypatch):
        """memory_save_node persists a verdict extracted from the AI reply."""
        import app.infrastructure.graph.nodes.memory as mem_mod

        saved: list[dict] = []

        class FakeRepo:
            async def search(self, keyword, limit=2):
                return []
            async def get_by_key(self, key, user_id):
                return None
            async def save(self, **kwargs):
                saved.append(kwargs)

        monkeypatch.setattr(
            mem_mod,
            "SqlAlchemyMemoryRepository",
            lambda: FakeRepo(),
        )

        ai_reply = "Kết luận finding #42 verdict: likely_true_positive với độ tin cậy cao."
        state = {
            "messages": [AIMessage(content=ai_reply)],
            "user_id": "u1",
            "next": "triage",
        }
        config = {"configurable": {"thread_id": "ch:ts", "user_id": "u1"}}
        await mem_mod.memory_save_node(state, config)

        assert any("42" in s.get("key", "") for s in saved), "verdict not persisted"


# ---------------------------------------------------------------------------
# 2. Checkpointing — thread isolation
# ---------------------------------------------------------------------------

class TestCheckpointing:
    """Thread ID scoping produces independent configuration objects."""

    def test_different_threads_produce_different_config(self):
        """Each Slack thread maps to a unique config.configurable.thread_id."""
        from app.shared.run_context import make_config

        cfg_a = make_config(thread_id="C001:1700000001.0", user_id="u1")
        cfg_b = make_config(thread_id="C001:1700000002.0", user_id="u1")

        tid_a = cfg_a["configurable"]["thread_id"]
        tid_b = cfg_b["configurable"]["thread_id"]

        assert tid_a != tid_b, "different thread timestamps must yield different thread_id"

    def test_same_thread_same_config(self):
        """Same channel+ts always produces the same thread_id."""
        from app.shared.run_context import make_config

        cfg_a = make_config(thread_id="C001:1700000001.0", user_id="u1")
        cfg_b = make_config(thread_id="C001:1700000001.0", user_id="u2")

        assert cfg_a["configurable"]["thread_id"] == cfg_b["configurable"]["thread_id"]

    def test_thread_id_format_channel_colon_ts(self):
        """Thread ID follows 'channel:ts' pattern used in events.py."""
        channel, ts = "C0TEST001", "1700000001.000000"
        thread_id = f"{channel}:{ts}"
        assert ":" in thread_id
        assert thread_id.startswith(channel)


# ---------------------------------------------------------------------------
# 3. Fault Tolerance
# ---------------------------------------------------------------------------

class TestFaultTolerance:
    """Critical paths degrade gracefully instead of raising."""

    @pytest.mark.asyncio
    async def test_triage_returns_uncertain_when_llm_unavailable(self):
        """TriageFindingUseCase degrades to uncertain/human_review when LLM is down."""
        from app.application.use_cases.triage import TriageFindingUseCase
        from tests.conftest import make_finding

        finding = make_finding(
            id=99,
            rule_id="CVE-2021-44228",
            tool="trivy",
            severity="critical",
            message="Log4Shell",
            file_path="pom.xml",
            line_number=1,
        )

        class FakeRepo:
            async def get(self, fid):
                return finding
            async def find_triaged_by_fingerprint(self, *a, **kw):
                return []
            async def update_fields(self, *a, **kw):
                pass

        class FakeLLM:
            def available(self):
                return False  # LLM is down
            async def generate_json(self, prompt):
                raise AssertionError("should not be called")

        class FakeCodeCtx:
            async def get_context(self, *a, **kw):
                return None

        class FakeRetriever:
            async def find_similar(self, *a, **kw):
                return []

        use_case = TriageFindingUseCase(
            repo=FakeRepo(),
            code_ctx=FakeCodeCtx(),
            llm=FakeLLM(),
            retriever=FakeRetriever(),
        )
        result = await use_case.execute(99)

        assert result.verdict == "uncertain"
        assert result.recommended_action == "human_review"

    @pytest.mark.asyncio
    async def test_triage_never_raises_on_exception(self):
        """TriageFindingUseCase catches all exceptions and returns uncertain."""
        from app.application.use_cases.triage import TriageFindingUseCase

        class BrokenRepo:
            async def get(self, fid):
                raise RuntimeError("DB is down")
            async def find_triaged_by_fingerprint(self, *a, **kw):
                return []
            async def update_fields(self, *a, **kw):
                pass

        class FakeLLM:
            def available(self):
                return True
            async def generate_json(self, prompt):
                return {}

        class FakeCodeCtx:
            async def get_context(self, *a, **kw):
                return None

        class FakeRetriever:
            async def find_similar(self, *a, **kw):
                return []

        use_case = TriageFindingUseCase(
            repo=BrokenRepo(),
            code_ctx=FakeCodeCtx(),
            llm=FakeLLM(),
            retriever=FakeRetriever(),
        )
        # Must not raise
        result = await use_case.execute(1)
        assert result.verdict == "uncertain"

    @pytest.mark.asyncio
    async def test_memory_load_node_never_raises(self):
        """memory_load_node catches all exceptions and returns empty memories."""
        import app.infrastructure.graph.nodes.memory as mem_mod

        class ExplodingStore:
            async def asearch(self, *a, **kw):
                raise RuntimeError("store exploded")

        original = mem_mod.long_term_store
        mem_mod.long_term_store = ExplodingStore()

        state = {
            "messages": [HumanMessage(content="test")],
            "user_id": "u1",
        }
        try:
            result = await mem_mod.memory_load_node(state)
        finally:
            mem_mod.long_term_store = original

        assert "loaded_memories" in result

    @pytest.mark.asyncio
    async def test_reflection_node_skips_second_retry(self):
        """reflection_node returns {} (no correction) when retry_count >= 1.

        The one-retry cap is enforced in reflection_node, not the edge function.
        When no correction message is injected, reflection_should_retry sees the
        last message is NOT a HumanMessage and returns 'continue'.
        """
        from app.infrastructure.graph.reflection import reflection_node

        state = {
            "reflection_retry_count": 1,  # already retried once
            "messages": [
                HumanMessage(content="triage finding 1"),
                AIMessage(content="verdict: X"),  # short but retry is exhausted
            ],
            "next": "triage",
        }
        result = await reflection_node(state)
        # No correction injected — retry cap enforced
        assert result == {}


# ---------------------------------------------------------------------------
# 4. Scalability — trim_context_node
# ---------------------------------------------------------------------------

class TestScalability:
    """Context window is bounded; long threads are truncated gracefully."""

    @pytest.mark.asyncio
    async def test_trim_context_does_nothing_when_under_limit(self):
        """No truncation when message count <= agent_max_messages."""
        from app.infrastructure.graph.nodes.context import trim_context_node

        messages = [HumanMessage(content=f"msg {i}") for i in range(5)]
        state = {"messages": messages}
        result = await trim_context_node(state)
        # Empty dict = no state mutation
        assert result == {}

    @pytest.mark.asyncio
    async def test_trim_context_truncates_long_thread(self):
        """Messages beyond agent_max_messages are dropped; a notice is injected."""
        from app.infrastructure.graph.nodes.context import trim_context_node
        from app.shared.config import settings

        limit = settings.agent_max_messages
        # Alternate human/ai to give trim_messages a valid structure
        messages = []
        for i in range(limit + 10):
            messages.append(HumanMessage(content=f"user msg {i}"))
            messages.append(AIMessage(content=f"ai reply {i}"))

        state = {"messages": messages}
        result = await trim_context_node(state)

        trimmed = result.get("messages", messages)
        assert len(trimmed) <= limit + 2  # +1 for notice SystemMessage; small slack
        # A notice SystemMessage was injected
        notices = [m for m in trimmed if isinstance(m, SystemMessage) and "cắt bớt" in m.content]
        assert notices, "truncation notice not injected"

    @pytest.mark.asyncio
    async def test_trim_context_at_exact_limit_does_nothing(self):
        """Exactly at the limit → no truncation."""
        from app.infrastructure.graph.nodes.context import trim_context_node
        from app.shared.config import settings

        limit = settings.agent_max_messages
        messages = []
        for i in range(limit // 2):
            messages.append(HumanMessage(content=f"h{i}"))
            messages.append(AIMessage(content=f"a{i}"))

        state = {"messages": messages[:limit]}
        result = await trim_context_node(state)
        assert result == {}


# ---------------------------------------------------------------------------
# 5. Streaming — _chunk_text, ainterleave_events
# ---------------------------------------------------------------------------

class TestStreaming:
    """_chunk_text normalises multi-provider chunk formats to plain str."""

    def test_chunk_text_string_content(self):
        """OpenAI / DeepSeek: content is already a str."""
        from app.infrastructure.graph.agent import _chunk_text

        chunk = MagicMock()
        chunk.content = "hello world"
        assert _chunk_text(chunk) == "hello world"

    def test_chunk_text_list_content_anthropic(self):
        """Anthropic: content is a list of dicts with 'text' key."""
        from app.infrastructure.graph.agent import _chunk_text

        chunk = MagicMock()
        chunk.content = [{"type": "text", "text": "foo"}, {"type": "text", "text": "bar"}]
        assert _chunk_text(chunk) == "foobar"

    def test_chunk_text_empty_content(self):
        """Empty content returns empty string, never raises."""
        from app.infrastructure.graph.agent import _chunk_text

        chunk = MagicMock()
        chunk.content = ""
        assert _chunk_text(chunk) == ""

    def test_chunk_text_none_content(self):
        """None content (tool-call-only chunk) returns empty string."""
        from app.infrastructure.graph.agent import _chunk_text

        chunk = MagicMock()
        chunk.content = None
        assert _chunk_text(chunk) == ""

    def test_chunk_text_list_with_non_text_blocks(self):
        """Non-text blocks (tool_use) in Anthropic list are skipped."""
        from app.infrastructure.graph.agent import _chunk_text

        chunk = MagicMock()
        chunk.content = [
            {"type": "tool_use", "id": "t1"},
            {"type": "text", "text": "result"},
        ]
        assert _chunk_text(chunk) == "result"

    @pytest.mark.asyncio
    async def test_run_stream_suppresses_silent_tools(self):
        """run_stream() drops silent tool events; they never reach the Slack channel.

        ainterleave_events() yields ALL tool_call events; filtering happens in
        run_stream() via 'if name not in _SILENT_TOOLS'.
        """
        from app.infrastructure.graph.agent import _SILENT_TOOLS, DevSecAgent
        import app.infrastructure.graph.graph as _graph_module

        async def fake_astream_events(inputs, config, version, **kw):
            for name in _SILENT_TOOLS:
                yield {"event": "on_tool_start", "name": name, "data": {"input": {}}}

        fake_graph = MagicMock()
        fake_graph.astream_events = fake_astream_events

        original = _graph_module.graph
        _graph_module.graph = fake_graph

        try:
            a = DevSecAgent()
            chunks = [c async for c in a.run_stream("test", user_id="u")]
        finally:
            _graph_module.graph = original

        # Silent tool indicators (_[read_todos]_) must NOT appear
        combined = "".join(chunks)
        for name in _SILENT_TOOLS:
            assert f"[{name}]" not in combined, f"silent tool {name} leaked into stream"

    @pytest.mark.asyncio
    async def test_stream_surfaces_non_silent_tools(self):
        """Meaningful tools (search_web, tool_triage_finding) appear in stream."""
        from app.infrastructure.graph.agent import ainterleave_events

        async def fake_events(inputs, config, version, **kw):
            yield {"event": "on_tool_start", "name": "tool_triage_finding", "data": {"input": {}}}

        mock_graph = MagicMock()
        mock_graph.astream_events = fake_events

        results = [item async for item in ainterleave_events(mock_graph, {}, {})]
        assert len(results) == 1
        kind, data = results[0]
        assert kind == "tool_calls"
        assert data["name"] == "tool_triage_finding"


# ---------------------------------------------------------------------------
# 6. Human-in-the-Loop — hitl.py (core mechanism)
# ---------------------------------------------------------------------------

class TestHITL:
    """HITL confirmation matching and interrupt payload."""

    @pytest.mark.parametrize("text", [
        "ok", "OK", "được", "xác nhận", "có", "oke", "yes", "confirm",
        "tiến hành", "làm đi", "đi thôi", "proceed", "tiếp tục", "go", "sure",
    ])
    def test_confirmation_positive_cases(self, text):
        from app.infrastructure.graph.hitl import is_confirmation
        assert is_confirmation(text) is True

    @pytest.mark.parametrize("text", [
        "không ok", "maybe", "cancel", "hủy", "", "tôi muốn revoke finding 1",
        "lỗ hổng đã được xác nhận nhưng chưa có bản vá",
    ])
    def test_confirmation_negative_cases(self, text):
        from app.infrastructure.graph.hitl import is_confirmation
        assert is_confirmation(text) is False

    def test_confirmation_strips_slack_invisible_chars(self):
        """Slack injects zero-width chars — is_confirmation strips them."""
        from app.infrastructure.graph.hitl import is_confirmation
        # Zero-width space before 'ok'
        text_with_zwsp = "​ok"
        assert is_confirmation(text_with_zwsp) is True

    def test_confirmation_strips_slack_bold_markup(self):
        """User copies '*ok*' from Slack — still recognized as confirmation."""
        from app.infrastructure.graph.hitl import is_confirmation
        assert is_confirmation("*ok*") is True

    def test_interrupt_payload_structure(self):
        """request_confirmation produces a well-formed payload for the Slack handler."""
        from app.infrastructure.graph.hitl import request_confirmation
        with patch("app.infrastructure.graph.hitl.interrupt") as mock_interrupt:
            request_confirmation("approve_finding", "Approve finding #5 — critical XSS")
            payload = mock_interrupt.call_args[0][0]

        assert payload["tool"] == "approve_finding"
        assert payload["requires_confirm"] is True
        assert "message" in payload
        assert len(payload["message"]) > 10

    def test_only_destructive_tools_listed(self):
        """Exactly the three expected tools are in DESTRUCTIVE_TOOLS."""
        from app.infrastructure.graph.hitl import DESTRUCTIVE_TOOLS
        assert DESTRUCTIVE_TOOLS == {"create_fix_pr", "approve_finding", "revoke_finding"}

    def test_non_confirmation_does_not_match_long_sentences(self):
        """Sentences containing confirmation words mid-text are not confirmations."""
        from app.infrastructure.graph.hitl import is_confirmation
        # Real user message that accidentally contains "ok"
        assert is_confirmation("tôi muốn biết finding 5 ok chưa") is False
