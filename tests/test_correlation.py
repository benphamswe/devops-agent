"""Unit tests for the cross-finding correlation pure helpers + grouping flow."""
import pytest

from app.application.use_cases.correlation import (
    CorrelateFindingsUseCase,
    correlation_key,
    rule_family,
    severity_rank,
    top_dir,
)
from tests.conftest import make_finding


def test_rule_family():
    assert rule_family("python.lang.security.audit.dangerous-call") == "python.lang.security"
    assert rule_family("B105") == "B105"
    assert rule_family("") == ""


def test_top_dir():
    assert top_dir("be/src/app.py") == "be"
    assert top_dir("app.py") == ""          # single segment -> no directory
    assert top_dir("fe\\src\\index.ts") == "fe"  # backslashes normalized
    assert top_dir(None) == ""


def test_severity_rank_order():
    assert severity_rank("critical") > severity_rank("high") > severity_rank("medium")
    assert severity_rank("medium") > severity_rank("low") > severity_rank("info")
    assert severity_rank(None) == 0


def test_correlation_key_is_deterministic():
    f = make_finding(rule_id="a.b.c", cwe_id="CWE-89", file_path="be/dao/user.py")
    assert correlation_key(f) == correlation_key(f)
    assert len(correlation_key(f)) == 16


def test_same_cwe_same_module_share_group():
    a = make_finding(rule_id="a.b.c", cwe_id="CWE-89", file_path="be/dao/user.py")
    b = make_finding(rule_id="a.b.c", cwe_id="CWE-89", file_path="be/dao/order.py")
    assert correlation_key(a) == correlation_key(b)


def test_fallback_to_rule_id_without_cwe_or_path():
    a = make_finding(rule_id="some-rule", cwe_id=None, file_path=None)
    b = make_finding(rule_id="other-rule", cwe_id=None, file_path=None)
    assert correlation_key(a) != correlation_key(b)


# --- use-case flow (async, fake ports) ---------------------------------------


class _FakeRepo:
    def __init__(self, findings):
        self._findings = findings
        self.updated = {}

    async def list(self, severity=None, status=None, limit=200):
        return self._findings

    async def update_fields(self, finding_id, **fields):
        self.updated.setdefault(finding_id, {}).update(fields)


class _FakeLLM:
    def available(self):
        return False

    async def generate_text(self, prompt):
        return ""


@pytest.mark.asyncio
async def test_correlate_returns_only_multimember_groups_and_persists():
    findings = [
        make_finding(id=1, rule_id="a.b.c", cwe_id="CWE-89", file_path="be/dao/user.py", severity="high", message="sqli a"),
        make_finding(id=2, rule_id="a.b.c", cwe_id="CWE-89", file_path="be/dao/order.py", severity="critical", message="sqli b"),
        make_finding(id=3, rule_id="z.y.x", cwe_id="CWE-79", file_path="fe/views/p.tsx", severity="low", message="xss lone"),
    ]
    repo = _FakeRepo(findings)
    uc = CorrelateFindingsUseCase(repo, _FakeLLM())

    groups = await uc.execute()

    # Findings 1+2 share a group; finding 3 is a singleton and is excluded.
    assert len(groups) == 1
    g = groups[0]
    assert sorted(g.finding_ids) == [1, 2]
    assert g.count == 2
    assert g.max_severity == "critical"   # highest-severity member wins
    # correlation_group persisted for every scanned finding (incl. the singleton).
    assert set(repo.updated.keys()) == {1, 2, 3}
