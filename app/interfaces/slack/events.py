"""
Slack event handlers.
- app_mention / DM → agent agentic loop (with HITL interrupt support)
- New finding notification → push to channel

HITL flow
---------
When the user triggers a destructive tool (create_fix_pr, approve_finding,
revoke_finding), the LangGraph graph suspends via interrupt() and raises
GraphInterrupt. The handlers below:
  1. Catch GraphInterrupt and forward the "message" field to Slack.
  2. On the next message in the same thread, check is_confirmation(). If true,
     resume the graph with Command(resume=True) so the tool completes its write.
  3. If the user does not confirm, the graph state remains checkpointed and the
     tool is never executed — no write occurs.
"""
import logging

from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphInterrupt
from langgraph.types import Command
from slack_bolt.async_app import AsyncApp

from app.infrastructure.graph.agent import agent
from app.infrastructure.graph import graph as _graph_module
from app.infrastructure.graph.hitl import is_confirmation
from app.shared.config import settings
from app.shared.slack_format import md_to_slack

logger = logging.getLogger(__name__)


def register_events(app: AsyncApp):
    @app.event("app_mention")
    async def handle_mention(event, say, client):
        user_id = event["user"]
        # Strip the bot mention prefix (<@BOTID> text)
        text = event.get("text", "")
        clean = " ".join(w for w in text.split() if not w.startswith("<@")).strip()
        if not clean:
            await say("Xin chào! Tôi là DevSec Agent. Hỏi tôi về security findings hoặc dùng slash commands.")
            return

        # Show typing indicator
        await client.reactions_add(channel=event["channel"], timestamp=event["ts"], name="thinking_face")

        # thread_id = channel:ts so each thread has separate conversation memory
        thread_id = f"{event['channel']}:{event['ts']}"
        logger.info("mention user=%s thread=%s text=%.120r", user_id, thread_id, clean)
        try:
            reply = await agent.run(clean, user_id=user_id, thread_id=thread_id)
            logger.info("mention done user=%s thread=%s reply_len=%d", user_id, thread_id, len(reply))
        except GraphInterrupt as exc:
            await client.reactions_remove(channel=event["channel"], timestamp=event["ts"], name="thinking_face")
            interrupt_val = exc.args[0][0].value if exc.args and exc.args[0] else {}
            msg = interrupt_val.get("message", "Xác nhận tiếp tục?")
            msg += "\nNhập: ok  |  xác nhận  |  có  — để tiếp tục. Hoặc bắt đầu câu hỏi mới để hủy."
            await say(msg, thread_ts=event["ts"])
            return
        except Exception:
            logger.exception("Agent error")
            reply = "❌ Agent gặp lỗi. Vui lòng thử lại."
        finally:
            # reactions_remove is idempotent — safe to call even if we already removed it above
            try:
                await client.reactions_remove(channel=event["channel"], timestamp=event["ts"], name="thinking_face")
            except Exception:
                pass

        await say(reply, thread_ts=event["ts"])

    @app.event("message")
    async def handle_message(event, say, client):
        # Bỏ qua bot messages, edited messages, deletions
        if event.get("bot_id") or event.get("subtype"):
            return

        user_id = event.get("user")
        if not user_id:
            return

        text = (event.get("text") or "").strip()
        if not text:
            return

        channel_type = event.get("channel_type", "")
        thread_ts = event.get("thread_ts")

        # DM: luôn respond
        # Thread trong channel: respond nếu bot đã được mention trong thread trước đó (thread_ts có)
        # Channel message không trong thread: bỏ qua (tránh spam)
        if channel_type != "im" and not thread_ts:
            return

        await client.reactions_add(channel=event["channel"], timestamp=event["ts"], name="thinking_face")
        # Threads share memory: use thread root ts as thread_id; DMs use channel (= user)
        root_ts = thread_ts or event["ts"]
        thread_id = f"{event['channel']}:{root_ts}"

        try:
            # If the user is confirming a pending HITL interrupt, resume the graph
            # directly rather than sending a new HumanMessage into it.
            # Always check graph state first. If the graph is suspended (interrupt),
            # handle it before treating the message as a new agent invocation.
            # This avoids re-running the graph when it is already waiting for confirmation.
            graph_interrupted = False
            pending_interrupt_msg = ""
            if _graph_module.graph is not None:
                try:
                    config_check = RunnableConfig(
                        configurable={"thread_id": thread_id, "user_id": user_id}
                    )
                    snapshot = await _graph_module.graph.aget_state(config_check)
                    graph_interrupted = bool(snapshot.tasks)
                    if graph_interrupted and snapshot.tasks:
                        interrupts = snapshot.tasks[0].interrupts
                        if interrupts:
                            val = interrupts[0].value
                            pending_interrupt_msg = val.get("message", "") if isinstance(val, dict) else ""
                    logger.info(
                        "message state_check user=%s thread=%s interrupted=%s",
                        user_id, thread_id, graph_interrupted,
                    )
                except Exception:
                    logger.warning("aget_state failed; treating as new message", exc_info=True)

            if graph_interrupted:
                config = RunnableConfig(
                    configurable={"thread_id": thread_id, "user_id": user_id}
                )
                if is_confirmation(text):
                    logger.info("message hitl_resume user=%s thread=%s", user_id, thread_id)
                    try:
                        result = await _graph_module.graph.ainvoke(Command(resume=True), config=config)
                        ai_messages = [
                            m for m in result.get("messages", [])
                            if hasattr(m, "type") and m.type == "ai" and getattr(m, "content", "")
                        ]
                        reply = md_to_slack(ai_messages[-1].content) if ai_messages else "_(Agent không trả về kết quả)_"
                    except GraphInterrupt as exc:
                        interrupt_val = exc.args[0][0].value if exc.args and exc.args[0] else {}
                        reply = interrupt_val.get("message", "Xác nhận tiếp tục?")
                    except Exception:
                        logger.exception("Graph resume error")
                        reply = "❌ Agent gặp lỗi khi tiếp tục. Vui lòng thử lại."
                else:
                    # Graph is waiting for confirmation but user sent a new request.
                    # Treat this as a cancellation: run the new message as a fresh
                    # agent call (ainvoke with a new HumanMessage overwrites the
                    # interrupted checkpoint for this thread).
                    logger.info(
                        "message cancel_interrupt user=%s thread=%s pending=%r",
                        user_id, thread_id, pending_interrupt_msg[:60] if pending_interrupt_msg else "",
                    )
                    try:
                        reply = await agent.run(
                            text, user_id=user_id, thread_id=thread_id,
                            channel_id=event["channel"], thread_ts=root_ts,
                        )
                    except GraphInterrupt as exc:
                        interrupt_val = exc.args[0][0].value if exc.args and exc.args[0] else {}
                        reply = interrupt_val.get("message", "Xác nhận tiếp tục?") + \
                                "\nNhập: ok  |  xác nhận  |  có  — để tiếp tục. Hoặc bắt đầu câu hỏi mới để hủy."
            else:
                logger.info("message user=%s thread=%s text=%.120r", user_id, thread_id, text)
                try:
                    reply = await agent.run(
                        text, user_id=user_id, thread_id=thread_id,
                        channel_id=event["channel"], thread_ts=root_ts,
                    )
                except GraphInterrupt as exc:
                    interrupt_val = exc.args[0][0].value if exc.args and exc.args[0] else {}
                    reply = interrupt_val.get("message", "Xác nhận tiếp tục?") + \
                            "\nNhập: ok  |  xác nhận  |  có  — để tiếp tục. Hoặc bắt đầu câu hỏi mới để hủy."
        except Exception:
            logger.exception("Agent message error")
            reply = "❌ Agent gặp lỗi. Vui lòng thử lại."
        finally:
            try:
                await client.reactions_remove(channel=event["channel"], timestamp=event["ts"], name="thinking_face")
            except Exception:
                pass

        # Reply trong cùng thread
        await say(reply, thread_ts=root_ts)


