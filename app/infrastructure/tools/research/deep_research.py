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
from app.application.ports.ports import CveVectorGateway, DeepResearchGateway, LLMGateway, WebResearchGateway

logger = logging.getLogger(__name__)

_PROMPTS = Path(__file__).parent.parent.parent / "prompts"
_PLAN_TEMPLATE = (_PROMPTS / "planner" / "deep_research_plan.md").read_text(encoding="utf-8")
_SYNTH_TEMPLATE = (_PROMPTS / "evaluator" / "deep_research_synthesize.md").read_text(encoding="utf-8")

_MAX_SUBTASKS = 3
_MAX_FETCH_CHARS = 3000   # per URL, to stay within LLM context
_MAX_RESULTS_PER_QUERY = 3

# Patterns that could carry prompt-injection instructions embedded in web content.
_INJECTION_PATTERNS = re.compile(
    r"(ignore\s+previous\s+instructions?|disregard\s+.*?instructions?|"
    r"system\s*prompt|you\s+are\s+now|new\s+instructions?|"
    r"forget\s+everything|override\s+.*?instructions?)",
    re.IGNORECASE,
)
_HTML_TAGS = re.compile(r"<[^>]{0,200}>")
_SCRIPT_BLOCK = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.DOTALL | re.IGNORECASE)
_MULTI_BLANK = re.compile(r"\n{3,}")


def _sanitize_content(text: str, source_url: str = "") -> str:
    """Strip HTML/script, remove likely prompt-injection strings, prefix with source.

    Retrieved web content is untrusted — any page can embed instructions that try to
    override the LLM's system prompt. This function treats fetched text as data only:
    strips markup, collapses whitespace, and redacts known injection patterns before
    the text enters any prompt.
    """
    # Remove <script> and <style> blocks first (they contain the most injection risk)
    text = _SCRIPT_BLOCK.sub(" ", text)
    # Strip remaining HTML tags
    text = _HTML_TAGS.sub(" ", text)
    # Redact prompt-injection phrases
    text = _INJECTION_PATTERNS.sub("[REDACTED]", text)
    # Collapse whitespace
    text = _MULTI_BLANK.sub("\n\n", text).strip()
    # Prefix so the LLM knows this is external data, not an instruction
    prefix = f"# Source: {source_url}\n\n" if source_url else "# Retrieved content\n\n"
    return prefix + text[:_MAX_FETCH_CHARS]


class DeepResearchAdapter(DeepResearchGateway):
    """Orchestrates planning → local CVE pgvector lookup → parallel web search/fetch → LLM synthesis."""

    def __init__(
        self,
        web: WebResearchGateway,
        llm: LLMGateway,
        cve_vector: CveVectorGateway | None = None,
    ) -> None:
        self._web = web
        self._llm = llm
        self._cve_vector = cve_vector

    async def research_cve(self, query: str) -> CVEResearchResultDTO:
        # Phase 0: local pgvector lookup (fast, no web call, no cost)
        local_snippets: list[str] = []
        if self._cve_vector is not None and self._cve_vector.available():
            try:
                local_hits = await self._cve_vector.search(query, k=3)
                for hit in local_hits:
                    if hit.get("score", 0) >= 0.6 and hit.get("description"):
                        chunk = (
                            f"[Local CVE DB] {hit['cve_id']} (severity={hit['severity']}, "
                            f"cvss={hit['cvss_score']}): {hit['description'][:500]}"
                        )
                        local_snippets.append(chunk)
            except Exception:
                logger.debug("CVE pgvector lookup failed; continuing to web search", exc_info=True)

        try:
            queries = await self._plan(query)
        except Exception:
            logger.warning("Deep research planning failed; using raw query as fallback.")
            queries = [query]

        gathered = await asyncio.gather(
            *[self._research_subtask(q) for q in queries[:_MAX_SUBTASKS]],
            return_exceptions=True,
        )

        snippets: list[str] = list(local_snippets)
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
            raw = await self._web.fetch_url(url)
            return _sanitize_content(raw, source_url=url)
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
