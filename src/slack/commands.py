"""
Slash command handlers. Each command maps to a direct tool call (no agent loop needed).
Free-text messages go through the agent loop in events.py.
"""
import logging

from slack_bolt.async_app import AsyncApp

from ..agent.tools import approve_finding, get_finding, get_stats, list_findings, revoke_finding
from ..services.llm_service import explain_finding

logger = logging.getLogger(__name__)


def register_commands(app: AsyncApp):
    @app.command("/findings")
    async def cmd_findings(ack, respond, command):
        await ack()
        args = (command.get("text") or "").strip()
        severity = args if args in ("critical", "high", "medium", "low") else None
        logger.info("cmd_findings user=%s severity=%r", command.get("user_id"), severity)
        results = await list_findings(severity=severity, status="pending_review", limit=15)
        if not results:
            await respond("✅ Không có finding nào cần review.")
            return
        lines = [f"*{len(results)} findings cần review{f' ({severity})' if severity else ''}:*"]
        for f in results:
            icon = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}.get(f["severity"], "⚪")
            lines.append(f"{icon} *#{f['id']}* `{f['rule_id']}` — {f['message'][:80]} (`{f['tool']}`)")
        await respond("\n".join(lines))

    @app.command("/explain")
    async def cmd_explain(ack, respond, command):
        await ack()
        finding_id = _parse_id(command.get("text"))
        if finding_id is None:
            await respond("Usage: `/explain <finding_id>`")
            return
        logger.info("cmd_explain user=%s finding_id=%s", command.get("user_id"), finding_id)
        await respond(f"🤖 Đang phân tích finding #{finding_id}...")
        result = await explain_finding(finding_id)
        await respond(result)

    @app.command("/approve")
    async def cmd_approve(ack, respond, command):
        await ack()
        parts = (command.get("text") or "").split(maxsplit=1)
        finding_id = _parse_id(parts[0]) if parts else None
        reason = parts[1].strip() if len(parts) > 1 else ""
        if finding_id is None:
            await respond("Usage: `/approve <finding_id> <reason>`")
            return
        if len(reason) < 20:
            await respond(f"⚠️ Lý do phải ít nhất 20 ký tự. Bạn nhập: `{reason}` ({len(reason)} ký tự)")
            return
        user_id = command["user_id"]
        logger.info("cmd_approve user=%s finding_id=%d reason=%.80r", user_id, finding_id, reason)
        result = await approve_finding(finding_id, reason, approved_by=user_id)
        if result["ok"]:
            await respond(f"✅ Finding #{finding_id} đã được approve bởi <@{user_id}>")
        else:
            await respond(f"❌ Lỗi: `{result['error']}`")

    @app.command("/revoke")
    async def cmd_revoke(ack, respond, command):
        await ack()
        parts = (command.get("text") or "").split(maxsplit=1)
        finding_id = _parse_id(parts[0]) if parts else None
        reason = parts[1].strip() if len(parts) > 1 else ""
        if finding_id is None:
            await respond("Usage: `/revoke <finding_id> <reason>`")
            return
        if len(reason) < 20:
            await respond(f"⚠️ Lý do phải ít nhất 20 ký tự.")
            return
        user_id = command["user_id"]
        logger.info("cmd_revoke user=%s finding_id=%d reason=%.80r", user_id, finding_id, reason)
        result = await revoke_finding(finding_id, reason, revoked_by=user_id)
        if result["ok"]:
            await respond(f"❌ Finding #{finding_id} đã bị revoke bởi <@{user_id}>")
        else:
            await respond(f"❌ Lỗi: `{result['error']}`")

    @app.command("/secstats")
    async def cmd_stats(ack, respond):
        await ack()
        stats = await get_stats()
        sev = stats["by_severity"]
        sta = stats["by_status"]
        text = (
            f"*Security Dashboard* — {stats['total']} findings tổng\n"
            f"🔴 Critical: {sev.get('critical', 0)}  🟠 High: {sev.get('high', 0)}  "
            f"🟡 Medium: {sev.get('medium', 0)}  🟢 Low: {sev.get('low', 0)}\n"
            f"⏳ Pending: {sta.get('pending_review', 0)}  "
            f"🤖 AI analyzed: {sta.get('ai_analyzed', 0)}  "
            f"✅ Approved: {sta.get('approved', 0)}  ❌ Revoked: {sta.get('revoked', 0)}"
        )
        await respond(text)


def _parse_id(text: str | None) -> int | None:
    try:
        return int((text or "").strip())
    except (ValueError, TypeError):
        return None
