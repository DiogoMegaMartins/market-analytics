"""Real PostgreSQL behavior tests for thesis monitoring queue concurrency and recovery.

These tests run only against the disposable TEST_DATABASE_URL configured by CI.
"""
import asyncio
import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.services.monitoring.job_queue import (
    claim_next_monitoring_job,
    complete_monitoring_job,
    enqueue_monitoring_job,
    fail_monitoring_job,
)

DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


async def _seed_thesis(engine):
    company_id, user_id, thesis_id, version_id = (uuid4() for _ in range(4))
    async with engine.begin() as connection:
        await connection.execute(
            text("INSERT INTO companies (id, legal_name) VALUES (:id, 'Queue Test Co')"),
            {"id": company_id},
        )
        await connection.execute(
            text("INSERT INTO users (id, email, password_hash, display_name, created_at) "
                 "VALUES (:id, :email, 'test-hash', 'Queue Test', now())"),
            {"id": user_id, "email": f"{user_id}@queue-test.invalid"},
        )
        await connection.execute(
            text("INSERT INTO company_memberships (id, user_id, company_id, role, created_at) "
                 "VALUES (:id, :user, :company, 'OWNER', now())"),
            {"id": uuid4(), "user": user_id, "company": company_id},
        )
        await connection.execute(
            text("INSERT INTO investment_theses "
                 "(id, company_id, owner_user_id, title, status, current_version_number, created_at, updated_at) "
                 "VALUES (:id, :company, :user, 'Queue test thesis', 'ACTIVE', 1, now(), now())"),
            {"id": thesis_id, "company": company_id, "user": user_id},
        )
        await connection.execute(
            text("INSERT INTO investment_thesis_versions "
                 "(id, thesis_id, version_number, summary, rationale, assumptions, risks, "
                 "evidence_references, author_user_id, created_at) "
                 "VALUES (:id, :thesis, 1, 'Summary', 'Rationale', '[]'::jsonb, '[]'::jsonb, "
                 "'[]'::jsonb, :user, now())"),
            {"id": version_id, "thesis": thesis_id, "user": user_id},
        )
    return company_id, thesis_id, version_id, user_id


@pytest.mark.asyncio
async def test_concurrent_workers_never_claim_the_same_locked_job():
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        company_id, thesis_id, version_id, user_id = await _seed_thesis(engine)
        async with sessions() as session:
            async with session.begin():
                job_id = await enqueue_monitoring_job(
                    session, company_id=company_id, thesis_id=thesis_id,
                    version_id=version_id, requested_by_user_id=user_id,
                    idempotency_key="concurrent-claim",
                )
            assert job_id is not None

        async with sessions() as first, sessions() as second:
            first_tx = await first.begin()
            claimed = await claim_next_monitoring_job(first, worker_id="worker-a")
            assert claimed is not None and claimed.id == job_id

            async with second.begin():
                other_claim = await claim_next_monitoring_job(second, worker_id="worker-b")
                assert other_claim is None

            await first_tx.commit()
        async with sessions() as verify, verify.begin():
            assert await complete_monitoring_job(verify, job_id=job_id, worker_id="worker-a")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_expired_lease_is_reclaimed_and_old_worker_cannot_complete():
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        company_id, thesis_id, version_id, user_id = await _seed_thesis(engine)
        async with sessions() as session, session.begin():
            job_id = await enqueue_monitoring_job(
                session, company_id=company_id, thesis_id=thesis_id,
                version_id=version_id, requested_by_user_id=user_id,
                idempotency_key="lease-recovery",
            )

        async with sessions() as session, session.begin():
            first = await claim_next_monitoring_job(session, worker_id="worker-old")
            assert first is not None and first.id == job_id
        async with sessions() as session, session.begin():
            await session.execute(
                text("UPDATE thesis_monitoring_jobs SET lease_expires_at = now() - interval '1 second' "
                     "WHERE id = :id"), {"id": job_id}
            )
        async with sessions() as session, session.begin():
            reclaimed = await claim_next_monitoring_job(session, worker_id="worker-new")
            assert reclaimed is not None and reclaimed.id == job_id
            assert reclaimed.attempts == 2
        async with sessions() as session, session.begin():
            assert not await complete_monitoring_job(
                session, job_id=job_id, worker_id="worker-old"
            )
            assert await complete_monitoring_job(
                session, job_id=job_id, worker_id="worker-new"
            )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_idempotent_enqueue_and_retry_exhaustion_are_persisted():
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        company_id, thesis_id, version_id, user_id = await _seed_thesis(engine)
        async with sessions() as session, session.begin():
            first_id = await enqueue_monitoring_job(
                session, company_id=company_id, thesis_id=thesis_id,
                version_id=version_id, requested_by_user_id=user_id,
                idempotency_key="same-event", max_attempts=2,
            )
        async with sessions() as session, session.begin():
            duplicate_id = await enqueue_monitoring_job(
                session, company_id=company_id, thesis_id=thesis_id,
                version_id=version_id, requested_by_user_id=user_id,
                idempotency_key="same-event", max_attempts=2,
            )
        assert first_id is not None and duplicate_id is None

        async with sessions() as session, session.begin():
            claimed = await claim_next_monitoring_job(session, worker_id="retry-worker")
            assert claimed is not None and claimed.id == first_id
        async with sessions() as session, session.begin():
            assert await fail_monitoring_job(
                session, job_id=first_id, worker_id="retry-worker",
                error_code="temporary_failure", retry_base_seconds=0, retry_max_seconds=0,
            )
        async with sessions() as session, session.begin():
            claimed_again = await claim_next_monitoring_job(session, worker_id="retry-worker")
            assert claimed_again is not None and claimed_again.id == first_id
            assert claimed_again.attempts == 2
        async with sessions() as session, session.begin():
            assert await fail_monitoring_job(
                session, job_id=first_id, worker_id="retry-worker",
                error_code="temporary_failure", retry_base_seconds=0, retry_max_seconds=0,
            )
        async with sessions() as session:
            status = await session.scalar(
                text("SELECT status FROM thesis_monitoring_jobs WHERE id = :id"),
                {"id": first_id},
            )
            last_error = await session.scalar(
                text("SELECT last_error FROM thesis_monitoring_jobs WHERE id = :id"),
                {"id": first_id},
            )
        assert status == "DEAD"
        assert last_error == "temporary_failure"
    finally:
        await engine.dispose()
