from argparse import Namespace
from uuid import uuid4

import pytest

from app.services.monitoring import reconcile


class _SessionContext:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    def begin(self):
        return self


class _Factory:
    def __call__(self):
        return _SessionContext()


def test_reconcile_cli_parses_bounded_all_pages_options():
    company_id = uuid4()
    args = reconcile._parse_args([
        "--company-id", str(company_id),
        "--all-pages",
        "--limit", "250",
        "--max-batches", "12",
    ])

    assert args.company_id == company_id
    assert args.all_pages is True
    assert args.limit == 250
    assert args.max_batches == 12


@pytest.mark.parametrize(
    ("option", "value", "message"),
    [
        ("--limit", "0", "--limit must be between 1 and 500"),
        ("--limit", "501", "--limit must be between 1 and 500"),
        ("--max-batches", "0", "--max-batches must be between 1 and 1000"),
        ("--max-batches", "1001", "--max-batches must be between 1 and 1000"),
    ],
)
def test_reconcile_cli_rejects_unbounded_options(option, value, message):
    with pytest.raises(SystemExit):
        reconcile._parse_args([
            "--company-id", str(uuid4()), option, value,
        ])


@pytest.mark.asyncio
async def test_all_pages_pins_one_metric_run_and_commits_each_page(monkeypatch):
    company_id = uuid4()
    metric_run_id = uuid4()
    first_thesis_id = uuid4()
    calls = []

    async def fake_reconcile(session, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return {
                "company_id": str(company_id),
                "metric_run_id": str(metric_run_id),
                "theses_scanned": 2,
                "jobs_enqueued": 1,
                "next_after_thesis_id": str(first_thesis_id),
            }
        return {
            "company_id": str(company_id),
            "metric_run_id": str(metric_run_id),
            "theses_scanned": 1,
            "jobs_enqueued": 1,
            "next_after_thesis_id": None,
        }

    monkeypatch.setattr(reconcile, "get_session_factory", lambda: _Factory())
    monkeypatch.setattr(reconcile, "reconcile_company_monitoring_jobs", fake_reconcile)
    args = Namespace(
        company_id=company_id,
        metric_run_id=None,
        after_thesis_id=None,
        limit=2,
        all_pages=True,
        max_batches=10,
    )

    result = await reconcile._execute(args)

    assert result == {
        "company_id": str(company_id),
        "metric_run_id": str(metric_run_id),
        "batches": 2,
        "theses_scanned": 3,
        "jobs_enqueued": 2,
        "next_after_thesis_id": None,
        "complete": True,
    }
    assert calls[0]["metric_run_id"] is None
    assert calls[1]["metric_run_id"] == metric_run_id
    assert calls[0]["after_thesis_id"] is None
    assert calls[1]["after_thesis_id"] == first_thesis_id
    assert all(call["company_id"] == company_id for call in calls)


@pytest.mark.asyncio
async def test_all_pages_reports_cursor_when_batch_cap_is_reached(monkeypatch):
    company_id, metric_run_id, cursor = uuid4(), uuid4(), uuid4()

    async def fake_reconcile(_session, **kwargs):
        return {
            "company_id": str(company_id),
            "metric_run_id": str(metric_run_id),
            "theses_scanned": 2,
            "jobs_enqueued": 2,
            "next_after_thesis_id": str(cursor),
        }

    monkeypatch.setattr(reconcile, "get_session_factory", lambda: _Factory())
    monkeypatch.setattr(reconcile, "reconcile_company_monitoring_jobs", fake_reconcile)
    args = Namespace(
        company_id=company_id,
        metric_run_id=metric_run_id,
        after_thesis_id=None,
        limit=2,
        all_pages=True,
        max_batches=1,
    )

    result = await reconcile._execute(args)

    assert result["complete"] is False
    assert result["next_after_thesis_id"] == str(cursor)
    assert result["batches"] == 1
