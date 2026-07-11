"""Deep Research adapter — multi-step CVE/advisory research over the web.

Three phases per research call:
  1. Plan   — LLM decomposes the query into focused search sub-queries.
  2. Search — parallel DuckDuckGo searches + top-URL fetch for each sub-query.
  3. Synth  — LLM consolidates gathered text into a CVEResearchResultDTO.

This is a pure infrastructure adapter: it implements DeepResearchGateway and
depends only on WebResearchGateway + LLMGateway (both injected). No direct
imports of HTTP clients or LLM SDKs.
"""
import asyncio
import json
import logging
import re
from pathlib import Path

from app.application.dto.research import CVEResearchResultDTO
from app.application.ports.ports import DeepResearchGateway, LLMGateway, WebResearchGateway

logger = logging.getLogger(__name__)

_PROMPTS = Path(__file__).parent.parent.parent / "prompts"
_PLAN_TEMPLATE = (_PROMPTS / "planner" / "deep_research_plan.md").read_text(encoding="utf-8")
_SYNTH_TEMPLATE = (_PROMPTS / "evaluator" / "deep_research_synthesize.md").read_text(encoding="utf-8")

_MAX_SUBTASKS = 3
_MAX_FETCH_CHARS = 3000   # per URL, to stay within LLM context
_MAX_RESULTS_PER_QUERY = 3


class DeepResearchAdapter(DeepResearchGateway):
    """Orchestrates planning → parallel search/fetch → LLM synthesis."""

    def __init__(self, web: WebResearchGateway, llm: LLMGateway) -> None:
        self._web = web
        self._llm = llm

    async def research_cve(self, query: str) -> CVEResearchResultDTO:
        try:
            queries = await self._plan(query)
        except Exception:
            logger.warning("Deep research planning failed; using raw query as fallback.")
            queries = [query]

        gathered = await asyncio.gather(
            *[self._research_subtask(q) for q in queries[:_MAX_SUBTASKS]],
            return_exceptions=True,
        )

        snippets: list[str] = []
        citations: list[str] = []
        for result in gathered:
            if isinstance(result, Exception):
                continue
            text, urls = result
            if text:
                snippets.append(text)
            citations.extend(urls)

        if not snippets:
            return CVEResearchResultDTO(
                query=query,
                summary="Không tìm thấy thông tin liên quan từ web.",
                citations=[],
            )

        try:
            dto = await self._synthesize(query, snippets, citations)
        except Exception:
            logger.warning("Deep research synthesis failed; returning raw snippets.")
            dto = CVEResearchResultDTO(
                query=query,
                summary=" ".join(snippets)[:800],
                citations=citations,
            )

        return dto

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _plan(self, query: str) -> list[str]:
        """Ask LLM to break the query into focused sub-queries."""
        prompt = _PLAN_TEMPLATE.format(query=query, max_subtasks=_MAX_SUBTASKS)
        raw = await self._llm.generate_text(prompt)
        # Extract JSON array from the response (LLM may wrap it in markdown)
        match = re.search(r"\[.*?\]", raw, re.DOTALL)
        if not match:
            return [query]
        queries = json.loads(match.group())
        if not isinstance(queries, list):
            return [query]
        return [str(q).strip() for q in queries if q]

    async def _research_subtask(self, query: str) -> tuple[str, list[str]]:
        """Search for query, fetch the top URLs, return (combined_text, urls)."""
        results = await self._web.search(query, max_results=_MAX_RESULTS_PER_QUERY)
        urls = [r.url for r in results if r.url]
        snippets = [f"[{r.title}] {r.snippet}" for r in results if r.snippet]

        fetch_tasks = [self._safe_fetch(url) for url in urls[:2]]
        pages = await asyncio.gather(*fetch_tasks, return_exceptions=True)
        for page in pages:
            if isinstance(page, str) and page:
                snippets.append(page[:_MAX_FETCH_CHARS])

        return "\n\n".join(snippets), urls

    async def _safe_fetch(self, url: str) -> str:
        try:
            return await self._web.fetch_url(url)
        except Exception:
            return ""

    async def _synthesize(
        self,
        query: str,
        snippets: list[str],
        citations: list[str],
    ) -> CVEResearchResultDTO:
        """Ask LLM to synthesize gathered content into a structured DTO."""
        content = "\n\n---\n\n".join(snippets)
        prompt = _SYNTH_TEMPLATE.format(query=query, content=content[:6000])
        data = await self._llm.generate_json(prompt)

        if not isinstance(data, dict):
            data = {}

        cvss = data.get("cvss_score")
        if cvss is not None:
            try:
                cvss = float(cvss)
            except (TypeError, ValueError):
                cvss = None

        return CVEResearchResultDTO(
            query=query,
            summary=str(data.get("summary") or "").strip(),
            patch_available=_parse_bool(data.get("patch_available")),
            poc_available=_parse_bool(data.get("poc_available")),
            affected_versions=str(data.get("affected_versions") or "").strip(),
            fix_version=str(data.get("fix_version") or "").strip(),
            cvss_score=cvss,
            citations=list(dict.fromkeys(citations)),  # deduplicate, preserve order
        )


def _parse_bool(value) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() in ("true", "yes", "1")
    return bool(value)
