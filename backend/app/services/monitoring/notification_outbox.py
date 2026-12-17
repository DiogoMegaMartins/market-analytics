"""Durable delivery worker for in-app thesis alert notifications."""
from __future__ import annotations

import logging
import random
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from app.models.auth import CompanyMembership, User
from app.models.thesis import InvestmentThesis
from app.models.thesis_alert import InvestmentThesisAlert
from app.models.thesis_notification_outbox import ThesisNotificationOutbox
from app.models.thesis_notifications import ThesisAlertNotification
from app.platform.database.session import get_session_factory

logger = logging.getLogger("app.monitoring.notification_outbox")

OUTBOX_LEASE_SECONDS = 120
OUTBOX_MAX_ATTEMPTS = 8


async def claim_next_notification(session, *, worker_id: str, lease_seconds: int = OUTBOX_LEASE_SECONDS):
    if not worker_id or len(worker_id) > 120 or lease_seconds < 1:
        raise ValueError("invalid notification worker lease")
    now = func.now()
    await session.execute(
        update(ThesisNotificationOutbox)
        .where(
            ThesisNotificationOutbox.status == "PROCESSING",
            ThesisNotificationOutbox.lease_expires_at <= now,
            ThesisNotificationOutbox.attempts >= ThesisNotificationOutbox.max_attempts,
        )
        .values(status="FAILED", locked_by=None, locked_at=None, lease_expires_at=None,
                last_error="lease_expired_attempts_exhausted", updated_at=now)
    )
    eligible = or_(
        and_(ThesisNotificationOutbox.status.in_(("PENDING", "RETRY")),
             ThesisNotificationOutbox.available_at <= now,
             ThesisNotificationOutbox.attempts < ThesisNotificationOutbox.max_attempts),
        and_(ThesisNotificationOutbox.status == "PROCESSING",
             ThesisNotificationOutbox.lease_expires_at <= now,
             ThesisNotificationOutbox.attempts < ThesisNotificationOutbox.max_attempts),
    )
    item = await session.scalar(
        select(ThesisNotificationOutbox).where(eligible)
        .order_by(ThesisNotificationOutbox.available_at, ThesisNotificationOutbox.created_at)
        .limit(1).with_for_update(skip_locked=True)
    )
    if item is None:
        return None
    item.status = "PROCESSING"
    item.attempts += 1
    item.locked_by = worker_id
    item.locked_at = now
    item.lease_expires_at = func.now() + func.make_interval(0, 0, 0, 0, 0, 0, lease_seconds)
    item.updated_at = now
    await session.flush()
    return item.id


async def deliver_claimed_notification(session, *, outbox_id: UUID, worker_id: str) -> bool:
    item = await session.scalar(
        select(ThesisNotificationOutbox).where(
            ThesisNotificationOutbox.id == outbox_id,
            ThesisNotificationOutbox.status == "PROCESSING",
            ThesisNotificationOutbox.locked_by == worker_id,
            ThesisNotificationOutbox.lease_expires_at > func.now(),
        ).with_for_update()
    )
    if item is None:
        return False

    recipient_allowed = await session.scalar(
        select(CompanyMembership.id)
        .join(User, User.id == CompanyMembership.user_id)
        .join(InvestmentThesis, InvestmentThesis.id == item.thesis_id)
        .join(InvestmentThesisAlert, InvestmentThesisAlert.id == item.alert_id)
        .where(
            CompanyMembership.company_id == item.company_id,
            CompanyMembership.user_id == item.recipient_user_id,
            User.is_active.is_(True),
            InvestmentThesis.id == item.thesis_id,
            InvestmentThesis.company_id == item.company_id,
            InvestmentThesisAlert.thesis_id == item.thesis_id,
            or_(
                InvestmentThesis.owner_user_id == item.recipient_user_id,
                CompanyMembership.role == "ADMIN",
            ),
        )
    )
    if recipient_allowed is None:
        item.status = "FAILED"
        item.last_error = "recipient_not_authorized"
        item.locked_by = item.locked_at = item.lease_expires_at = None
        item.updated_at = func.now()
        await session.flush()
        return True

    now = func.now()
    await session.execute(
        insert(ThesisAlertNotification).values(
            company_id=item.company_id, thesis_id=item.thesis_id, alert_id=item.alert_id,
            recipient_user_id=item.recipient_user_id, status="SENT",
            created_at=now, delivered_at=now,
        ).on_conflict_do_nothing(constraint="uq_thesis_alert_notification_recipient")
    )
    item.status = "SENT"
    item.sent_at = now
    item.last_error = None
    item.locked_by = item.locked_at = item.lease_expires_at = None
    item.updated_at = now
    await session.flush()
    return True


async def fail_claimed_notification(session, *, outbox_id: UUID, worker_id: str, error_code: str) -> bool:
    item = await session.scalar(
        select(ThesisNotificationOutbox).where(
            ThesisNotificationOutbox.id == outbox_id,
            ThesisNotificationOutbox.status == "PROCESSING",
            ThesisNotificationOutbox.locked_by == worker_id,
            ThesisNotificationOutbox.lease_expires_at > func.now(),
        ).with_for_update()
    )
    if item is None:
        return False
    safe_code = error_code.strip().lower()
    if not safe_code or len(safe_code) > 160 or not all(c.isalnum() or c in "._-" for c in safe_code):
        safe_code = "delivery_error"
    terminal = item.attempts >= item.max_attempts
    delay = min(5 * (2 ** min(item.attempts - 1, 30)), 900)
    delay = int(delay * random.uniform(0.75, 1.25))
    item.status = "FAILED" if terminal else "RETRY"
    item.available_at = func.now() + func.make_interval(0, 0, 0, 0, 0, 0, delay)
    item.last_error = safe_code
    item.locked_by = item.locked_at = item.lease_expires_at = None
    item.updated_at = func.now()
    await session.flush()
    return True


async def process_one_notification(*, worker_id: str) -> bool:
    factory = get_session_factory()
    async with factory() as session, session.begin():
        outbox_id = await claim_next_notification(session, worker_id=worker_id)
    if outbox_id is None:
        return False
    try:
        async with factory() as session, session.begin():
            await deliver_claimed_notification(session, outbox_id=outbox_id, worker_id=worker_id)
    except Exception as exc:  # noqa: BLE001 - retryable delivery failures must be recorded
        try:
            async with factory() as session, session.begin():
                await fail_claimed_notification(
                    session, outbox_id=outbox_id, worker_id=worker_id,
                    error_code=type(exc).__name__,
                )
        except Exception:
            # If the database is unavailable, the PROCESSING lease is the
            # recovery mechanism; do not terminate the whole worker process.
            logger.exception("Could not record notification delivery failure (outbox_id=%s)", outbox_id)
    return True
