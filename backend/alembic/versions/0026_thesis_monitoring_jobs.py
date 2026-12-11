"""Add durable tenant-scoped thesis monitoring jobs.

Revision ID: 0026_thesis_monitoring_jobs
Revises: 0025_sec_sic_classification
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0026_thesis_monitoring_jobs"
down_revision = "0025_sec_sic_classification"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "thesis_monitoring_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("job_type", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("company_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("thesis_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("investment_theses.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("investment_thesis_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("metric_run_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("financial_metric_runs.id", ondelete="RESTRICT")),
        sa.Column("requested_by_user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="8"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("locked_by", sa.String(120)),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.UniqueConstraint("company_id", "thesis_id", "idempotency_key", name="uq_thesis_monitoring_jobs_thesis_idempotency"),
        sa.CheckConstraint("job_type IN ('THESIS_MONITOR')",
                           name="ck_thesis_monitoring_jobs_type"),
        sa.CheckConstraint("status IN ('PENDING','PROCESSING','RETRY','COMPLETED','DEAD')",
                           name="ck_thesis_monitoring_jobs_status"),
        sa.CheckConstraint("attempts >= 0 AND max_attempts > 0 AND attempts <= max_attempts",
                           name="ck_thesis_monitoring_jobs_attempts"),
        sa.CheckConstraint(
            "status <> 'PROCESSING' OR "
            "(locked_by IS NOT NULL AND locked_at IS NOT NULL AND lease_expires_at IS NOT NULL)",
            name="ck_thesis_monitoring_jobs_lease",
        ),
        sa.CheckConstraint("status <> 'COMPLETED' OR completed_at IS NOT NULL",
                           name="ck_thesis_monitoring_jobs_completed"),
    )
    op.create_index(
        "ix_thesis_monitoring_jobs_queue", "thesis_monitoring_jobs",
        ["status", "available_at", "created_at"],
    )
    op.create_index(
        "ix_thesis_monitoring_jobs_tenant_thesis", "thesis_monitoring_jobs",
        ["company_id", "thesis_id", "created_at"],
    )
    op.create_index(
        "ix_thesis_monitoring_jobs_expired_lease", "thesis_monitoring_jobs",
        ["lease_expires_at"], postgresql_where=sa.text("status = 'PROCESSING'"),
    )


def downgrade() -> None:
    op.drop_index("ix_thesis_monitoring_jobs_expired_lease", table_name="thesis_monitoring_jobs")
    op.drop_index("ix_thesis_monitoring_jobs_tenant_thesis", table_name="thesis_monitoring_jobs")
    op.drop_index("ix_thesis_monitoring_jobs_queue", table_name="thesis_monitoring_jobs")
    op.drop_table("thesis_monitoring_jobs")
