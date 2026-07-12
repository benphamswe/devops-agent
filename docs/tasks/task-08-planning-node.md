# Task 8: Planning Node

## Problem
Complex, multi-step requests (e.g. "do a full analysis of all findings and correlate by severity") were routed directly to a single specialist agent. The specialist had no pre-structured plan and had to decompose the task implicitly during its ReAct loop, which led to incomplete coverage and attention drift over long tool-call chains. Simple requests and complex requests were treated identically by the router.

## Solution
A `needs_planning` flag was added to `AgentState`. The router node computes `_needs_planning(text)` — which returns True for messages over 200 characters or containing planning-intent keywords — and sets `needs_planning` in its state update. A new `planning_node` was added to the graph. It calls the LLM with a structured planning prompt requesting a JSON array of `{"content": str, "status": "pending"}` objects (3–7 items), strips any markdown fences from the response, and writes the parsed list into `state.todos`. The graph's conditional edge from `router` checks `needs_planning` and routes to `planning` before the specialist when True. `planning` then routes to the same specialist using `state["next"]`.

## Files Changed
- `app/infrastructure/graph/state.py` — added `needs_planning: NotRequired[bool]` field to `AgentState`
- `app/infrastructure/graph/graph.py` — added `_PLANNING_KW` regex (matches "từng bước", "step-by-step", "phân tích toàn bộ", "full analysis", "comprehensive", etc.); added `_needs_planning(text) -> bool` function (keyword match OR `len(text) > 200`); `router_node` sets `needs_planning=_needs_planning(last_msg)` in its return dict; added `planning_node` async function; added `"planning"` node to the `StateGraph`; updated the conditional edge from `"router"` to branch on `state.get("needs_planning")`; added conditional edges from `"planning"` to all specialist nodes

## How It Works

```
router_node:
  needs_planning = _needs_planning(last_msg)
  return {"next": intent, "needs_planning": needs_planning, ...}

Conditional edge from "router":
  lambda state: "planning" if state.get("needs_planning") else state.get("next", "analysis")

planning_node:
  llm.ainvoke([HumanMessage(content=plan_prompt)])
  raw = strip_markdown_fences(response.content)
  todos = json.loads(raw)
  if todos:
      return {"todos": todos}
  return {}   # non-fatal: specialist runs without a pre-plan

Conditional edge from "planning":
  lambda state: state.get("next", "analysis")
  -> routes to triage / analysis / ... as originally determined by router
```

`planning_node` is non-fatal: a JSON parse failure or empty list results in `{}`, and the specialist proceeds without a pre-plan rather than crashing. The `todos` written by `planning_node` are available to the specialist via `state.todos` because the specialist's `state_schema=AgentState` includes the field.

## Tests
`tests/test_planning_node.py`:
- `test_needs_planning_detects_long_message` — a string of 201 characters returns True
- `test_needs_planning_detects_keyword` — "phân tích toàn bộ" returns True
- `test_needs_planning_detects_step_by_step` — "step-by-step" returns True
- `test_needs_planning_false_for_short` — "triage finding 5" returns False
- `test_planning_node_returns_todos_for_long_message` — mocks `get_llm` to return a valid JSON array; verifies `result["todos"]` is a list of 3 items with correct content
- `test_planning_node_handles_parse_failure` — mocks `get_llm` to return `"invalid json {"` and verifies `result == {}`
- `test_planning_node_handles_empty_list` — mocks `get_llm` to return `"[]"` and verifies `result == {}` (empty list is treated as a failed plan)
- `test_planning_node_strips_markdown_fences` — mocks `get_llm` to return a JSON array wrapped in triple-backtick fences and verifies the todos are correctly parsed

## References
- LangGraph conditional edges: https://langchain-ai.github.io/langgraph/concepts/low_level/#conditional-edges
- LangGraph StateGraph node definition: https://langchain-ai.github.io/langgraph/concepts/low_level/#nodes
- LangChain deep agents TODO pattern: https://github.com/langchain-ai/deep-agents-from-scratch
- Python `re.sub` for stripping fences: https://docs.python.org/3/library/re.html#re.sub
