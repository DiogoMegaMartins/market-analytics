"""Persist accession-scoped XBRL filing documents, contexts, dimensions, units and facts.

Revision ID: 0030_sec_xbrl_filing_persistence
Revises: 0029_thesis_notification_outbox
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0030_sec_xbrl_filing_persistence"
down_revision = "0029_thesis_notification_outbox"
branch_labels = None
depends_on = None


def _append_only(table: str) -> None:
    op.execute(
        f"CREATE TRIGGER trg_{table}_append_only "
        f"BEFORE UPDATE OR DELETE ON {table} "
        "FOR EACH ROW EXECUTE FUNCTION reject_financial_data_mutation()"
    )


def upgrade() -> None:
    op.create_table(
        "xbrl_filing_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("cik", sa.String(10), nullable=False),
        sa.Column("accession_number", sa.String(30), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("source_url", sa.String(500), nullable=False),
        sa.Column("index_url", sa.String(500), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("content_bytes", sa.LargeBinary(), nullable=False),
        sa.Column("byte_count", sa.Integer(), nullable=False),
        sa.Column("filed_at", sa.Date()),
        sa.Column("parser_version", sa.String(40), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("cik", "accession_number", name="uq_xbrl_filing_document_accession"),
        sa.CheckConstraint("byte_count > 0", name="byte_count_positive"),
        sa.CheckConstraint("length(content_sha256) = 64", name="sha256_length"),
    )
    op.create_index("ix_xbrl_filing_documents_company_filed", "xbrl_filing_documents", ["company_id", "filed_at"])

    op.create_table(
        "xbrl_filing_contexts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("filing_document_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("xbrl_filing_documents.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("context_ref", sa.String(255), nullable=False),
        sa.Column("entity_scheme", sa.String(500), nullable=False),
        sa.Column("entity_identifier", sa.String(255), nullable=False),
        sa.Column("period_kind", sa.String(20), nullable=False),
        sa.Column("start_date", sa.Date()),
        sa.Column("end_date", sa.Date()),
        sa.Column("instant_date", sa.Date()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("filing_document_id", "context_ref", name="uq_xbrl_context_document_ref"),
        sa.UniqueConstraint("id", "filing_document_id", name="uq_xbrl_context_id_document"),
        sa.CheckConstraint(
            "(period_kind = 'INSTANT' AND instant_date IS NOT NULL AND start_date IS NULL AND end_date IS NULL) "
            "OR (period_kind = 'DURATION' AND instant_date IS NULL AND start_date IS NOT NULL "
            "AND end_date IS NOT NULL AND start_date <= end_date)",
            name="period_shape",
        ),
    )
    op.create_index("ix_xbrl_contexts_document_period", "xbrl_filing_contexts", ["filing_document_id", "period_kind", "end_date"])

    op.create_table(
        "xbrl_filing_dimensions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("context_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("xbrl_filing_contexts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("axis_qname", sa.Text(), nullable=False),
        sa.Column("member_qname", sa.Text()),
        sa.Column("dimension_kind", sa.String(20), nullable=False),
        sa.Column("location", sa.String(20), nullable=False),
        sa.Column("typed_value_xml", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("context_id", "axis_qname", name="uq_xbrl_dimension_context_axis"),
        sa.CheckConstraint("dimension_kind IN ('EXPLICIT', 'TYPED')", name="dimension_kind"),
        sa.CheckConstraint("location IN ('segment', 'scenario')", name="location"),
        sa.CheckConstraint("(dimension_kind = 'TYPED' AND typed_value_xml IS NOT NULL AND member_qname IS NULL) OR (dimension_kind = 'EXPLICIT' AND typed_value_xml IS NULL AND member_qname IS NOT NULL)", name="typed_value_shape"),
    )
    op.create_index("ix_xbrl_dimensions_context", "xbrl_filing_dimensions", ["context_id"])

    op.create_table(
        "xbrl_filing_units",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("filing_document_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("xbrl_filing_documents.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("unit_ref", sa.String(255), nullable=False),
        sa.Column("measures", postgresql.JSONB(), nullable=False),
        sa.Column("numerator", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("denominator", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("filing_document_id", "unit_ref", name="uq_xbrl_unit_document_ref"),
        sa.UniqueConstraint("id", "filing_document_id", name="uq_xbrl_unit_id_document"),
    )
    op.create_index("ix_xbrl_units_document", "xbrl_filing_units", ["filing_document_id"])

    op.create_table(
        "xbrl_filing_facts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("filing_document_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("xbrl_filing_documents.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("fact_ordinal", sa.Integer(), nullable=False),
        sa.Column("concept_qname", sa.Text(), nullable=False),
        sa.Column("context_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("unit_id", postgresql.UUID(as_uuid=True)),
        sa.Column("value", sa.Text()),
        sa.Column("decimals", sa.String(20)),
        sa.Column("precision", sa.String(20)),
        sa.Column("is_nil", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("filing_document_id", "fact_ordinal", name="uq_xbrl_fact_document_ordinal"),
        sa.ForeignKeyConstraint(["context_id", "filing_document_id"], ["xbrl_filing_contexts.id", "xbrl_filing_contexts.filing_document_id"], ondelete="RESTRICT", name="fk_xbrl_fact_context_same_document"),
        sa.ForeignKeyConstraint(["unit_id", "filing_document_id"], ["xbrl_filing_units.id", "xbrl_filing_units.filing_document_id"], ondelete="RESTRICT", name="fk_xbrl_fact_unit_same_document"),
        sa.CheckConstraint("fact_ordinal >= 0", name="fact_ordinal_nonnegative"),
    )
    op.create_index("ix_xbrl_facts_document_concept", "xbrl_filing_facts", ["filing_document_id", "concept_qname"])
    op.create_index("ix_xbrl_facts_context", "xbrl_filing_facts", ["context_id"])

    for table in ("xbrl_filing_documents", "xbrl_filing_contexts", "xbrl_filing_dimensions", "xbrl_filing_units", "xbrl_filing_facts"):
        _append_only(table)


def downgrade() -> None:
    for table in ("xbrl_filing_facts", "xbrl_filing_units", "xbrl_filing_dimensions", "xbrl_filing_contexts", "xbrl_filing_documents"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_append_only ON {table}")
    op.drop_index("ix_xbrl_facts_context", table_name="xbrl_filing_facts")
    op.drop_index("ix_xbrl_facts_document_concept", table_name="xbrl_filing_facts")
    op.drop_table("xbrl_filing_facts")
    op.drop_index("ix_xbrl_units_document", table_name="xbrl_filing_units")
    op.drop_table("xbrl_filing_units")
    op.drop_index("ix_xbrl_dimensions_context", table_name="xbrl_filing_dimensions")
    op.drop_table("xbrl_filing_dimensions")
    op.drop_index("ix_xbrl_contexts_document_period", table_name="xbrl_filing_contexts")
    op.drop_table("xbrl_filing_contexts")
    op.drop_index("ix_xbrl_filing_documents_company_filed", table_name="xbrl_filing_documents")
    op.drop_table("xbrl_filing_documents")
