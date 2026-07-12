Delegate a focused sub-task to a specialist sub-agent with clean isolated context.

The sub-agent sees ONLY its task description — not the full conversation history.
This prevents context clash between unrelated work streams and reduces token usage.
Files accumulated so far are shared with the sub-agent. Its response and any new
files it writes are merged back into the parent session.

Available sub-agents:
{agent_descriptions}

Args:
    description:   Self-contained, detailed task for the sub-agent to complete.
    subagent_type: Name from the available sub-agents list above.
