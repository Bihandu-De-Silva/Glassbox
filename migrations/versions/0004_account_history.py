"""Keep the account history that a decision was based on.

An application names its account from here on, and the service looks up the six months. They are
stored with it, because the account goes on changing and the decision must stay reproducible.
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def _stop_if_any_application(reason: str) -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM applications)")):
        raise ValueError(
            f"The database holds applications {reason}. If nobody needs them, delete the "
            "database to start afresh; for the demo, delete the folder data/demo."
        )


def upgrade() -> None:
    _stop_if_any_application("without the six months of history")
    with op.batch_alter_table("applications") as table:
        table.add_column(sa.Column("account_history", sa.JSON(), nullable=False))


def downgrade() -> None:
    _stop_if_any_application("that an earlier version cannot read")
    with op.batch_alter_table("applications") as table:
        table.drop_column("account_history")
