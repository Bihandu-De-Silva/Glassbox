"""Let a case take only the steps of the state machine.

The states have not changed since the first migration, so every stored decision stays valid. The
rule that a declined, contested or upheld case needs a reviewer is a CHECK of that migration too.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# Written out and not imported, like everything in a migration. A test compares both.
STEPS = (
    "scored>final_approved",
    "scored>in_review",
    "in_review>final_approved",
    "in_review>final_declined",
    "final_declined>contested",
    "contested>final_approved",
    "contested>final_upheld",
)


def upgrade() -> None:
    allowed = ", ".join(f"'{step}'" for step in STEPS)
    op.execute(
        f"""
        CREATE TRIGGER decisions_state_steps BEFORE UPDATE OF state ON decisions
        WHEN NEW.state <> OLD.state AND OLD.state || '>' || NEW.state NOT IN ({allowed})
        BEGIN
            SELECT RAISE(ABORT, 'a case cannot take this step');
        END
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER decisions_state_steps")
