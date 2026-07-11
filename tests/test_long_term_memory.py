"""Unit tests for long-term memory tools (tool_save_memory, tool_search_memory).

Uses a fake BaseStore so no Postgres connection is needed.
"""
import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore, Item


# ---------------------------------------------------------------------------
# Fake store
# ---------------------------------------------------------------------------

class _FakeStore(BaseStore):
    """In-memory store that satisfies the BaseStore interface."""

    def __init__(self):
        self._data: dict[tuple, dict[str, dict]] = {}

    async def aput(self, namespace, key, value):
        self._data.setdefault(namespace, {})[key] = value

    async def asearch(self, namespace, *, query=None, limit=5, **kwargs):
        entries = self._data.get(namespace, {})
        results = []
        for k, v in list(entries.items())[:limit]:
            results.append(Item(value=v, key=k, namespace=namespace, created_at=None, updated_at=None))
        return results

    async def aget(self, namespace, key):
        v = self._data.get(namespace, {}).get(key)
        if v is None:
            return None
        return Item(value=v, key=key, namespace=namespace, created_at=None, updated_at=None)

    async def adelete(self, namespace, key):
        self._data.get(namespace, {}).pop(key, None)

    async def alist_namespaces(self, **kwargs):
        return list(self._data.keys())

    def batch(self, ops):
        raise NotImplementedError

    async def abatch(self, ops):
        raise NotImplementedError


def _make_config(user_id="u1") -> RunnableConfig:
    return RunnableConfig(configurable={"user_id": user_id})


# ---------------------------------------------------------------------------
# tool_save_memory
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_save_memory_writes_to_store():
    from app.infrastructure.graph.tools import tool_save_memory

    store = _FakeStore()
    config = _make_config("alice")

    # InjectedStore parameters are stripped from Pydantic schema; call coroutine directly.
    result = await tool_save_memory.coroutine(
        content="CVE-2021-44228 is always exploitable in this project.",
        key="log4shell-policy",
        config=config,
        store=store,
    )

    assert "log4shell-policy" in result
    namespace = ("memories", "alice")
    saved = store._data.get(namespace, {}).get("log4shell-policy")
    assert saved is not None
    assert "CVE-2021-44228" in saved["content"]
    assert saved["user_id"] == "alice"


@pytest.mark.asyncio
async def test_save_memory_scopes_by_user():
    from app.infrastructure.graph.tools import tool_save_memory

    store = _FakeStore()

    await tool_save_memory.coroutine(
        content="Alice's preference.", key="pref", config=_make_config("alice"), store=store
    )
    await tool_save_memory.coroutine(
        content="Bob's preference.", key="pref", config=_make_config("bob"), store=store
    )

    assert store._data[("memories", "alice")]["pref"]["content"] == "Alice's preference."
    assert store._data[("memories", "bob")]["pref"]["content"] == "Bob's preference."


# ---------------------------------------------------------------------------
# tool_search_memory
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_search_memory_returns_saved_entries():
    from app.infrastructure.graph.tools import tool_save_memory, tool_search_memory

    store = _FakeStore()
    config = _make_config("u1")

    await tool_save_memory.coroutine(
        content="Log4Shell is critical here.", key="log4shell", config=config, store=store
    )

    results = await tool_search_memory.coroutine(
        query="log4shell", config=config, store=store
    )

    assert isinstance(results, list)
    assert any(r["key"] == "log4shell" for r in results)
    assert any("Log4Shell" in r["content"] for r in results)


@pytest.mark.asyncio
async def test_search_memory_returns_empty_for_no_matches():
    from app.infrastructure.graph.tools import tool_search_memory

    store = _FakeStore()

    results = await tool_search_memory.coroutine(
        query="anything", config=_make_config("u1"), store=store
    )

    assert results == []


@pytest.mark.asyncio
async def test_search_memory_does_not_leak_across_users():
    from app.infrastructure.graph.tools import tool_save_memory, tool_search_memory

    store = _FakeStore()

    await tool_save_memory.coroutine(
        content="Secret policy.", key="secret", config=_make_config("alice"), store=store
    )

    results = await tool_search_memory.coroutine(
        query="Secret policy", config=_make_config("bob"), store=store
    )

    assert all(r.get("user_id") != "alice" for r in results)
