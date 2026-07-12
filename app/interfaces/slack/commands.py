"""
Slash command handlers. Each command maps to a direct tool call (no agent loop needed).
Free-text messages go through the agent loop in events.py.
"""
import logging

from slack_bolt.async_app import AsyncApp

from app.infrastructure.graph.tools_impl import approve_finding, get_finding, get_stats, list_findings, revoke_finding
from app.infrastructure.llm.service import explain_finding
from app.application.use_cases.pentest import GetPentestReportUseCase, GetPentestStatusUseCase, StartPentestScanUseCase

_start_pentest = StartPentestScanUseCase()
_get_pentest_status = GetPentestStatusUseCase()
_get_pentest_report = GetPentestReportUseCase()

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


    @app.command("/pentest")
    async def cmd_pentest(ack, respond, command, client):
        await ack()
        text = (command.get("text") or "").strip()
        logger.info("cmd_pentest raw_text=%r user=%s", text, command.get("user_id"))
        try:
            await _handle_pentest(respond, command, client, text)
        except Exception:
            logger.exception("cmd_pentest unhandled error text=%r", text)
            await respond("Lỗi nội bộ — xem log để biết chi tiết.")

    async def _handle_pentest(respond, command, client, text):
        parts = text.split()
        user_id = command["user_id"]

        # "/pentest status <scan_id>"
        if parts and parts[0].strip("`").lower() == "status":
            scan_id = parts[1].strip("`") if len(parts) > 1 else ""
            if not scan_id:
                await respond("Usage: `/pentest status <scan_id>`")
                return
            logger.info("cmd_pentest status user=%s scan_id=%s", user_id, scan_id)
            rec = await _get_pentest_status.execute(scan_id)
            if rec is None:
                logger.warning("cmd_pentest status: scan not found scan_id=%s", scan_id)
                await respond(f"Scan `{scan_id}` không tìm thấy.")
                return
            logger.info(
                "cmd_pentest status: found scan_id=%s status=%s findings=%d",
                scan_id, rec.status, rec.total_findings,
            )
            icon = {"pending": "⏳", "running": "🔄", "completed": "✅", "failed": "❌"}.get(rec.status, "⚪")
            msg = (
                f"{icon} *Pentest Scan* `{rec.scan_id[:8]}...`\n"
                f"Target: `{rec.target_url}`\n"
                f"Status: *{rec.status}*  |  Mode: {rec.scan_mode}  |  Findings: {rec.total_findings}"
            )
            if rec.error_message:
                msg += f"\nLỗi: `{rec.error_message[:200]}`"
            await respond(msg)
            return

        # "/pentest report <scan_id>"
        if parts and parts[0].strip("`").lower() == "report":
            scan_id = parts[1].strip("`") if len(parts) > 1 else ""
            if not scan_id:
                await respond("Usage: `/pentest report <scan_id>`")
                return
            logger.info("cmd_pentest report user=%s scan_id=%s", user_id, scan_id)
            scan, findings = await _get_pentest_report.execute(scan_id)
            if scan is None:
                logger.warning("cmd_pentest report: scan not found scan_id=%s", scan_id)
                await respond(f"Scan `{scan_id}` không tìm thấy.")
                return
            logger.info(
                "cmd_pentest report: found scan_id=%s status=%s findings=%d html_path=%r",
                scan_id, scan.status, len(findings), scan.report_html_path,
            )

            duration = ""
            if scan.started_at and scan.completed_at:
                secs = int((scan.completed_at - scan.started_at).total_seconds())
                duration = f"{secs}s"

            # Severity summary counts
            sev_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
            for f in findings:
                sev_counts[f["severity"]] = sev_counts.get(f["severity"], 0) + 1

            summary_parts = [
                f"🔴 {sev_counts['critical']} Critical",
                f"🟠 {sev_counts['high']} High",
                f"🟡 {sev_counts['medium']} Medium",
                f"🟢 {sev_counts['low']} Low",
            ]
            header = (
                f"*Pentest Report* — `{scan.scan_id[:8]}...`\n"
                f"Target: `{scan.target_url}`  |  Mode: `{scan.scan_mode}`"
                f"  |  Status: `{scan.status}`"
                + (f"  |  Duration: {duration}" if duration else "") + "\n"
                f"Findings: *{scan.total_findings}*  —  "
                + "  ".join(summary_parts) + "\n"
            )

            if not findings:
                await respond(header + "_Không có findings nào._")
                return

            # Upload HTML report to Slack
            import os
            html_path = scan.report_html_path
            if html_path and os.path.exists(html_path):
                try:
                    await client.files_upload_v2(
                        channel=command["channel_id"],
                        file=html_path,
                        filename=f"pentest-report-{scan.scan_id[:8]}.html",
                        initial_comment=header,
                    )
                    logger.info("cmd_pentest report: HTML uploaded scan_id=%s", scan_id)
                except Exception as e:
                    logger.warning("cmd_pentest report: file upload failed: %s", e)
                    await respond(header + f"_Upload thất bại: {e}_")
            else:
                logger.warning(
                    "cmd_pentest report: no HTML file scan_id=%s html_path=%r",
                    scan_id, html_path,
                )
                await respond(header + "_Scan này chưa có file HTML (scan failed hoặc chưa hoàn thành)._")
            return

        # "/pentest <url> [quick|standard|full]"
        if not parts:
            await respond(
                "Usage:\n"
                "  `/pentest <url>` — start quick scan\n"
                "  `/pentest <url> quick|standard|full` — choose scan depth\n"
                "  `/pentest status <scan_id>` — check scan status\n"
                "  `/pentest report <scan_id>` — view full findings report"
            )
            return

        target_url = _parse_url(parts[0])
        scan_mode = parts[1].lower() if len(parts) > 1 else "quick"
        if scan_mode not in ("quick", "standard", "full"):
            scan_mode = "quick"

        if not target_url.startswith(("http://", "https://")):
            await respond(f"URL không hợp lệ. Nhận được: `{parts[0]}`")
            return

        logger.info("cmd_pentest user=%s target=%s mode=%s", user_id, target_url, scan_mode)
        await respond(f"⏳ Đang khởi tạo pentest scan cho `{target_url}` (mode={scan_mode})...")

        result = await _start_pentest.execute(target_url, requested_by=user_id, scan_mode=scan_mode)

        if result.status == "rejected":
            await respond(f"❌ Bị từ chối: {result.message}")
            return

        sid = result.scan_id
        await respond(
            f"✅ Scan đã bắt đầu!\n"
            f"Scan ID: `{sid}`\n"
            f"Target: `{result.target_url}`\n"
            f"Mode: {scan_mode}\n\n"
            f"*Theo dõi & xem kết quả:*\n"
            f"  • `/pentest status {sid}` — kiểm tra tiến trình\n"
            f"  • `/pentest report {sid}` — xem danh sách findings sau khi hoàn thành\n"
            f"  • `/explain <finding_id>` — phân tích chi tiết từng lỗ hổng\n"
            f"  • `/findings high` — xem tất cả findings HIGH trong hệ thống\n"
            f"  • Hoặc chat trực tiếp: _\"phân tích kết quả scan {sid[:8]}...\"_"
        )


    @app.command("/help")
    async def cmd_help(ack, respond):
        await ack()
        await respond(
            "*DevSec Agent — Hướng dẫn sử dụng*\n\n"
            "*Pentest (kiểm thử xâm nhập)*\n"
            "  `/pentest <url>` — bắt đầu quick scan (headers, CORS, info disclosure)\n"
            "  `/pentest <url> standard` — scan tiêu chuẩn (+ SQLi, XSS, path traversal...)\n"
            "  `/pentest <url> full` — scan toàn diện (tất cả 30+ checks)\n"
            "  `/pentest status <scan_id>` — kiểm tra tiến trình scan\n"
            "  `/pentest report <scan_id>` — xem báo cáo findings của scan\n\n"
            "*Findings (lỗ hổng từ CI/CD)*\n"
            "  `/findings` — danh sách findings cần review\n"
            "  `/findings critical|high|medium|low` — lọc theo mức độ\n"
            "  `/explain <id>` — phân tích chi tiết finding\n"
            "  `/approve <id> <lý do>` — phê duyệt finding (lý do tối thiểu 20 ký tự)\n"
            "  `/revoke <id> <lý do>` — từ chối finding\n\n"
            "*Thống kê*\n"
            "  `/secstats` — dashboard tổng quan số lượng findings theo severity & status\n\n"
            "*Chat với Agent*\n"
            "  Nhắn tin trực tiếp vào channel để hỏi agent phân tích, triage, hoặc gợi ý fix.\n"
            "  Ví dụ: _\"phân tích finding #12\"_, _\"tạo PR fix cho finding #5\"_,\n"
            "  _\"scan https://example.com và cho tôi biết lỗ hổng nào nghiêm trọng nhất\"_"
        )


def _parse_url(raw: str) -> str:
    """Normalize a URL from Slack slash command text.

    Slack may format URLs in several ways:
    - <https://example.com>              — angle-bracket wrapped
    - <https://example.com|example.com> — wrapped with display text
    - example.com                        — scheme stripped by Slack composer
    - `example.com`                      — backtick code-span from Slack
    """
    url = raw.strip()
    # Strip backtick code-span formatting (` or ```)
    url = url.strip("`")
    # Strip Slack angle-bracket link format
    if url.startswith("<") and url.endswith(">"):
        url = url[1:-1]
        url = url.split("|")[0]
    # Auto-prepend https:// when Slack stripped the scheme
    if url and "://" not in url:
        url = "https://" + url
    return url


def _parse_id(text: str | None) -> int | None:
    try:
        return int((text or "").strip())
    except (ValueError, TypeError):
        return None


