"""Add per-recipient in-app thesis alert delivery receipts.

Revision ID: 0028_thesis_alert_notifications
Revises: 0027_monitoring_audit_actor
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0028_thesis_alert_notifications"
down_revision = "0027_monitoring_audit_actor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "thesis_alert_notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("company_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("thesis_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("investment_theses.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("alert_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("investment_thesis_alerts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recipient_user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(160)),
        sa.UniqueConstraint("alert_id", "recipient_user_id",
                            name="uq_thesis_alert_notification_recipient"),
        sa.CheckConstraint("status IN ('PENDING','SENT','FAILED')", name="status"),
    )
    op.create_index(
        "ix_thesis_alert_notifications_inbox", "thesis_alert_notifications",
        ["company_id", "recipient_user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_thesis_alert_notifications_inbox", table_name="thesis_alert_notifications")
    op.drop_table("thesis_alert_notifications")
