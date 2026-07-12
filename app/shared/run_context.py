"""
Per-request immutable context — equivalent of LangChain 1.x context_schema.

Passed through config["configurable"] by DevSecAgent.run(). Tools and graph
nodes extract it with get_run_context(config) instead of ad-hoc dict lookups.
"""
from __future__ import annotations

from typing_extensions import TypedDict

from langchain_core.runnables import RunnableConfig


class RunContext(TypedDict, total=False):
    thread_id: str
    user_id: str
    channel_id: str
    thread_ts: str | None


def get_run_context(config: RunnableConfig | None) -> RunContext:
    """Extract typed RunContext from a RunnableConfig's configurable dict."""
    c: dict = (config or {}).get("configurable") or {}  # type: ignore[arg-type]
    return RunContext(
        thread_id=c.get("thread_id", ""),
        user_id=c.get("user_id", ""),
        channel_id=c.get("channel_id", ""),
        thread_ts=c.get("thread_ts"),
    )


def make_config(
    thread_id: str,
    user_id: str,
    channel_id: str = "",
    thread_ts: str | None = None,
) -> RunnableConfig:
    """Build a RunnableConfig from RunContext fields."""
    return RunnableConfig(
        configurable={
            "thread_id": thread_id,
            "user_id": user_id,
            "channel_id": channel_id,
            "thread_ts": thread_ts,
        }
    )
