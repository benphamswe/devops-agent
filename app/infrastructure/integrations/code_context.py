"""GitHub-backed CodeContextGateway (adapter, layer 3).

Reads repository source via the existing github_client. Never raises to the caller:
read failures degrade to an unavailable CodeContextDTO / None, so triage and
verification can proceed in a degraded mode.
"""
from __future__ import annotations

import logging

from app.application.dto.code_context import CodeContextDTO
from app.application.ports.ports import CodeContextGateway
from . import github_client as gh

logger = logging.getLogger(__name__)


class GitHubCodeContextGateway(CodeContextGateway):
    async def get_default_branch(self) -> str:
        return await gh.get_default_branch()

    async def get_file(self, path: str, branch: str) -> str | None:
        try:
            data = await gh.get_file(path, branch)
            return data["content"]
        except Exception:
            logger.info("get_file miss: %s @ %s", path, branch)
            return None

    async def get_context(
        self, file_path: str, line_number: int | None, radius: int = 40
    ) -> CodeContextDTO:
        if not file_path:
            return CodeContextDTO(
                file_path="", start_line=0, end_line=0, snippet="", available=False
            )
        try:
            branch = await gh.get_default_branch()
            content = await self.get_file(file_path, branch)
        except Exception:
            content = None
        if content is None:
            return CodeContextDTO(
                file_path=file_path, start_line=0, end_line=0, snippet="", available=False
            )

        lines = content.splitlines()
        if line_number and line_number > 0:
            start = max(0, line_number - 1 - radius)
            end = min(len(lines), line_number - 1 + radius + 1)
        else:
            start, end = 0, min(len(lines), radius * 2)
        # 1-based line numbers in the rendered snippet for the model.
        numbered = [f"{i + 1:>5} | {lines[i]}" for i in range(start, end)]
        return CodeContextDTO(
            file_path=file_path,
            start_line=start + 1,
            end_line=end,
            snippet="\n".join(numbered),
            available=True,
        )
