"""
Unit tests for HITL helpers and RunContext.
No DB, no LLM, no HTTP.
"""
import pytest
from unittest.mock import MagicMock, patch

from app.infrastructure.graph.hitl import is_confirmation, request_confirmation
from app.shared.run_context import RunContext, get_run_context, make_config


# ---------------------------------------------------------------------------
# RunContext helpers
# ---------------------------------------------------------------------------

def test_get_run_context_full():
    config = {"configurable": {"thread_id": "t1", "user_id": "u1", "channel_id": "C1", "thread_ts": "123"}}
    ctx = get_run_context(config)
    assert ctx["thread_id"] == "t1"
    assert ctx["user_id"] == "u1"
    assert ctx["channel_id"] == "C1"
    assert ctx["thread_ts"] == "123"


def test_get_run_context_empty():
    ctx = get_run_context(None)
    assert ctx["thread_id"] == ""
    assert ctx["user_id"] == ""
    assert ctx.get("thread_ts") is None


def test_get_run_context_missing_configurable():
    ctx = get_run_context({})
    assert ctx["thread_id"] == ""


def test_make_config_round_trips():
    cfg = make_config(thread_id="t", user_id="u", channel_id="C", thread_ts="ts")
    ctx = get_run_context(cfg)
    assert ctx["thread_id"] == "t"
    assert ctx["user_id"] == "u"
    assert ctx["channel_id"] == "C"
    assert ctx["thread_ts"] == "ts"


# ---------------------------------------------------------------------------
# is_confirmation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "ok", "OK", "được", "xác nhận", "có", "oke", "yes", "confirm", "go",
    "tiến hành", "làm đi", "đi thôi", "proceed", "tiếp tục", "ok!", "sure.",
])
def test_is_confirmation_positive(text):
    assert is_confirmation(text) is True


@pytest.mark.parametrize("text", [
    "lỗ hổng DoS multer đã được xác nhận và có bản vá 2.2.0",
    "multer không được dùng trong runtime, chỉ là dependency dư thừa",
    "tôi muốn revoke finding 750",
    "không ok",
    "",
    "maybe",
])
def test_is_confirmation_negative(text):
    assert is_confirmation(text) is False


# ---------------------------------------------------------------------------
# request_confirmation
# ---------------------------------------------------------------------------

def test_request_confirmation_calls_interrupt():
    with patch("app.infrastructure.graph.hitl.interrupt") as mock_interrupt:
        request_confirmation("create_fix_pr", "Tạo PR fix finding #42")
        mock_interrupt.assert_called_once()
        payload = mock_interrupt.call_args[0][0]
        assert payload["tool"] == "create_fix_pr"
        assert payload["requires_confirm"] is True
        assert "42" in payload["message"]


# ---------------------------------------------------------------------------
# ainterleave_events
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ainterleave_events_yields_messages():
    from app.infrastructure.graph.agent import ainterleave_events
    from langchain_core.messages import AIMessageChunk

    async def fake_astream_events(inputs, config, version, **kwargs):
        yield {"event": "on_chat_model_stream", "data": {"chunk": AIMessageChunk(content="hello")}}

    mock_graph = MagicMock()
    mock_graph.astream_events = fake_astream_events

    results = [item async for item in ainterleave_events(mock_graph, {}, {})]
    assert results == [("messages", "hello")]


@pytest.mark.asyncio
async def test_ainterleave_events_yields_tool_calls():
    from app.infrastructure.graph.agent import ainterleave_events

    async def fake_astream_events(inputs, config, version, **kwargs):
        yield {"event": "on_tool_start", "name": "search_web", "data": {"input": {"query": "CVE"}}}

    mock_graph = MagicMock()
    mock_graph.astream_events = fake_astream_events

    results = [item async for item in ainterleave_events(mock_graph, {}, {})]
    assert len(results) == 1
    kind, data = results[0]
    assert kind == "tool_calls"
    assert data["name"] == "search_web"


@pytest.mark.asyncio
async def test_ainterleave_events_skips_other_events():
    from app.infrastructure.graph.agent import ainterleave_events

    async def fake_astream_events(inputs, config, version, **kwargs):
        yield {"event": "on_chain_start", "data": {}}

    mock_graph = MagicMock()
    mock_graph.astream_events = fake_astream_events

    results = [item async for item in ainterleave_events(mock_graph, {}, {})]
    assert results == []
