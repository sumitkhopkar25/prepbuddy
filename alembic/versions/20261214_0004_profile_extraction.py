"""Add durable profile extraction and confirmation lineage."""

import sqlalchemy as sa

from alembic import op

revision = "20261214_0004"
down_revision = "20261201_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    runs = "extraction_runs"
    profiles = "candidate_profile_versions"
    jobs = "profile_extraction_jobs"
    op.add_column(runs, sa.Column("profile_revision", sa.String(64)))
    op.add_column(runs, sa.Column("authorized_at", sa.DateTime(timezone=True)))
    op.create_unique_constraint(
        op.f("uq_extraction_runs_source_document_id"),
        runs,
        ["source_document_id", "profile_revision"],
    )
    op.add_column(profiles, sa.Column("reviewed_draft_id", sa.UUID()))
    op.add_column(profiles, sa.Column("confirmation_hash", sa.String(64)))
    op.create_foreign_key(
        op.f("fk_candidate_profile_versions_reviewed_draft_id_candidate_profile_versions"),
        profiles,
        profiles,
        ["reviewed_draft_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        op.f("uq_candidate_profile_versions_reviewed_draft_id"),
        profiles,
        ["reviewed_draft_id"],
    )
    op.create_table(
        jobs,
        sa.Column("run_id", sa.UUID(), primary_key=True),
        sa.Column("draft_id", sa.UUID(), unique=True),
        sa.Column("generation", sa.Integer(), server_default="1", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dispatch_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("failure_code", sa.String(40)),
        sa.ForeignKeyConstraint(["run_id"], [f"{runs}.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["draft_id"], [f"{profiles}.id"], ondelete="SET NULL"),
        sa.CheckConstraint("generation > 0 AND attempts >= 0", name="attempts_valid"),
        sa.CheckConstraint("completed_at IS NULL OR lease_expires_at IS NULL", name="lease_active"),
        sa.CheckConstraint("dispatch_at >= available_at", name="dispatch_after_availability"),
    )
    op.create_index(
        "ix_profile_extraction_jobs_dispatch",
        jobs,
        ["dispatch_at", "run_id"],
        postgresql_where=sa.text("completed_at IS NULL AND lease_expires_at IS NULL"),
    )
    op.create_index(
        "ix_profile_extraction_jobs_lease",
        jobs,
        ["lease_expires_at", "run_id"],
        postgresql_where=sa.text("lease_expires_at IS NOT NULL"),
    )


def downgrade() -> None:
    raise RuntimeError(
        "Profile extraction and confirmation history require a forward-only migration"
    )
