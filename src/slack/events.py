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
