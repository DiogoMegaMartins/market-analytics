from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database.base import Base, UUIDPrimaryKeyMixin


class ThesisNotificationOutbox(UUIDPrimaryKeyMixin, Base):
    """Durable, idempotent delivery intent for one in-app alert recipient."""

    __tablename__ = "thesis_notification_outbox"
    __table_args__ = (
        sa.UniqueConstraint("alert_id", "recipient_user_id", name="uq_thesis_notification_outbox_recipient"),
        sa.CheckConstraint("status IN ('PENDING','PROCESSING','RETRY','SENT','FAILED')", name="status"),
        sa.CheckConstraint("attempts >= 0 AND max_attempts > 0 AND attempts <= max_attempts", name="attempts"),
        sa.CheckConstraint(
            "status <> 'PROCESSING' OR (locked_by IS NOT NULL AND locked_at IS NOT NULL AND lease_expires_at IS NOT NULL)",
            name="lease",
        ),
        sa.CheckConstraint("status <> 'SENT' OR sent_at IS NOT NULL", name="sent"),
        sa.Index("ix_thesis_notification_outbox_queue", "status", "available_at", "created_at"),
        sa.Index("ix_thesis_notification_outbox_tenant", "company_id", "created_at"),
        sa.Index(
            "ix_thesis_notification_outbox_expired_lease", "lease_expires_at",
            postgresql_where=sa.text("status = 'PROCESSING'"),
        ),
    )

    company_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False)
    thesis_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), sa.ForeignKey("investment_theses.id", ondelete="RESTRICT"), nullable=False)
    alert_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), sa.ForeignKey("investment_thesis_alerts.id", ondelete="RESTRICT"), nullable=False)
    recipient_user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="PENDING", server_default="PENDING")
    attempts: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=8, server_default="8")
    available_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    locked_by: Mapped[str | None] = mapped_column(sa.String(120))
    locked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(sa.String(160))
    sent_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
