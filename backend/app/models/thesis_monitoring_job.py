from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database.base import Base, UUIDPrimaryKeyMixin


class ThesisMonitoringJob(UUIDPrimaryKeyMixin, Base):
    """Durable, tenant-scoped work item for deterministic thesis monitoring."""

    __tablename__ = "thesis_monitoring_jobs"
    __table_args__ = (
        sa.UniqueConstraint("company_id", "thesis_id", "idempotency_key", name="uq_thesis_monitoring_jobs_thesis_idempotency"),
        sa.CheckConstraint("job_type IN ('THESIS_MONITOR')", name="type"),
        sa.CheckConstraint(
            "status IN ('PENDING','PROCESSING','RETRY','COMPLETED','DEAD')",
            name="status",
        ),
        sa.CheckConstraint("attempts >= 0 AND max_attempts > 0 AND attempts <= max_attempts",
                        name="attempts"),
        sa.CheckConstraint(
            "status <> 'PROCESSING' OR "
            "(locked_by IS NOT NULL AND locked_at IS NOT NULL AND lease_expires_at IS NOT NULL)",
            name="lease",
        ),
        sa.CheckConstraint("status <> 'COMPLETED' OR completed_at IS NOT NULL",
                        name="completed"),
        sa.Index("ix_thesis_monitoring_jobs_queue", "status", "available_at", "created_at"),
        sa.Index("ix_thesis_monitoring_jobs_tenant_thesis", "company_id", "thesis_id", "created_at"),
        sa.Index(
            "ix_thesis_monitoring_jobs_expired_lease",
            "lease_expires_at",
            postgresql_where=sa.literal_column("status = 'PROCESSING'"),
        ),
    )

    job_type: Mapped[str] = mapped_column(sa.String(40), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="PENDING",
                                        server_default="PENDING")
    company_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False
    )
    thesis_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("investment_theses.id", ondelete="RESTRICT"), nullable=False
    )
    version_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("investment_thesis_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    metric_run_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("financial_metric_runs.id", ondelete="RESTRICT")
    )
    requested_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
    )
    idempotency_key: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=sa.literal_column("'{}'::jsonb"))
    attempts: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=8, server_default="8")
    available_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    locked_by: Mapped[str | None] = mapped_column(sa.String(120))
    locked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(sa.Text)
    completed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
