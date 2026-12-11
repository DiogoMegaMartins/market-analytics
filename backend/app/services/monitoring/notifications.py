"""Recipient-safe persistence for in-app thesis alert notifications."""
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import CompanyMembership, User
from app.models.thesis import InvestmentThesis
from app.models.thesis_alert import InvestmentThesisAlert
from app.models.thesis_notifications import ThesisAlertNotification


async def create_in_app_alert_notifications(
    session: AsyncSession, *, company_id: UUID, thesis_id: UUID, alert_id: UUID,
) -> int:
    """Persist one in-app receipt for the thesis owner and active company admins, idempotently.

    Call in the same transaction that inserts the source alert. In-app delivery
    is the durable inbox row itself; SENT means the row is queryable by its
    intended recipient, not that an external provider was contacted.
    """
    alert_matches_tenant = await session.scalar(
        select(InvestmentThesisAlert.id)
        .join(InvestmentThesis, InvestmentThesis.id == InvestmentThesisAlert.thesis_id)
        .where(
            InvestmentThesisAlert.id == alert_id,
            InvestmentThesisAlert.thesis_id == thesis_id,
            InvestmentThesis.id == thesis_id,
            InvestmentThesis.company_id == company_id,
        )
    )
    if alert_matches_tenant is None:
        raise ValueError("alert does not belong to the supplied company and thesis")

    recipients = list((await session.scalars(
        select(CompanyMembership.user_id)
        .join(User, User.id == CompanyMembership.user_id)
        .join(InvestmentThesis, InvestmentThesis.id == thesis_id)
        .where(
            CompanyMembership.company_id == company_id,
            User.is_active.is_(True),
            or_(
                CompanyMembership.user_id == InvestmentThesis.owner_user_id,
                CompanyMembership.role == "ADMIN",
            ),
        )
        .order_by(CompanyMembership.user_id)
    )).all())
    if not recipients:
        return 0
    now = datetime.now(UTC)
    created = 0
    for recipient_id in recipients:
        inserted = await session.scalar(
            insert(ThesisAlertNotification)
            .values(
                company_id=company_id,
                thesis_id=thesis_id,
                alert_id=alert_id,
                recipient_user_id=recipient_id,
                status="SENT",
                created_at=now,
                delivered_at=now,
            )
            .on_conflict_do_nothing(
                constraint="uq_thesis_alert_notification_recipient",
            )
            .returning(ThesisAlertNotification.id)
        )
        if inserted is not None:
            created += 1
    return created
