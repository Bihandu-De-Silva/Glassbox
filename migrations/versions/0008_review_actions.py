"""Keep what officers thought and decided."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

CATEGORIES = (
    "'repayment_history', 'credit_use', 'payment_amount', 'requested_limit', 'unclear_data', "
    "'other_circumstances'"
)


def upgrade() -> None:
    op.create_table(
        "review_actions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("officer", sa.String(32), nullable=False),
        sa.Column("verdict", sa.String(32), nullable=False),
        sa.Column("category", sa.String(32), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("seconds", sa.Double(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_actions")),
        sa.CheckConstraint(
            "kind <> 'decision' OR (category IS NOT NULL AND rationale IS NOT NULL"
            " AND trim(rationale) <> '')",
            name=op.f("ck_review_actions_decision_is_justified"),
        ),
        # A view is given once by each person, and cannot be corrected after seeing the score.
        sa.UniqueConstraint(
            "decision_id", "stage", "kind", "officer", name=op.f("uq_review_actions_decision_id")
        ),
        sa.ForeignKeyConstraint(
            ["decision_id"], ["decisions.id"], name=op.f("fk_review_actions_decision_id")
        ),
        sa.CheckConstraint("stage IN ('first', 'contest')", name=op.f("ck_review_actions_stage")),
        sa.CheckConstraint(
            "kind IN ('preliminary', 'decision')", name=op.f("ck_review_actions_kind")
        ),
        sa.CheckConstraint(
            "verdict IN ('approve', 'decline')", name=op.f("ck_review_actions_verdict")
        ),
        sa.CheckConstraint(f"category IN ({CATEGORIES})", name=op.f("ck_review_actions_category")),
    )
    op.create_index(
        "one_decision_per_stage",
        "review_actions",
        ["decision_id", "stage"],
        unique=True,
        sqlite_where=sa.text("kind = 'decision'"),
        postgresql_where=sa.text("kind = 'decision'"),
    )
    for name, moment in {"update": "UPDATE", "delete": "DELETE"}.items():
        op.execute(
            f"""
            CREATE TRIGGER review_actions_no_{name} BEFORE {moment} ON review_actions
            BEGIN
                SELECT RAISE(ABORT, 'review_actions is insert only');
            END
            """
        )
    op.execute(
        """
        CREATE TRIGGER review_actions_no_replace BEFORE INSERT ON review_actions
        WHEN EXISTS (
            SELECT 1 FROM review_actions WHERE id = NEW.id
            OR (decision_id = NEW.decision_id AND stage = NEW.stage AND kind = NEW.kind
                AND (officer = NEW.officer OR kind = 'decision'))
        )
        BEGIN
            SELECT RAISE(ABORT, 'review_actions is insert only');
        END
        """
    )


def downgrade() -> None:
    op.drop_table("review_actions")
