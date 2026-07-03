"""Application ports (interfaces) for external I/O.

Use cases depend on these abstractions; concrete implementations live in the
adapter layer (e.g. src/services/). This keeps the application independent of the
specific search/HTTP provider behind it.
"""
# Lazy annotations: the FindingRepository.list method shadows the builtin `list`
# inside the class body, so eager evaluation of a later `list[Finding]` annotation
# would subscript the method. Stringized annotations sidestep that entirely.
from __future__ import annotations

from abc import ABC, abstractmethod

from ..dto.code_context import CodeContextDTO
from ..dto.findings import SimilarFindingDTO
from ..dto.research import SearchResultDTO
from ..models.entities import Finding


class WebResearchGateway(ABC):
    """Outbound port for web research: search the web and fetch a page's text."""

    @abstractmethod
    async def search(self, query: str, max_results: int = 5) -> list[SearchResultDTO]:
        ...

    @abstractmethod
    async def fetch_url(self, url: str) -> str:
        ...


class FindingRepository(ABC):
    """Data-access port for findings. Implementations own the Session + queries.

    Returned entities are detached snapshots safe to read after the call; mutations
    go through update_fields, never by mutating a returned entity.
    """

    @abstractmethod
    async def get(self, finding_id: int) -> Finding | None:
        ...

    @abstractmethod
    async def list(
        self, severity: str | None = None, status: str | None = None, limit: int = 200
    ) -> list[Finding]:
        ...

    @abstractmethod
    async def list_resolved(self, exclude_id: int | None = None, limit: int = 500) -> list[Finding]:
        """Findings carrying a resolution signal (approved/revoked status, a triage
        verdict, or a fix outcome) — the candidate pool for RAG retrieval."""
        ...

    @abstractmethod
    async def update_fields(self, finding_id: int, **fields) -> None:
        """Persist a partial update. Unknown column names are ignored."""
        ...


class CodeContextGateway(ABC):
    """Outbound port for reading repository source (wraps the GitHub client)."""

    @abstractmethod
    async def get_context(
        self, file_path: str, line_number: int | None, radius: int = 40
    ) -> CodeContextDTO:
        """Source lines around line_number (+/- radius). available=False on failure."""
        ...

    @abstractmethod
    async def get_file(self, path: str, branch: str) -> str | None:
        """Full text of a file on a branch, or None if it does not exist."""
        ...

    @abstractmethod
    async def get_default_branch(self) -> str:
        ...


class LLMGateway(ABC):
    """Outbound port for one-shot structured LLM calls (wraps the provider factory)."""

    @abstractmethod
    async def generate_json(self, prompt: str) -> dict:
        """Run a completion and parse a JSON object from it. Returns {} on failure."""
        ...

    @abstractmethod
    async def generate_text(self, prompt: str) -> str:
        ...

    @abstractmethod
    def available(self) -> bool:
        """Whether an LLM is configured/reachable (callers degrade gracefully if not)."""
        ...


class FindingRetriever(ABC):
    """Retrieval port for RAG: find resolved findings similar to a query finding."""

    @abstractmethod
    async def find_similar(self, finding: Finding, k: int = 5) -> list[SimilarFindingDTO]:
        ...


class EmbeddingGateway(ABC):
    """Outbound port for text embeddings (wraps the embedding provider)."""

    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        """Embed a single text into a dense vector. Returns [] on failure."""
        ...

    @abstractmethod
    def dimension(self) -> int:
        ...

    @abstractmethod
    def available(self) -> bool:
        """Whether an embedding provider is configured (callers fall back if not)."""
        ...


class AgentMemoryStore(ABC):
    """Port for persisting and retrieving cross-session episodic memories.

    Implementations own the session and queries; use cases depend on this
    interface so they remain independent of the storage backend.
    """

    @abstractmethod
    async def save(self, key: str, value: str, user_id: str, thread_id: str) -> None:
        """Insert a new memory entry.

        key    -- structured identifier (e.g. "finding:42:verdict", "rule:semgrep.sql-injection")
        value  -- human-readable decision summary, stored verbatim
        """
        ...

    @abstractmethod
    async def search(self, query: str, limit: int = 5) -> list[dict]:
        """Return up to *limit* memories whose value contains *query* (case-insensitive).

        Each dict has keys: key, value, user_id, created_at.
        """
        ...
