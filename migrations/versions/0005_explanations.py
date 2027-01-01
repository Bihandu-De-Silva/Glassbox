"""Keep why each decision came out as it did.

An earlier decision has no row here. The service explains it when somebody asks, as long as it
still runs the bundle that made the decision.
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "explanations",
        sa.Column("reference", sa.String(13), nullable=False),
        sa.Column("contributions", sa.JSON(), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("alternatives", sa.JSON(), nullable=False),
        sa.Column("latest_status_decides", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("reference", name=op.f("pk_explanations")),
        sa.ForeignKeyConstraint(
            ["reference"],
            ["applications.reference"],
            name=op.f("fk_explanations_reference"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "outcome IN ('found', 'none_found', 'none_found_in_time', 'not_needed', 'unavailable')",
            name=op.f("ck_explanations_outcome"),
        ),
    )


def downgrade() -> None:
    op.drop_table("explanations")
