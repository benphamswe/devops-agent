# Task 5: Parallel Agent Fan-Out

## Problem
When the LLM supervisor returned multiple agents for a multi-intent request, they were dispatched sequentially one by one through `agent_queue`. Agents such as `analysis`, `audit`, `data_analysis`, and `pentest` have no dependency on each other's output, so running them one at a time unnecessarily increased total response latency for complex requests.

## Solution
A `parallel_queue: NotRequired[list[list[str]]]` field was added to `AgentState`. The router node identifies agents that are safe to run concurrently (those in the set `{"analysis", "audit", "data_analysis", "pentest"}`) and places them as a batch in `parallel_queue` instead of `agent_queue`. `drain_queue_node` was extended to check `parallel_queue` first: if a batch is present, it pops the first batch and runs all agents in it concurrently via `asyncio.gather`, merges their message lists, then continues with `seq_queue` or the next parallel batch.

## Files Changed
- `app/infrastructure/graph/state.py` — added `parallel_queue: NotRequired[list[list[str]]]` to `AgentState`; no custom reducer needed because the field is replaced wholesale by each state update
- `app/infrastructure/graph/graph.py` — `router_node`: when `remaining` agents are all in `PARALLEL_SAFE`, routes them into `parallel_queue` and sets `agent_queue=[]`; `drain_queue_node`: added a `p_queue` branch that calls `asyncio.gather` over the batch, merges messages, then dispatches to the next sequential agent or the next parallel batch or `__end__`

## How It Works

```
router_node (multi-keyword, LLM supervisor):
  PARALLEL_SAFE = {"analysis", "audit", "data_analysis", "pentest"}
  if remaining and all(a in PARALLEL_SAFE for a in remaining):
      state["parallel_queue"] = [remaining]   # e.g. [["audit", "pentest"]]
      state["agent_queue"] = []

drain_queue_node:
  if parallel_queue is non-empty:
      batch = parallel_queue[0]              # e.g. ["audit", "pentest"]
      remaining_p = parallel_queue[1:]
      results = await asyncio.gather(
          *[run_one(name) for name in batch],
          return_exceptions=True,
      )
      all_messages = flatten(r["messages"] for r in results if not Exception)
      if seq_queue:
          return {next: seq_queue[0], agent_queue: seq_queue[1:], ...}
      elif remaining_p:
          return {next: "__end__", parallel_queue: remaining_p, ...}
      else:
          return {next: "__end__", parallel_queue: [], ...}
```

Exceptions from individual agents inside a batch are caught and logged; the batch continues with any successful results. Unknown agent names in a batch are skipped with a warning.

## Tests
`tests/test_parallel_fanout.py`:
- `test_drain_queue_sequential_fallback` — verifies that when `parallel_queue` is empty and `agent_queue` has one entry, sequential dispatch still works
- `test_drain_queue_empty_returns_end` — verifies that both queues empty returns `next="__end__"`
- `test_drain_queue_sequential_multiple` — verifies that the first agent is popped and the remainder stays in `agent_queue`
- `test_drain_queue_parallel_batch_resolves_to_end` — mocks `_call_subgraph` and `_call_deep_subgraph`; verifies a single-batch `parallel_queue` with no `seq_queue` resolves to `next="__end__"` and clears both queues
- `test_drain_queue_parallel_then_sequential` — verifies that after draining a parallel batch, the first `seq_queue` entry is returned as `next`
- `test_drain_queue_parallel_unknown_agent_skipped` — verifies an unknown agent name in a parallel batch is skipped silently and the node still returns `next="__end__"`

## References
- Python `asyncio.gather`: https://docs.python.org/3/library/asyncio-task.html#asyncio.gather
- LangGraph StateGraph and reducers: https://langchain-ai.github.io/langgraph/concepts/low_level/#state
- LangGraph multi-agent parallelism: https://langchain-ai.github.io/langgraph/concepts/multi_agent/
