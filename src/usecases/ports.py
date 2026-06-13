"""Application ports (interfaces) for external I/O.

Use cases depend on these abstractions; concrete implementations live in the
adapter layer (e.g. src/services/). This keeps the application independent of the
specific search/HTTP provider behind it.
"""
from abc import ABC, abstractmethod

from ..dto.research import SearchResultDTO


class WebResearchGateway(ABC):
    """Outbound port for web research: search the web and fetch a page's text."""

    @abstractmethod
    async def search(self, query: str, max_results: int = 5) -> list[SearchResultDTO]:
        ...

    @abstractmethod
    async def fetch_url(self, url: str) -> str:
        ...
