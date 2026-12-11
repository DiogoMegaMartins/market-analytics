"""Opt-in real PostgreSQL checks for the current database contract.

Run only against a disposable database via TEST_DATABASE_URL after migrations.
"""
import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


@pytest.mark.asyncio
async def test_current_head_indexes_foreign_keys_and_monitoring_queue_exist() -> None:
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    try:
        async with engine.connect() as connection:
            revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
            indexes = set(await connection.scalars(text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"
            )))
            foreign_keys = await connection.scalar(text(
                "SELECT count(*) FROM information_schema.table_constraints "
                "WHERE constraint_type = 'FOREIGN KEY'"
            ))
            queue_columns = set(await connection.scalars(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'thesis_monitoring_jobs'"
            )))
        assert revision == "0026_thesis_monitoring_jobs"
        assert "ix_financial_facts_company_metric_filed_accession" in indexes
        assert "ix_normalized_facts_company_metric_available" in indexes
        assert "ix_thesis_monitoring_jobs_queue" in indexes
        assert "ix_thesis_monitoring_jobs_expired_lease" in indexes
        assert {"company_id", "thesis_id", "version_id", "idempotency_key",
                "status", "attempts", "available_at", "lease_expires_at"}.issubset(queue_columns)
        assert foreign_keys and foreign_keys > 0
    finally:
        await engine.dispose()
