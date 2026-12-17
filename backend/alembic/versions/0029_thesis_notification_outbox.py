"""Add durable thesis notification outbox.

Revision ID: 0029_thesis_notification_outbox
Revises: 0028_thesis_alert_notifications
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0029_thesis_notification_outbox"
down_revision = "0028_thesis_alert_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "thesis_notification_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("thesis_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("investment_theses.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("alert_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("investment_thesis_alerts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recipient_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="8"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("locked_by", sa.String(120)),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(160)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("alert_id", "recipient_user_id", name="uq_thesis_notification_outbox_recipient"),
        sa.CheckConstraint("status IN ('PENDING','PROCESSING','RETRY','SENT','FAILED')", name="status"),
        sa.CheckConstraint("attempts >= 0 AND max_attempts > 0 AND attempts <= max_attempts", name="attempts"),
        sa.CheckConstraint("status <> 'PROCESSING' OR (locked_by IS NOT NULL AND locked_at IS NOT NULL AND lease_expires_at IS NOT NULL)", name="lease"),
        sa.CheckConstraint("status <> 'SENT' OR sent_at IS NOT NULL", name="sent"),
    )
    op.create_index("ix_thesis_notification_outbox_queue", "thesis_notification_outbox", ["status", "available_at", "created_at"])
    op.create_index("ix_thesis_notification_outbox_tenant", "thesis_notification_outbox", ["company_id", "created_at"])
    op.create_index("ix_thesis_notification_outbox_expired_lease", "thesis_notification_outbox", ["lease_expires_at"], postgresql_where=sa.text("status = 'PROCESSING'"))


def downgrade() -> None:
    op.drop_index("ix_thesis_notification_outbox_expired_lease", table_name="thesis_notification_outbox")
    op.drop_index("ix_thesis_notification_outbox_tenant", table_name="thesis_notification_outbox")
    op.drop_index("ix_thesis_notification_outbox_queue", table_name="thesis_notification_outbox")
    op.drop_table("thesis_notification_outbox")