# Statuses considered "fixed" / no longer needing attention — excluded from the digest.
_RESOLVED_STATUSES = {"revoked"}
_DIGEST_LIMIT = 30
_SEV_RANK = {"critical": 0, "high": 1}


async def notify_run_digest(app: AsyncApp, items: list[dict], actor: str = ""):
    """Post one digest of unfixed critical/high findings seen in a run.

    New findings are listed first (marked NEW), then still-unfixed existing ones.
    actor (GitHub login) is @-mentioned if mapped in settings.github_to_slack.
    """
    unfixed = [
        it for it in items
        if it.get("severity") in ("critical", "high")
        and it.get("status") not in _RESOLVED_STATUSES
    ]
    if not unfixed:
        return

    # New first, then critical before high.
    unfixed.sort(key=lambda it: (0 if it.get("is_new") else 1, _SEV_RANK.get(it["severity"], 9)))

    slack_id = settings.github_to_slack.get(actor) if actor else None
    mention = f"<@{slack_id}> " if slack_id else ""
    new_count = sum(1 for it in unfixed if it.get("is_new"))

    lines = []
    for it in unfixed[:_DIGEST_LIMIT]:
        icon = "🔴" if it["severity"] == "critical" else "🟠"
        tag = "*[MỚI]* " if it.get("is_new") else ""
        loc = f"{it.get('file_path', 'N/A')}:{it.get('line_number', '?')}"
        lines.append(f"{tag}{icon} #{it['id']} `{it['rule_id']}` — `{loc}`")
    body = "\n".join(lines)
    if len(unfixed) > _DIGEST_LIMIT:
        body += f"\n… và {len(unfixed) - _DIGEST_LIMIT} finding khác"

    text = (
        f"{mention}*Security digest* — {len(unfixed)} finding critical/high chưa fix "
        f"({new_count} mới)\n"
        f"{body}\n"
        f"Run `/explain <id>` để xem AI analysis."
    )
    try:
        await app.client.chat_postMessage(channel=settings.slack_notify_channel, text=text)
    except Exception:
        logger.exception("Failed to post run digest to Slack")


async def notify_new_finding(app: AsyncApp, finding: dict, actor: str = ""):
    """Push a Block Kit card to the security channel when a new critical/high finding arrives.

    actor is the GitHub login of the pusher; if it maps to a Slack member ID in
    settings.github_to_slack, the message @-mentions them. Unmapped/blank -> no mention.
    """
    if finding["severity"] not in ("critical", "high"):
        return
    icon = "🔴" if finding["severity"] == "critical" else "🟠"
    slack_id = settings.github_to_slack.get(actor) if actor else None
    mention = f"<@{slack_id}> " if slack_id else ""
    text = (
        f"{mention}{icon} *New {finding['severity'].upper()} finding* — #{finding['id']}\n"
        f"*Rule:* `{finding['rule_id']}` ({finding['tool']})\n"
        f"*File:* `{finding.get('file_path', 'N/A')}:{finding.get('line_number', '?')}`\n"
        f"*Message:* {finding['message'][:120]}\n"
        f"Run `/explain {finding['id']}` để xem AI analysis."
    )
    try:
        await app.client.chat_postMessage(channel=settings.slack_notify_channel, text=text)
    except Exception:
        logger.exception("Failed to notify Slack for finding %s", finding.get("id"))
