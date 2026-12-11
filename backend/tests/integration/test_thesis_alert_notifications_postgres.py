"""PostgreSQL schema contract for per-recipient thesis alert notifications."""
import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


@pytest.mark.asyncio
async def test_thesis_alert_notification_schema_is_migrated_and_idempotent() -> None:
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    try:
        async with engine.connect() as connection:
            revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
            columns = set(await connection.scalars(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'thesis_alert_notifications'"
            )))
            indexes = set(await connection.scalars(text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"
            )))
            constraints = set(await connection.scalars(text(
                "SELECT conname FROM pg_constraint "
                "WHERE conrelid = to_regclass('thesis_alert_notifications')"
            )))
        assert revision == "0028_thesis_alert_notifications"
        assert {
            "company_id", "thesis_id", "alert_id", "recipient_user_id",
            "status", "created_at", "delivered_at", "read_at", "last_error",
        }.issubset(columns)
        assert "ix_thesis_alert_notifications_inbox" in indexes
        assert {
            "uq_thesis_alert_notification_recipient",
            "ck_thesis_alert_notifications_status",
        }.issubset(constraints)
    finally:
        await engine.dispose()
