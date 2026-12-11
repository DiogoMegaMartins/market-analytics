"""Allow system-generated thesis monitoring audit events.

Revision ID: 0027_system_monitoring_audit_actor
Revises: 0026_thesis_monitoring_jobs
"""
from alembic import op

revision = "0027_system_monitoring_audit_actor"
down_revision = "0026_thesis_monitoring_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("investment_thesis_events", "actor_user_id", nullable=True)
    op.alter_column("investment_thesis_alert_events", "actor_user_id", nullable=True)


def downgrade() -> None:
    # Refuse to discard the audit provenance of system-generated events.
    op.execute(
        "UPDATE investment_thesis_events SET actor_user_id = "
        "(SELECT owner_user_id FROM investment_theses "
        "WHERE investment_theses.id = investment_thesis_events.thesis_id) "
        "WHERE actor_user_id IS NULL"
    )
    op.execute(
        "UPDATE investment_thesis_alert_events SET actor_user_id = "
        "(SELECT investment_theses.owner_user_id FROM investment_thesis_alerts "
        "JOIN investment_theses ON investment_theses.id = investment_thesis_alerts.thesis_id "
        "WHERE investment_thesis_alerts.id = investment_thesis_alert_events.alert_id) "
        "WHERE actor_user_id IS NULL"
    )
    op.alter_column("investment_thesis_events", "actor_user_id", nullable=False)
    op.alter_column("investment_thesis_alert_events", "actor_user_id", nullable=False)
