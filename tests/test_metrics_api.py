"""Unit tests for GET /metrics endpoint."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient


class _FakeRow:
    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)


def _make_fake_db(total=20, sev_rows=None, status_rows=None, verdict_rows=None):
    """Build a fake AsyncSession that returns preset aggregate data."""
    sev_rows = sev_rows or [
        _FakeRow(severity="critical", n=4),
        _FakeRow(severity="high", n=8),
        _FakeRow(severity="medium", n=6),
        _FakeRow(severity="low", n=2),
    ]
    status_rows = status_rows or [
        _FakeRow(status="pending_review", n=3),
        _FakeRow(status="ai_analyzed", n=10),
        _FakeRow(status="approved", n=6),
        _FakeRow(status="revoked", n=1),
    ]
    verdict_rows = verdict_rows or [
        _FakeRow(verdict="likely_true_positive", n=12),
        _FakeRow(verdict="likely_false_positive", n=5),
        _FakeRow(verdict="uncertain", n=1),
        _FakeRow(verdict="untriaged", n=2),
    ]

    call_count = 0

    async def execute(query):
        nonlocal call_count
        call_count += 1
        result = MagicMock()
        if call_count == 1:
            # total count
            result.scalar_one.return_value = total
        elif call_count == 2:
            result.scalars.return_value = sev_rows
        elif call_count == 3:
            result.scalars.return_value = status_rows
        elif call_count == 4:
            result.scalars.return_value = verdict_rows

        # Handle both .scalar_one() and iteration patterns
        result.__iter__ = lambda self: iter(
            sev_rows if call_count == 2
            else status_rows if call_count == 3
            else verdict_rows
        )
        return result

    db = MagicMock()
    db.execute = execute
    return db


@pytest.fixture()
def client():
    from fastapi import FastAPI
    from app.interfaces.api.metrics import router
    from app.infrastructure.databases.engine import get_db

    test_app = FastAPI()
    test_app.include_router(router)

    fake_db = _FakeScalarDB()
    test_app.dependency_overrides[get_db] = lambda: fake_db

    with TestClient(test_app) as c:
        yield c


class _FakeScalarDB:
    """Fake AsyncSession returning fixed scalar and row results."""

    def __init__(self):
        self._call = 0

    async def execute(self, query):
        self._call += 1
        result = MagicMock()

        if self._call == 1:
            # total count
            result.scalar_one = MagicMock(return_value=20)
        elif self._call == 2:
            # by_severity
            result.__iter__ = MagicMock(return_value=iter([
                _FakeRow(severity="critical", n=4),
                _FakeRow(severity="high", n=8),
                _FakeRow(severity="medium", n=6),
                _FakeRow(severity="low", n=2),
            ]))
        elif self._call == 3:
            # by_status
            result.__iter__ = MagicMock(return_value=iter([
                _FakeRow(status="pending_review", n=3),
                _FakeRow(status="ai_analyzed", n=10),
                _FakeRow(status="approved", n=6),
                _FakeRow(status="revoked", n=1),
            ]))
        elif self._call == 4:
            # by_verdict
            result.__iter__ = MagicMock(return_value=iter([
                _FakeRow(verdict="likely_true_positive", n=12),
                _FakeRow(verdict="likely_false_positive", n=5),
                _FakeRow(verdict="uncertain", n=1),
                _FakeRow(verdict="untriaged", n=2),
            ]))

        return result

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


def test_metrics_returns_200(client):
    response = client.get("/metrics/")
    assert response.status_code == 200


def test_metrics_total(client):
    data = client.get("/metrics/").json()
    assert data["total"] == 20


def test_metrics_by_severity_keys(client):
    data = client.get("/metrics/").json()
    sev = data["by_severity"]
    assert "critical" in sev
    assert "high" in sev
    assert sev["critical"] == 4
    assert sev["high"] == 8


def test_metrics_by_status_keys(client):
    data = client.get("/metrics/").json()
    status = data["by_status"]
    assert "pending_review" in status
    assert "approved" in status


def test_metrics_by_verdict_keys(client):
    data = client.get("/metrics/").json()
    verdict = data["by_verdict"]
    assert "likely_true_positive" in verdict
    assert "likely_false_positive" in verdict
    assert "untriaged" in verdict


def test_metrics_triage_coverage_pct(client):
    # triaged = 20 - untriaged(2) = 18; coverage = 18/20*100 = 90.0
    data = client.get("/metrics/").json()
    assert data["triage_coverage_pct"] == 90.0


def test_metrics_fp_suppression_rate_pct(client):
    # fp = 5 out of 18 triaged = 27.8%
    data = client.get("/metrics/").json()
    assert data["fp_suppression_rate_pct"] == pytest.approx(27.8, abs=0.1)


def test_metrics_empty_db():
    from fastapi import FastAPI
    from app.interfaces.api.metrics import router
    from app.infrastructure.databases.engine import get_db

    class _EmptyDb:
        _call = 0

        async def execute(self, query):
            self._call += 1
            result = MagicMock()
            if self._call == 1:
                result.scalar_one = MagicMock(return_value=0)
            else:
                result.__iter__ = MagicMock(return_value=iter([]))
            return result

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_db] = lambda: _EmptyDb()

    with TestClient(test_app) as c:
        response = c.get("/metrics/")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert data["triage_coverage_pct"] == 0.0
        assert data["fp_suppression_rate_pct"] == 0.0


def test_metrics_response_schema(client):
    data = client.get("/metrics/").json()
    required = {
        "total", "by_severity", "by_status", "by_verdict",
        "triage_coverage_pct", "fp_suppression_rate_pct",
    }
    assert required.issubset(set(data.keys()))
