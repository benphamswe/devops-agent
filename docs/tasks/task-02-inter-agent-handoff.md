# Task 2: Inter-Agent Handoff

## Problem
When the triage specialist ran before the remediation specialist, the remediation agent had no structured access to the triage outcome. It had to re-read the full message history and parse the verdict from natural language, which was fragile and inconsistent. There was no typed contract for passing structured results between agents, and `drain_queue_node` had no mechanism to inject prior-agent context into the next agent's input.

## Solution
A generic `agent_outputs` field was added to `AgentState` as an `Annotated[dict, agent_outputs_reducer]` so multiple agents can write their structured results into a shared dict that merges across state updates (right-side wins on key conflict). `triage_node` was updated to extract the structured verdict from the last `tool_triage_finding` ToolMessage result and write it into `agent_outputs["triage"]`. `remediation_node` reads `agent_outputs.get("triage")` and, when present, constructs a synthetic `HumanMessage` containing the finding ID, verdict, confidence, and recommended action before calling the remediation subgraph. `drain_queue_node` was also updated to inject a summary of all prior `agent_outputs` as a context message when dispatching the next sequential agent.

## Files Changed
- `app/infrastructure/graph/state.py` — added `agent_outputs_reducer` function (right-wins merge of two dicts); added `agent_outputs: Annotated[NotRequired[dict], agent_outputs_reducer]` field to `AgentState`
- `app/infrastructure/graph/graph.py` — `triage_node`: calls `_extract_triage_handoff` to parse the last `tool_triage_finding` ToolMessage and writes the result into `agent_outputs["triage"]`; `remediation_node`: reads `agent_outputs.get("triage")` and prepends a context `HumanMessage` before calling the subgraph; `drain_queue_node`: serializes all `agent_outputs` entries into a `HumanMessage` injected at the front of the next agent's input

## How It Works

```
triage_node
  -> _call_deep_subgraph(triage_subgraph, ...)
  -> _extract_triage_handoff(messages)   # scans ToolMessages for tool_triage_finding JSON
  -> state["agent_outputs"]["triage"] = {verdict, confidence, finding_id, recommended_action, reasoning}

drain_queue_node
  -> pops "remediation" from agent_queue
  -> builds "[Ket qua tu cac buoc truoc]" HumanMessage from agent_outputs
  -> returns {next: "remediation", messages: [context_msg]}

remediation_node
  -> reads agent_outputs["triage"]
  -> injects "[Ket qua triage tu buoc truoc]" HumanMessage into state["messages"]
  -> calls _call_subgraph(remediation_subgraph, patched_state, config)
```

The `agent_outputs_reducer` ensures that if multiple turns write to `agent_outputs`, existing keys from earlier turns are preserved unless the same key is overwritten.

## Tests
`tests/test_inter_agent_handoff.py`:
- `test_agent_outputs_reducer_merges_dicts` — verifies that two non-overlapping dicts are combined
- `test_agent_outputs_reducer_right_wins` — verifies that right-side values overwrite left-side values on key conflict
- `test_agent_outputs_reducer_left_none` / `test_agent_outputs_reducer_right_none` / `test_agent_outputs_reducer_both_none` — verifies None handling
- `test_drain_queue_injects_context_from_outputs` — verifies that when `agent_outputs` is non-empty, `drain_queue_node` produces a `HumanMessage` containing the agent name
- `test_drain_queue_empty_queue_returns_end` — verifies the empty-queue termination path
- `test_drain_queue_no_outputs_no_injection` — verifies that no context message is produced when `agent_outputs` is absent
- `test_drain_queue_pops_first_agent_from_queue` — verifies that the first entry is popped and the remainder is preserved

## References
- LangGraph state reducers: https://langchain-ai.github.io/langgraph/concepts/low_level/#reducers
- LangGraph TypedDict state: https://langchain-ai.github.io/langgraph/concepts/low_level/#state
- LangGraph multi-agent handoffs: https://langchain-ai.github.io/langgraph/concepts/multi_agent/
