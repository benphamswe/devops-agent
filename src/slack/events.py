"""
Slack event handlers.
- app_mention / DM → agent agentic loop
- New finding notification → push to channel
"""
import logging

from slack_bolt.async_app import AsyncApp

from ..agent.agent import agent
from ..core.config import settings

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
        try:
            reply = await agent.run(clean, user_id=user_id, thread_id=thread_id)
        except Exception:
            logger.exception("Agent error")
            reply = "❌ Agent gặp lỗi. Vui lòng thử lại."
        finally:
            await client.reactions_remove(channel=event["channel"], timestamp=event["ts"], name="thinking_face")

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
            reply = await agent.run(text, user_id=user_id, thread_id=thread_id)
        except Exception:
            logger.exception("Agent message error")
            reply = "❌ Agent gặp lỗi. Vui lòng thử lại."
        finally:
            await client.reactions_remove(channel=event["channel"], timestamp=event["ts"], name="thinking_face")

        # Reply trong cùng thread
        await say(reply, thread_ts=root_ts)


async def notify_new_finding(app: AsyncApp, finding: dict):
    """Push a Block Kit card to the security channel when a new critical/high finding arrives."""
    if finding["severity"] not in ("critical", "high"):
        return
    icon = "🔴" if finding["severity"] == "critical" else "🟠"
    text = (
        f"{icon} *New {finding['severity'].upper()} finding* — #{finding['id']}\n"
        f"*Rule:* `{finding['rule_id']}` ({finding['tool']})\n"
        f"*File:* `{finding.get('file_path', 'N/A')}:{finding.get('line_number', '?')}`\n"
        f"*Message:* {finding['message'][:120]}\n"
        f"Run `/explain {finding['id']}` để xem AI analysis."
    )
    try:
        await app.client.chat_postMessage(channel=settings.slack_notify_channel, text=text)
    except Exception:
        logger.exception("Failed to notify Slack for finding %s", finding.get("id"))
