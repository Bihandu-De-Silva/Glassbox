"""Let applicants contest a decline, and keep the first officer out of the second decision."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

STEPS = {
    # A case is contested only through this table, and leaves that state only after somebody
    # who is not the first officer has decided.
    "decisions_contest_recorded": """
        BEFORE UPDATE OF state ON decisions
        WHEN OLD.state = 'final_declined' AND NEW.state = 'contested' AND NOT EXISTS (
            SELECT 1 FROM contests WHERE decision_id = NEW.id AND state = 'waiting'
        )
    """,
    "decisions_contest_decided": """
        BEFORE UPDATE OF state ON decisions
        WHEN OLD.state = 'contested' AND NEW.state IN ('final_approved', 'final_upheld')
        AND NOT EXISTS (
            SELECT 1 FROM contests WHERE decision_id = NEW.id AND state =
            CASE NEW.state WHEN 'final_approved' THEN 'overturned' ELSE 'upheld' END
        )
    """,
    # Which includes: only once, because a case never comes back to that state
    "contests_only_after_a_decline": """
        BEFORE INSERT ON contests
        WHEN NEW.state <> 'waiting' OR NOT EXISTS (
            SELECT 1 FROM decisions WHERE id = NEW.decision_id AND state = 'final_declined'
        )
    """,
    # The statement can still be erased.
    "contests_no_change_afterwards": """
        BEFORE UPDATE OF decision_id, first_officer, second_officer, state, created_at, decided_at
        ON contests WHEN OLD.state <> 'waiting'
    """,
    "contests_no_delete": "BEFORE DELETE ON contests",
}


def upgrade() -> None:
    op.create_index("ix_decisions_id_reviewer_id", "decisions", ["id", "reviewer_id"], unique=True)
    op.create_table(
        "contests",
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("first_officer", sa.String(255), nullable=False),
        sa.Column("second_officer", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("decision_id", name=op.f("pk_contests")),
        # The first officer is the one who declined, whatever is written here.
        sa.ForeignKeyConstraint(
            ["decision_id", "first_officer"],
            ["decisions.id", "decisions.reviewer_id"],
            name=op.f("fk_contests_decision_id"),
        ),
        sa.CheckConstraint(
            "second_officer <> first_officer", name=op.f("ck_contests_second_officer_is_another")
        ),
        sa.CheckConstraint(
            "(state = 'waiting') = (second_officer IS NULL)"
            " AND (state = 'waiting') = (decided_at IS NULL)",
            name=op.f("ck_contests_decided_by_somebody"),
        ),
        sa.CheckConstraint(
            "state IN ('waiting', 'overturned', 'upheld')", name=op.f("ck_contests_state")
        ),
    )
    for name, moment in STEPS.items():
        op.execute(
            f"CREATE TRIGGER {name} {moment} BEGIN SELECT RAISE(ABORT, 'a contest needs a declined"
            " case and a second officer'); END"
        )


def downgrade() -> None:
    op.execute("DROP TRIGGER decisions_contest_recorded")
    op.execute("DROP TRIGGER decisions_contest_decided")
    op.drop_table("contests")
    op.drop_index("ix_decisions_id_reviewer_id", "decisions")
