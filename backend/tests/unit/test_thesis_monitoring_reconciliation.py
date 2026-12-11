from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.monitoring import reconciliation


@pytest.mark.asyncio
async def test_reconciliation_is_company_scoped_bounded_and_idempotent(monkeypatch):
    company_id, thesis_a, version_a, thesis_b, version_b, run_id = (uuid4() for _ in range(6))
    run = SimpleNamespace(id=run_id)
    rows = [(thesis_a, version_a), (thesis_b, version_b)]

    class FakeResult:
        def all(self):
            return rows

    class FakeSession:
        async def scalar(self, statement):
            return run

        async def execute(self, statement):
            return FakeResult()

    calls = []

    async def enqueue(session, **kwargs):
        calls.append(kwargs)
        return uuid4() if len(calls) == 1 else None

    monkeypatch.setattr(reconciliation, "enqueue_monitoring_job", enqueue)
    result = await reconciliation.reconcile_company_monitoring_jobs(
        FakeSession(), company_id=company_id, limit=2,
    )

    assert result == {
        "company_id": str(company_id),
        "metric_run_id": str(run_id),
        "theses_scanned": 2,
        "jobs_enqueued": 1,
        "next_after_thesis_id": str(thesis_b),
    }
    assert [call["thesis_id"] for call in calls] == [thesis_a, thesis_b]
    assert all(call["company_id"] == company_id for call in calls)
    assert all(call["metric_run_id"] == run_id for call in calls)
    assert [call["idempotency_key"] for call in calls] == [
        f"metric-run:{run_id}:version:{version_a}",
        f"metric-run:{run_id}:version:{version_b}",
    ]


@pytest.mark.asyncio
async def test_reconciliation_rejects_unbounded_limits():
    with pytest.raises(ValueError, match="between 1 and 500"):
        await reconciliation.reconcile_company_monitoring_jobs(
            SimpleNamespace(), company_id=uuid4(), limit=501,
        )
