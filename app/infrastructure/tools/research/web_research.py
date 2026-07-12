"""Adapter: WebResearchGateway backed by LangChain's built-in tools.

Search  -> DuckDuckGoSearchResults (no API key)
Fetch   -> RequestsGetTool (allow_dangerous_requests; URL is validated by the
           use case before it reaches here)
"""
import logging

from langchain_community.tools import DuckDuckGoSearchResults
from langchain_community.tools.requests.tool import RequestsGetTool
from langchain_community.utilities.requests import TextRequestsWrapper

from app.application.dto.research import SearchResultDTO
from app.application.ports.ports import WebResearchGateway

logger = logging.getLogger(__name__)

_MAX_FETCH_CHARS = 8000  # cap page text so it does not blow up the LLM context


class LangChainWebResearchGateway(WebResearchGateway):
    def __init__(self) -> None:
        # output_format="list" -> ainvoke returns list[{title, link, snippet}]
        self._search = DuckDuckGoSearchResults(output_format="list", num_results=5)
        self._get = RequestsGetTool(
            requests_wrapper=TextRequestsWrapper(headers={"User-Agent": "DevSecAgent/0.1"}),
            allow_dangerous_requests=True,
        )

    async def search(self, query: str, max_results: int = 5) -> list[SearchResultDTO]:
        raw = await self._search.ainvoke(query)
        items = raw if isinstance(raw, list) else []
        out: list[SearchResultDTO] = []
        for it in items[:max_results]:
            if not isinstance(it, dict):
                continue
            out.append(
                SearchResultDTO(
                    title=it.get("title", ""),
                    url=it.get("link", "") or it.get("url", ""),
                    snippet=it.get("snippet", ""),
                )
            )
        return out

    async def fetch_url(self, url: str) -> str:
        text = await self._get.ainvoke(url)
        if not isinstance(text, str):
            text = str(text)
        return text[:_MAX_FETCH_CHARS]
