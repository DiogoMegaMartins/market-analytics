from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database.base import Base, UUIDPrimaryKeyMixin


class ThesisAlertNotification(UUIDPrimaryKeyMixin, Base):
    """Idempotent per-recipient in-app delivery receipt for a thesis alert."""

    __tablename__ = "thesis_alert_notifications"
    __table_args__ = (
        UniqueConstraint("alert_id", "recipient_user_id", name="uq_thesis_alert_notification_recipient"),
        CheckConstraint("status IN ('PENDING','SENT','FAILED')", name="status"),
        Index("ix_thesis_alert_notifications_inbox", "company_id", "recipient_user_id", "created_at"),
    )

    company_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False
    )
    thesis_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("investment_theses.id", ondelete="RESTRICT"), nullable=False
    )
    alert_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("investment_thesis_alerts.id", ondelete="RESTRICT"), nullable=False
    )
    recipient_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="PENDING")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(160))
