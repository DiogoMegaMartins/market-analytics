"""PostgreSQL schema contract for per-recipient thesis alert notifications."""
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models.auth import CompanyMembership, User
from app.models.financial_data import FinancialMetricRun
from app.models.identity import Company
from app.models.thesis import InvestmentThesis, InvestmentThesisVersion
from app.models.thesis_alert import InvestmentThesisAlert
from app.models.thesis_notification_outbox import ThesisNotificationOutbox
from app.models.thesis_notifications import ThesisAlertNotification
from app.services.monitoring.notification_outbox import (
    claim_next_notification,
    deliver_claimed_notification,
    fail_claimed_notification,
)
from app.services.monitoring.notifications import create_in_app_alert_notifications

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
            outbox_columns = set(await connection.scalars(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'thesis_notification_outbox'"
            )))
            assert revision == "0030_sec_xbrl_filing_persistence"
            assert {
                "company_id", "thesis_id", "alert_id", "recipient_user_id",
                "status", "created_at", "delivered_at", "read_at", "last_error",
            }.issubset(columns)
            assert "ix_thesis_alert_notifications_inbox" in indexes
            assert {
                "company_id", "thesis_id", "alert_id", "recipient_user_id", "status",
                "attempts", "max_attempts", "available_at", "lease_expires_at",
                "last_error", "sent_at",
            }.issubset(outbox_columns)
            assert "ix_thesis_notification_outbox_queue" in indexes
            assert {
                "uq_thesis_alert_notification_recipient",
                "ck_thesis_alert_notifications_status",
            }.issubset(constraints)
    finally:
        await engine.dispose()



