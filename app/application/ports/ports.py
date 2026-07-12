"""Application-layer gateway ports (interfaces for external services).

Repository and memory ports live in app.domain.repositories — they are
domain contracts. These ports are application-level: they define how use
cases reach out to LLM, embedding, web, and source-control services.
"""
from abc import ABC, abstractmethod

from app.application.dto.research import CVEResearchResultDTO, SearchResultDTO
from app.application.dto.code_context import CodeContextDTO
from app.application.dto.findings import SimilarFindingDTO
from app.domain.entities.finding import Finding


class WebResearchGateway(ABC):
    @abstractmethod
    async def search(self, query: str, max_results: int = 5) -> list[SearchResultDTO]: ...

    @abstractmethod
    async def fetch_url(self, url: str) -> str: ...


class CodeContextGateway(ABC):
    @abstractmethod
    async def get_context(
        self, file_path: str, line_number: int | None, radius: int = 40
    ) -> CodeContextDTO: ...

    @abstractmethod
    async def get_file(self, path: str, branch: str) -> str | None: ...

    @abstractmethod
    async def get_default_branch(self) -> str: ...


class LLMGateway(ABC):
    @abstractmethod
    async def generate_json(self, prompt: str) -> dict: ...

    @abstractmethod
    async def generate_text(self, prompt: str) -> str: ...

    @abstractmethod
    def available(self) -> bool: ...


class EmbeddingGateway(ABC):
    @abstractmethod
    async def embed(self, text: str) -> list[float]: ...

    @abstractmethod
    def dimension(self) -> int: ...

    @abstractmethod
    def available(self) -> bool: ...


class DeepResearchGateway(ABC):
    """Multi-step web research: plan → parallel search/fetch → synthesize."""

    @abstractmethod
    async def research_cve(self, query: str) -> CVEResearchResultDTO: ...


class FindingRetriever(ABC):
    """Port for retrieving similar resolved findings (RAG precedent lookup).

    Use cases depend on this interface; concrete adapters (lexical, pgvector,
    hybrid) are injected at the infrastructure wiring point (graph/tools.py).
    """

    @abstractmethod
    async def find_similar(self, finding: Finding, k: int = 5) -> list[SimilarFindingDTO]: ...


class CveVectorGateway(ABC):
    """Semantic CVE lookup backed by pgvector — local-first, no web call."""

    @abstractmethod
    async def search(self, query: str, k: int = 5) -> list[dict]: ...

    @abstractmethod
    def available(self) -> bool: ...
