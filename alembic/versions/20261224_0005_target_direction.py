"""Add revisioned target preferences and group baseline role evaluations."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261224_0005"
down_revision = "20261214_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "candidates",
        sa.Column("direction_mode", sa.String(12), server_default="UNCONFIGURED", nullable=False),
    )
    op.add_column(
        "candidates",
        sa.Column("direction_revision", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "valid_direction",
        "candidates",
        "(direction_mode = 'UNCONFIGURED' AND direction_revision = 0) OR "
        "(direction_mode IN ('SELECTED', 'UNDECIDED') AND direction_revision > 0)",
    )
    op.create_table(
        "baseline_evaluations",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("candidate_id", sa.UUID(), nullable=False),
        sa.Column("candidate_profile_version_id", sa.UUID(), nullable=False),
        sa.Column("direction_revision", sa.Integer(), nullable=False),
        sa.Column("catalog_revision", sa.String(64), nullable=False),
        sa.Column("scoring_policy_version", sa.String(50), nullable=False),
        sa.Column("roadmap", JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["candidate_profile_version_id"],
            ["candidate_profile_versions.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("direction_revision > 0", name="direction_revision_positive"),
        sa.UniqueConstraint(
            "candidate_id",
            "candidate_profile_version_id",
            "direction_revision",
            "catalog_revision",
            "scoring_policy_version",
            name="uq_baseline_inputs",
        ),
    )
    op.add_column("fit_evaluations", sa.Column("baseline_id", sa.UUID()))
    op.create_foreign_key(
        None,
        "fit_evaluations",
        "baseline_evaluations",
        ["baseline_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        None, "fit_evaluations", ["baseline_id", "candidate_target_role_id"]
    )
    op.create_check_constraint(
        "baseline_target",
        "fit_evaluations",
        "baseline_id IS NULL OR candidate_target_role_id IS NOT NULL",
    )


def downgrade() -> None:
    raise RuntimeError("Target direction and baseline history require a forward-only migration")
