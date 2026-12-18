"""End-to-end PostgreSQL test for the standalone thesis monitoring worker."""
import asyncio
import json
import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.services.monitoring import notification_outbox, worker
from app.services.monitoring.job_queue import enqueue_monitoring_job
from app.services.monitoring.notification_outbox import process_one_notification
from app.services.monitoring.thesis_monitor import process_thesis_monitoring_job

DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


@pytest.mark.asyncio
async def test_worker_processes_job_and_writes_system_audit_events(monkeypatch):
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(worker, "get_session_factory", lambda: sessions)
    monkeypatch.setattr(notification_outbox, "get_session_factory", lambda: sessions)
    original_handler = worker.process_thesis_monitoring_job

    async def slow_handler(session, job_id):
        await asyncio.sleep(1.5)  # Exceeds the one-second lease; heartbeat must keep it alive.
        await original_handler(session, job_id)

    monkeypatch.setattr(worker, "process_thesis_monitoring_job", slow_handler)
    company_id, user_id, thesis_id, version_id = (uuid4() for _ in range(4))
    previous_run_id, current_run_id = uuid4(), uuid4()
    metric_id = "revenue_growth"

    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO companies (id, legal_name) VALUES (:id, 'Worker Test Co')"),
                {"id": company_id},
            )
            await connection.execute(
                text("INSERT INTO users (id, email, password_hash, display_name, created_at) "
                     "VALUES (:id, :email, 'test-hash', 'Worker Test', now())"),
                {"id": user_id, "email": f"{user_id}@worker-test.invalid"},
            )
            await connection.execute(
                text("INSERT INTO company_memberships (id, user_id, company_id, role, created_at) "
                     "VALUES (:id, :user, :company, 'ANALYST', now())"),
                {"id": uuid4(), "user": user_id, "company": company_id},
            )
            await connection.execute(
                text("INSERT INTO investment_theses "
                     "(id, company_id, owner_user_id, title, status, current_version_number, created_at, updated_at) "
                     "VALUES (:id, :company, :user, 'Worker thesis', 'ACTIVE', 1, now(), now())"),
                {"id": thesis_id, "company": company_id, "user": user_id},
            )
            await connection.execute(
                text("INSERT INTO investment_thesis_versions "
                     "(id, thesis_id, version_number, summary, rationale, assumptions, risks, "
                     "evidence_references, author_user_id, created_at) "
                     "VALUES (:id, :thesis, 1, 'Summary', 'Rationale', CAST(:assumptions AS jsonb), "
                     "'[]'::jsonb, '[]'::jsonb, :user, now())"),
                {"id": version_id, "thesis": thesis_id, "user": user_id,
                 "assumptions": json.dumps([{
                     "assumption_id": "growth", "description": "Revenue grows",
                     "metric_id": metric_id, "condition": "ABOVE",
                     "threshold": 100, "unit": "USD",
                 }])},
            )
            for run_id, year in ((previous_run_id, 2023), (current_run_id, 2024)):
                await connection.execute(
                    text("INSERT INTO financial_metric_runs "
                         "(id, company_id, fiscal_year, resolution_policy, as_known_at, "
                         "engine_version, status, created_at) "
                         "VALUES (:id, :company, :year, 'LATEST_AVAILABLE', NULL, 'test-v1', 'COMPLETED', now())"),
                    {"id": run_id, "company": company_id, "year": year},
                )
            for run_id, year, value in (
                (previous_run_id, 2023, 20), (current_run_id, 2024, 50),
            ):
                await connection.execute(
                    text("INSERT INTO financial_metric_results "
                         "(id, run_id, company_id, fiscal_year, metric_id, value, unit, status, reason) "
                         "VALUES (:id, :run, :company, :year, :metric, :value, 'USD', 'CALCULATED', NULL)"),
                    {"id": uuid4(), "run": run_id, "company": company_id,
                     "year": year, "metric": metric_id, "value": value},
                )

        async with sessions() as session, session.begin():
            job_id = await enqueue_monitoring_job(
                session, company_id=company_id, thesis_id=thesis_id,
                version_id=version_id, metric_run_id=current_run_id,
                requested_by_user_id=user_id, idempotency_key="worker-e2e",
            )
        assert job_id is not None
        assert await worker.process_one_job(worker_id="worker-e2e", lease_seconds=1)
        assert await process_one_notification(worker_id="worker-e2e")

        # Replaying the same detection is safe: the database uniqueness key
        # and INSERT .. ON CONFLICT prevent a duplicate alert or initial event.
        async with sessions() as session, session.begin():
            replay_result = await process_thesis_monitoring_job(session, job_id)
        assert replay_result["created_alerts"] == 0
        assert replay_result["notifications_queued"] == 0

        async with sessions() as session:
            job_status = await session.scalar(text(
                "SELECT status FROM thesis_monitoring_jobs WHERE id = :id"
            ), {"id": job_id})
            alert_count = await session.scalar(text(
                "SELECT count(*) FROM investment_thesis_alerts WHERE thesis_id = :id"
            ), {"id": thesis_id})
            notification_rows = list((await session.execute(text(
                "SELECT recipient_user_id, status, delivered_at FROM thesis_alert_notifications "
                "WHERE thesis_id = :id"
            ), {"id": thesis_id})).all())
            alert_actor = await session.scalar(text(
                "SELECT actor_user_id FROM investment_thesis_alert_events "
                "WHERE alert_id IN (SELECT id FROM investment_thesis_alerts WHERE thesis_id = :id)"
            ), {"id": thesis_id})
            thesis_actor = await session.scalar(text(
                "SELECT actor_user_id FROM investment_thesis_events WHERE thesis_id = :id "
                "AND event_type = 'DETERMINISTIC_MONITORING'"
            ), {"id": thesis_id})
        assert job_status == "COMPLETED"
        assert alert_count == 1
        assert len(notification_rows) == 1
        assert notification_rows[0].recipient_user_id == user_id
        assert notification_rows[0].status == "SENT"
        assert notification_rows[0].delivered_at is not None
        assert alert_actor is None
        assert thesis_actor is None

        # A newer run with no calculated metrics must not generate a threshold
        # alert, material-change alert, or notification.
        uncalculated_run_id = uuid4()
        async with engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO financial_metric_runs "
                     "(id, company_id, fiscal_year, resolution_policy, as_known_at, "
                     "engine_version, status, created_at) "
                     "VALUES (:id, :company, 2025, 'LATEST_AVAILABLE', NULL, 'test-v1', 'COMPLETED', now())"),
                {"id": uncalculated_run_id, "company": company_id},
            )
            await connection.execute(
                text("INSERT INTO financial_metric_results "
                     "(id, run_id, company_id, fiscal_year, metric_id, value, unit, status, reason) "
                     "VALUES (:id, :run, :company, 2025, :metric, NULL, 'USD', 'NOT_CALCULATED', 'missing source')"),
                {"id": uuid4(), "run": uncalculated_run_id, "company": company_id, "metric": metric_id},
            )
        async with sessions() as session, session.begin():
            uncalculated_job_id = await enqueue_monitoring_job(
                session, company_id=company_id, thesis_id=thesis_id,
                version_id=version_id, metric_run_id=uncalculated_run_id,
                requested_by_user_id=user_id, idempotency_key="worker-uncalculated-metrics",
            )
        assert uncalculated_job_id is not None
        assert await worker.process_one_job(worker_id="worker-uncalculated", lease_seconds=1)
        assert not await process_one_notification(worker_id="worker-uncalculated")
        async with sessions() as session:
            assert await session.scalar(text(
                "SELECT count(*) FROM investment_thesis_alerts WHERE thesis_id = :id"
            ), {"id": thesis_id}) == 1
            assert await session.scalar(text(
                "SELECT count(*) FROM thesis_notification_outbox WHERE thesis_id = :id"
            ), {"id": thesis_id}) == 1
            assert await session.scalar(text(
                "SELECT status FROM thesis_monitoring_jobs WHERE id = :id"
            ), {"id": uncalculated_job_id}) == "COMPLETED"
    finally:
        await engine.dispose()
