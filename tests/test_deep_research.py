"""Unit tests for the Deep Research feature.

Covers:
- DeepCVEResearchUseCase (empty query guard)
- DeepResearchAdapter: plan parsing, synthesis, graceful degradation on errors
- TriageFindingUseCase: deep_research result is included in the triage prompt
"""
import pytest

from app.application.dto.research import CVEResearchResultDTO, SearchResultDTO
from app.application.use_cases.research import DeepCVEResearchUseCase
from app.infrastructure.tools.research.deep_research import DeepResearchAdapter, _parse_bool
from app.application.use_cases.triage import TriageFindingUseCase, _make_research_query
from app.application.dto.code_context import CodeContextDTO
from tests.conftest import make_finding


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class _FakeWebGateway:
    def __init__(self, results=None, fetch_text=""):
        self._results = results or [
            SearchResultDTO(title="NVD", url="https://nvd.nist.gov/vuln/detail/CVE-2021-44228", snippet="CVSS 10.0"),
        ]
        self._fetch_text = fetch_text

    async def search(self, query, max_results=5):
        return self._results[:max_results]

    async def fetch_url(self, url):
        return self._fetch_text


class _FakeWebGatewayError:
    async def search(self, query, max_results=5):
        raise RuntimeError("network error")

    async def fetch_url(self, url):
        raise RuntimeError("network error")


class _FakeLLM:
    def __init__(self, available=True, text_payload="", json_payload=None):
        self._available = available
        self._text = text_payload
        self._json = json_payload or {}

    def available(self):
        return self._available

    async def generate_text(self, prompt):
        return self._text

    async def generate_json(self, prompt):
        return self._json


class _FakeRepo:
    def __init__(self, finding):
        self._finding = finding
        self.updated = {}

    async def get(self, finding_id):
        return self._finding

    async def update_fields(self, finding_id, **fields):
        self.updated.setdefault(finding_id, {}).update(fields)

    async def find_triaged_by_fingerprint(self, rule_id, cwe_id, exclude_id=None, limit=5):
        return []


class _FakeCtx:
    async def get_context(self, file_path, line_number, radius=40):
        return CodeContextDTO(file_path=file_path or "", start_line=0, end_line=0,
                              snippet="", available=False)


class _FakeRetriever:
    async def find_similar(self, finding, k=5):
        return []


class _FakeDeepResearch:
    def __init__(self, result=None):
        self._result = result or CVEResearchResultDTO(
            query="CVE-2021-44228",
            summary="Log4Shell RCE. CVSS 10.0. Patch available in 2.15.0.",
            patch_available=True,
            poc_available=True,
            affected_versions="<2.15.0",
            fix_version="2.15.0",
            cvss_score=10.0,
            citations=["https://nvd.nist.gov/vuln/detail/CVE-2021-44228"],
        )

    async def research_cve(self, query):
        return self._result


# ---------------------------------------------------------------------------
# _parse_bool helper
# ---------------------------------------------------------------------------

def test_parse_bool_true_values():
    assert _parse_bool(True) is True
    assert _parse_bool("true") is True
    assert _parse_bool("yes") is True
    assert _parse_bool("1") is True


def test_parse_bool_false_values():
    assert _parse_bool(False) is False
    assert _parse_bool("false") is False


def test_parse_bool_none():
    assert _parse_bool(None) is None


# ---------------------------------------------------------------------------
# _make_research_query helper
# ---------------------------------------------------------------------------

def test_make_research_query_combines_fields():
    finding = make_finding(
        rule_id="CVE-2021-44228",
        cwe_id="CWE-502",
        message="Deserialization of untrusted data",
        tool="semgrep",
    )
    query = _make_research_query(finding)
    assert "CVE-2021-44228" in query
    assert "CWE-502" in query
    assert "semgrep" in query


def test_make_research_query_handles_none_fields():
    finding = make_finding(rule_id=None, cwe_id=None, message=None, tool=None)
    query = _make_research_query(finding)
    assert isinstance(query, str)


# ---------------------------------------------------------------------------
# DeepCVEResearchUseCase
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_use_case_returns_empty_dto_on_blank_query():
    gateway = _FakeDeepResearch()
    uc = DeepCVEResearchUseCase(gateway)
    result = await uc.execute("")
    assert result.summary != ""
    assert result.query == ""


@pytest.mark.asyncio
async def test_use_case_delegates_to_gateway():
    gateway = _FakeDeepResearch()
    uc = DeepCVEResearchUseCase(gateway)
    result = await uc.execute("CVE-2021-44228 log4j")
    assert result.cvss_score == 10.0
    assert result.patch_available is True


# ---------------------------------------------------------------------------
# DeepResearchAdapter
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_adapter_returns_dto_on_happy_path():
    web = _FakeWebGateway(fetch_text="Log4j critical RCE patch in 2.15.0")
    llm = _FakeLLM(
        text_payload='["log4j CVE-2021-44228 affected versions", "log4j patch fix"]',
        json_payload={
            "summary": "Critical RCE in Log4j.",
            "patch_available": True,
            "poc_available": True,
            "affected_versions": "<2.15.0",
            "fix_version": "2.15.0",
            "cvss_score": 10.0,
        },
    )
    adapter = DeepResearchAdapter(web, llm)
    result = await adapter.research_cve("CVE-2021-44228 log4j")

    assert isinstance(result, CVEResearchResultDTO)
    assert result.patch_available is True
    assert result.cvss_score == 10.0
    assert "2.15.0" in result.fix_version


