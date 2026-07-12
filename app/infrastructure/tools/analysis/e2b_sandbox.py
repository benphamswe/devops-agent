"""
E2B sandbox execution for the Data Analysis specialist.

Flow:
  1. Fetch all findings from DB → serialize to CSV
  2. Spin up an E2B sandbox
  3. Upload findings.csv to /data/findings.csv inside the sandbox
  4. Install matplotlib + seaborn (pre-cached by E2B after first run)
  5. Run the LLM-generated analysis code
  6. Download any .png files from /charts/
  7. Upload each chart to Slack (channel + thread from RunnableConfig)
  8. Return {output, charts_uploaded, error}
"""
import asyncio
import csv
import io
import logging
from typing import Any

from slack_sdk import WebClient
from sqlalchemy import select

from app.domain.entities.finding import Finding
from app.infrastructure.databases.engine import AsyncSessionLocal
from app.shared.config import settings

logger = logging.getLogger(__name__)

_SANDBOX_SETUP = """\
import os
os.makedirs('/data', exist_ok=True)
os.makedirs('/charts', exist_ok=True)
import matplotlib
matplotlib.use('Agg')
"""


async def _fetch_findings_csv() -> bytes:
    """Pull all findings from the DB and return as CSV bytes."""
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(
                Finding.id,
                Finding.rule_id,
                Finding.tool,
                Finding.severity,
                Finding.file_path,
                Finding.status,
                Finding.owasp_category,
                Finding.created_at,
            ).order_by(Finding.created_at.desc()).limit(2000)
        )).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "rule_id", "tool", "severity", "file_path", "status", "owasp_category", "created_at"])
    for r in rows:
        writer.writerow([
            r.id, r.rule_id, r.tool, r.severity, r.file_path,
            r.status, r.owasp_category,
            r.created_at.isoformat() if r.created_at else "",
        ])
    return buf.getvalue().encode("utf-8")


def _upload_to_slack(
    png_bytes: bytes,
    filename: str,
    channel_id: str,
    thread_ts: str | None,
    caption: str,
) -> None:
    """Upload a chart PNG to Slack. Skips silently if channel_id is empty."""
    if not channel_id:
        logger.debug("e2b_sandbox: channel_id empty — skipping Slack upload for %s", filename)
        return
    client = WebClient(token=settings.slack_bot_token)
    kwargs: dict[str, Any] = {
        "channel": channel_id,
        "content": png_bytes,
        "filename": filename,
        "initial_comment": caption,
    }
    if thread_ts:
        kwargs["thread_ts"] = thread_ts
    client.files_upload_v2(**kwargs)


async def run_analysis_in_sandbox(
    code: str,
    channel_id: str,
    thread_ts: str | None,
) -> dict:
    """Execute analysis code in an E2B sandbox with findings pre-loaded.

    Returns {output: str, charts_uploaded: int, error: str | None}.
    """
    try:
        from e2b_code_interpreter import Sandbox
    except ImportError:
        return {"output": "", "charts_uploaded": 0, "error": "e2b-code-interpreter not installed"}

    if not settings.e2b_api_key:
        return {"output": "", "charts_uploaded": 0, "error": "E2B_API_KEY not configured"}

    try:
        csv_bytes = await _fetch_findings_csv()
    except Exception as exc:
        logger.exception("e2b_sandbox: failed to fetch findings")
        return {"output": "", "charts_uploaded": 0, "error": f"DB fetch failed: {exc}"}

    def _run_sync() -> dict:
        sbx = Sandbox.create(api_key=settings.e2b_api_key)
        try:
            # Upload findings data
            sbx.files.make_dir("/data")
            sbx.files.make_dir("/charts")
            sbx.files.write("/data/findings.csv", csv_bytes)

            # One-time setup (matplotlib Agg backend)
            sbx.run_code(_SANDBOX_SETUP)

            # Install vis libs — E2B caches pip installs across restarts
            sbx.run_code("import subprocess; subprocess.run(['pip', 'install', '-q', 'matplotlib', 'seaborn'], check=True)")

            # Run the agent-generated analysis code
            result = sbx.run_code(code)
            output = (result.text or "").strip()

            # Collect chart files
            charts_uploaded = 0
            try:
                chart_files = sbx.files.list("/charts")
                for f in chart_files:
                    if not f.name.endswith(".png"):
                        continue
                    png_bytes = bytes(sbx.files.read(f"/charts/{f.name}", format="bytes"))
                    try:
                        _upload_to_slack(
                            png_bytes=png_bytes,
                            filename=f.name,
                            channel_id=channel_id,
                            thread_ts=thread_ts,
                            caption=f"Biểu đồ: {f.name}",
                        )
                        charts_uploaded += 1
                    except Exception as slack_err:
                        logger.warning("e2b_sandbox: Slack upload failed file=%s: %s", f.name, slack_err)
            except Exception as list_err:
                logger.warning("e2b_sandbox: listing /charts failed: %s", list_err)

            return {"output": output, "charts_uploaded": charts_uploaded, "error": None}
        finally:
            sbx.kill()

    try:
        return await asyncio.get_event_loop().run_in_executor(None, _run_sync)
    except Exception as exc:
        logger.exception("e2b_sandbox: sandbox execution failed")
        return {"output": "", "charts_uploaded": 0, "error": str(exc)}
