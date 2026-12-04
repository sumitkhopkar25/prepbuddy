"""Persist CV processing intent and backfill existing pasted CVs.

Revision ID: 20261201_0003
Revises: 20261024_0002
Create Date: 2026-12-01
"""

import sqlalchemy as sa

from alembic import op

revision = "20261201_0003"
down_revision = "20261024_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cv_ingestion_jobs",
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("generation", sa.Integer(), server_default="1", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("dispatch_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("failure_code", sa.String(40)),
        sa.PrimaryKeyConstraint("document_id", name=op.f("pk_cv_ingestion_jobs")),
        sa.ForeignKeyConstraint(
            ["document_id"], ["source_documents.id"], ondelete="CASCADE",
            name=op.f("fk_cv_ingestion_jobs_document_id_source_documents"),
        ),
        sa.CheckConstraint("generation > 0 AND attempts >= 0", name="attempts_valid"),
        sa.CheckConstraint("completed_at IS NULL OR lease_expires_at IS NULL", name="lease_active"),
        sa.CheckConstraint("dispatch_at >= available_at", name="dispatch_after_availability"),
    )
    op.create_index(
        "ix_cv_ingestion_jobs_dispatch", "cv_ingestion_jobs", ["dispatch_at", "document_id"],
        postgresql_where=sa.text("completed_at IS NULL AND lease_expires_at IS NULL"),
    )
    op.create_index(
        "ix_cv_ingestion_jobs_lease", "cv_ingestion_jobs", ["lease_expires_at", "document_id"],
        postgresql_where=sa.text("lease_expires_at IS NOT NULL"),
    )
    op.create_index(
        "ix_source_documents_candidate_recent", "source_documents",
        ["candidate_id", "document_type", "created_at", "id"],
    )
    op.create_index("ix_source_documents_storage_key", "source_documents", ["storage_key"])
    op.execute(
        """
        INSERT INTO cv_ingestion_jobs (document_id)
        SELECT id FROM source_documents
        WHERE document_type = 'CV' AND status = 'PENDING' AND storage_key IS NULL
          AND char_length(extracted_text) <= 20000 AND extracted_text ~ '[^[:space:]]'
        """
    )


def downgrade() -> None:
    raise RuntimeError("CV ingestion recovery state requires a forward-only migration")