@pytest.mark.asyncio
async def test_in_app_receipts_are_idempotent_and_company_role_scoped() -> None:
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            session = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                now = datetime.now(UTC)
                company = Company(legal_name=f"Notification test {uuid4()}")
                other_company = Company(legal_name=f"Other notification test {uuid4()}")
                analyst = User(
                    email=f"analyst-{uuid4()}@example.test", password_hash="unused",
                    display_name="Analyst", created_at=now,
                )
                admin = User(
                    email=f"admin-{uuid4()}@example.test", password_hash="unused",
                    display_name="Admin", created_at=now,
                )
                reviewer = User(
                    email=f"reviewer-{uuid4()}@example.test", password_hash="unused",
                    display_name="Reviewer", created_at=now,
                )
                peer_analyst = User(
                    email=f"peer-{uuid4()}@example.test", password_hash="unused",
                    display_name="Peer analyst", created_at=now,
                )
                other_analyst = User(
                    email=f"other-{uuid4()}@example.test", password_hash="unused",
                    display_name="Other analyst", created_at=now,
                )
                inactive = User(
                    email=f"inactive-{uuid4()}@example.test", password_hash="unused",
                    display_name="Inactive analyst", is_active=False, created_at=now,
                )
                session.add_all([
                    company, other_company, analyst, admin, reviewer, peer_analyst,
                    other_analyst, inactive,
                ])
                await session.flush()
                session.add_all([
                    CompanyMembership(
                        user_id=analyst.id, company_id=company.id, role="ANALYST", created_at=now,
                    ),
                    CompanyMembership(
                        user_id=admin.id, company_id=company.id, role="ADMIN", created_at=now,
                    ),
                    CompanyMembership(
                        user_id=reviewer.id, company_id=company.id, role="REVIEWER", created_at=now,
                    ),
                    CompanyMembership(
                        user_id=peer_analyst.id, company_id=company.id, role="ANALYST", created_at=now,
                    ),
                    CompanyMembership(
                        user_id=inactive.id, company_id=company.id, role="ANALYST", created_at=now,
                    ),
                    CompanyMembership(
                        user_id=other_analyst.id, company_id=other_company.id, role="ANALYST", created_at=now,
                    ),
                ])
                thesis = InvestmentThesis(
                    company_id=company.id, owner_user_id=analyst.id, title="Test thesis",
                    status="ACTIVE", current_version_number=1, created_at=now, updated_at=now,
                )
                session.add(thesis)
                await session.flush()
                version = InvestmentThesisVersion(
                    thesis_id=thesis.id, version_number=1, summary="Summary", rationale="Rationale",
                    assumptions=[], risks=[], evidence_references=[], author_user_id=analyst.id,
                    created_at=now,
                )
                run = FinancialMetricRun(
                    company_id=company.id, fiscal_year=2025, resolution_policy="LATEST_AVAILABLE",
                    engine_version="test", status="COMPLETED", created_at=now,
                )
                session.add_all([version, run])
                await session.flush()
                alert = InvestmentThesisAlert(
                    thesis_id=thesis.id, version_id=version.id, assumption_id="revenue",
                    metric_run_id=run.id, alert_type="THRESHOLD_BREACH", status="PENDING",
                    summary="Test alert", details={}, created_at=now, updated_at=now,
                )
                session.add(alert)
                await session.flush()

                first = await create_in_app_alert_notifications(
                    session, company_id=company.id, thesis_id=thesis.id, alert_id=alert.id,
                )
                second = await create_in_app_alert_notifications(
                    session, company_id=company.id, thesis_id=thesis.id, alert_id=alert.id,
                )
                outbox_items = list((await session.scalars(select(ThesisNotificationOutbox).where(
                    ThesisNotificationOutbox.alert_id == alert.id,
                ))).all())
                assert first == 2
                assert second == 0
                assert {item.recipient_user_id for item in outbox_items} == {analyst.id, admin.id}
                assert all(item.status == "PENDING" for item in outbox_items)
                assert not list((await session.scalars(select(ThesisAlertNotification).where(
                    ThesisAlertNotification.alert_id == alert.id,
                ))).all())
                first_outbox_id = await claim_next_notification(session, worker_id="notification-test")
                assert first_outbox_id is not None
                assert await fail_claimed_notification(
                    session, outbox_id=first_outbox_id, worker_id="notification-test",
                    error_code="provider_unavailable",
                )
                retry_item = await session.scalar(select(ThesisNotificationOutbox).where(
                    ThesisNotificationOutbox.id == first_outbox_id,
                ))
                assert retry_item.status == "RETRY"
                assert retry_item.attempts == 1
                retry_item.available_at = datetime.now(UTC) - timedelta(seconds=1)
                retried_outbox_id = await claim_next_notification(session, worker_id="notification-test")
                assert retried_outbox_id == first_outbox_id
                assert await deliver_claimed_notification(
                    session, outbox_id=first_outbox_id, worker_id="notification-test",
                )
                second_outbox_id = await claim_next_notification(session, worker_id="notification-test")
                assert second_outbox_id is not None
                second_item = await session.scalar(select(ThesisNotificationOutbox).where(
                    ThesisNotificationOutbox.id == second_outbox_id,
                ))
                second_item.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
                recovered_id = await claim_next_notification(session, worker_id="notification-recovery")
                assert recovered_id == second_outbox_id
                assert second_item.attempts == 2
                assert await deliver_claimed_notification(
                    session, outbox_id=second_outbox_id, worker_id="notification-recovery",
                )
                receipts = list((await session.scalars(select(ThesisAlertNotification).where(
                    ThesisAlertNotification.alert_id == alert.id,
                ))).all())
                assert {receipt.recipient_user_id for receipt in receipts} == {analyst.id, admin.id}
                assert all(receipt.status == "SENT" and receipt.delivered_at is not None for receipt in receipts)
                sent_items = list((await session.scalars(select(ThesisNotificationOutbox).where(
                    ThesisNotificationOutbox.alert_id == alert.id,
                ))).all())
                assert all(item.status == "SENT" and item.sent_at is not None for item in sent_items)
                with pytest.raises(ValueError, match="does not belong"):
                    await create_in_app_alert_notifications(
                        session, company_id=other_company.id, thesis_id=thesis.id,
                        alert_id=alert.id,
                    )
            finally:
                await session.close()
                await transaction.rollback()
    finally:
        await engine.dispose()
