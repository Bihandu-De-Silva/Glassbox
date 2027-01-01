"""Add the emergency stop. It starts in the position "not paused"."""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    table = op.create_table(
        "auto_approval_switch",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("changed_by", sa.String(255), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auto_approval_switch")),
        sa.CheckConstraint(
            "trim(reason) <> ''", name=op.f("ck_auto_approval_switch_reason_is_given")
        ),
    )
    # Without any row the service would not know the position, and would treat it as paused.
    first = {
        "paused": False,
        "reason": "The position when the switch was added.",
        "changed_by": "migration",
        "changed_at": datetime.now(UTC),
    }
    op.bulk_insert(table, [first])
    for name, moment in {
        "update": "UPDATE ON auto_approval_switch",
        "delete": "DELETE ON auto_approval_switch",
        "replace": "INSERT ON auto_approval_switch"
        " WHEN EXISTS (SELECT 1 FROM auto_approval_switch WHERE id = NEW.id)",
    }.items():
        op.execute(
            f"""
            CREATE TRIGGER auto_approval_switch_no_{name} BEFORE {moment}
            BEGIN
                SELECT RAISE(ABORT, 'auto_approval_switch is insert only');
            END
            """
        )


def downgrade() -> None:
    op.drop_table("auto_approval_switch")
