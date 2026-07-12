"""
Background GitHub poller — fallback khi webhook miss hoặc CI không call được agent.

Poll GitHub mỗi POLLING_INTERVAL_SECONDS giây, tìm workflow runs mới hơn
run_id đã xử lý lần cuối (query từ DB), rồi trigger process_run().
Dedup trong processor đảm bảo không lưu trùng nếu webhook đã xử lý trước.
"""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy import func, select

from app.shared.config import settings
from app.infrastructure.databases.engine import AsyncSessionLocal
from app.domain.entities.finding import Finding
from app.infrastructure.integrations.github_client import list_workflow_runs
from app.infrastructure.parsers.processor import process_run

logger = logging.getLogger(__name__)

# Conclusions worth ingesting — "failure" thường là security gate trip
INGESTIBLE_CONCLUSIONS = ("success", "failure")


class GitHubPoller:
    def __init__(self) -> None:
        self.interval = settings.polling_interval_seconds
        self.workflow_name = settings.polling_workflow_name
        self.branch = settings.polling_branch

    async def start(self) -> None:
        logger.info(
            "Poller started — interval=%ds workflow=%r branch=%r",
            self.interval, self.workflow_name, self.branch,
        )
        while True:
            await asyncio.sleep(self.interval)
            try:
                await self._poll()
            except Exception:
                logger.exception("Polling cycle failed")

    async def _poll(self) -> None:
        last_run_id = await self._get_last_processed_run_id()
        runs = await list_workflow_runs(self.workflow_name, self.branch)

        new_runs = sorted(
            [
                r for r in runs
                if r["id"] > last_run_id
                and r.get("conclusion") in INGESTIBLE_CONCLUSIONS
            ],
            key=lambda r: r["id"],
        )

        if not new_runs:
            logger.debug("Poller: no new runs since run_id=%d", last_run_id)
            return

        logger.info("Poller: %d new run(s) to process", len(new_runs))
        for run in new_runs:
            logger.info("Poller processing run %d", run["id"])
            try:
                await process_run(run["id"])
            except Exception:
                logger.exception("Poller failed to process run %d", run["id"])

    @staticmethod
    async def _get_last_processed_run_id() -> int:
        """Query max numeric github_run_id from findings table."""
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(func.max(Finding.github_run_id))
            )
            raw = result.scalar_one_or_none()
            if raw is None:
                return 0
            try:
                return int(raw)
            except (ValueError, TypeError):
                return 0
