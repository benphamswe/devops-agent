"""Web-research use cases.

Business rules for searching the web and fetching advisory pages, including the
SSRF guard that keeps the fetch limited to public http/https targets. Use cases
depend only on the WebResearchGateway port, never on a concrete HTTP/search client.
"""
import ipaddress
from urllib.parse import urlparse

from app.application.dto.research import CVEResearchResultDTO, SearchResultDTO
from app.application.ports.ports import DeepResearchGateway, WebResearchGateway

_BLOCKED_HOSTS = {"localhost", "metadata", "metadata.google.internal"}


def _ensure_safe_url(url: str) -> None:
    """Reject non-http(s) schemes and any host that resolves to an internal address.

    Note: this is a hostname/literal-IP guard, not a full DNS-resolution SSRF check.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Chỉ cho phép URL http/https.")
    host = (parsed.hostname or "").lower()
    if not host or host in _BLOCKED_HOSTS:
        raise ValueError("URL không hợp lệ hoặc bị chặn.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None  # a domain name, not a literal IP
    if ip is not None and (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
    ):
        raise ValueError("Không cho phép truy cập địa chỉ mạng nội bộ.")


class SearchWebUseCase:
    def __init__(self, gateway: WebResearchGateway) -> None:
        self._gateway = gateway

    async def execute(self, query: str, max_results: int = 5) -> list[SearchResultDTO]:
        query = (query or "").strip()
        if not query:
            return []
        max_results = max(1, min(max_results, 10))
        return await self._gateway.search(query, max_results)


class FetchUrlUseCase:
    def __init__(self, gateway: WebResearchGateway) -> None:
        self._gateway = gateway

    async def execute(self, url: str) -> str:
        _ensure_safe_url(url)
        return await self._gateway.fetch_url(url)


class DeepCVEResearchUseCase:
    """Orchestrate multi-step CVE/advisory research for a security finding."""

    def __init__(self, gateway: DeepResearchGateway) -> None:
        self._gateway = gateway

    async def execute(self, query: str) -> CVEResearchResultDTO:
        query = (query or "").strip()
        if not query:
            return CVEResearchResultDTO(
                query="",
                summary="Truy vấn rỗng — không thể thực hiện nghiên cứu.",
            )
        return await self._gateway.research_cve(query)