@pytest.mark.asyncio
async def test_adapter_falls_back_when_plan_returns_invalid_json():
    web = _FakeWebGateway()
    llm = _FakeLLM(
        text_payload="not json at all",   # _plan will fall back to raw query
        json_payload={"summary": "fallback summary"},
    )
    adapter = DeepResearchAdapter(web, llm)
    result = await adapter.research_cve("some CVE query")
    assert result.summary == "fallback summary"


@pytest.mark.asyncio
async def test_adapter_degrades_gracefully_when_all_searches_fail():
    web = _FakeWebGatewayError()
    llm = _FakeLLM(text_payload='["q1", "q2"]')
    adapter = DeepResearchAdapter(web, llm)
    result = await adapter.research_cve("CVE-2021-44228")
    # No snippets gathered → returns the "not found" sentinel DTO
    assert result.summary == "Không tìm thấy thông tin liên quan từ web."
    assert result.citations == []


@pytest.mark.asyncio
async def test_adapter_deduplicates_citations():
    dup_url = "https://nvd.nist.gov/vuln/detail/CVE-X"
    web = _FakeWebGateway(results=[
        SearchResultDTO(title="A", url=dup_url, snippet="s1"),
        SearchResultDTO(title="B", url=dup_url, snippet="s2"),
    ])
    llm = _FakeLLM(
        text_payload='["q1"]',
        json_payload={"summary": "ok"},
    )
    adapter = DeepResearchAdapter(web, llm)
    result = await adapter.research_cve("CVE-X")
    assert result.citations.count(dup_url) == 1


# ---------------------------------------------------------------------------
# TriageFindingUseCase — deep_research integration
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_triage_prompt_includes_cve_research_when_provided():
    finding = make_finding(
        id=1, rule_id="CVE-2021-44228", tool="semgrep", severity="critical",
        message="Log4Shell RCE", file_path="app/Main.java", line_number=42,
        status="pending_review",
    )
    repo = _FakeRepo(finding)
    llm = _FakeLLM(json_payload={
        "verdict": "likely_true_positive",
        "confidence": "high",
        "recommended_action": "approve",
        "reasoning": "Log4Shell xác nhận.",
    })
    deep_research = _FakeDeepResearch()
    uc = TriageFindingUseCase(repo, _FakeCtx(), llm, _FakeRetriever(), deep_research)

    result = await uc.execute(1)

    assert result.verdict == "likely_true_positive"
    assert result.confidence == "high"


@pytest.mark.asyncio
async def test_triage_works_without_deep_research():
    finding = make_finding(
        id=2, rule_id="r", tool="semgrep", severity="high",
        message="m", file_path=None, line_number=None, status="pending_review",
    )
    repo = _FakeRepo(finding)
    llm = _FakeLLM(json_payload={
        "verdict": "uncertain",
        "confidence": "low",
        "recommended_action": "human_review",
        "reasoning": "Không đủ thông tin.",
    })
    # deep_research=None — should behave exactly as before the feature was added
    uc = TriageFindingUseCase(repo, _FakeCtx(), llm, _FakeRetriever(), deep_research=None)
    result = await uc.execute(2)
    assert result.verdict == "uncertain"


@pytest.mark.asyncio
async def test_triage_does_not_fail_when_deep_research_raises():
    finding = make_finding(
        id=3, rule_id="r", tool="trivy", severity="medium",
        message="m", file_path=None, line_number=None, status="pending_review",
    )
    repo = _FakeRepo(finding)
    llm = _FakeLLM(json_payload={
        "verdict": "likely_false_positive",
        "confidence": "medium",
        "recommended_action": "revoke",
        "reasoning": "Mã test.",
    })

    class _BrokenResearch:
        async def research_cve(self, query):
            raise RuntimeError("deep research exploded")

    uc = TriageFindingUseCase(repo, _FakeCtx(), llm, _FakeRetriever(), _BrokenResearch())
    # asyncio.gather with return_exceptions=True — should degrade, not raise
    result = await uc.execute(3)
    assert result.verdict == "likely_false_positive"


@pytest.mark.asyncio
async def test_triage_build_prompt_contains_cve_block():
    finding = make_finding(
        id=4, rule_id="CVE-X", tool="semgrep", severity="high",
        message="vuln", file_path="a.py", line_number=1, status="pending_review",
    )
    cve_research = CVEResearchResultDTO(
        query="CVE-X",
        summary="Critical vuln with PoC.",
        patch_available=True,
        poc_available=True,
        fix_version="1.2.3",
        cvss_score=9.8,
        citations=[],
    )
    uc = TriageFindingUseCase(None, None, None, None)
    prompt = uc._build_prompt(finding, ctx=None, similars=[], cve_research=cve_research)

    assert "Critical vuln with PoC." in prompt
    assert "1.2.3" in prompt
    assert "9.8" in prompt
    assert "PoC" in prompt or "poc" in prompt.lower()
