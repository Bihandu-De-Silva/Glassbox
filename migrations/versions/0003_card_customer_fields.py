"""Applications hold the fields of a card customer from here on.

The table stays as it is, because the fields are one JSON value. An application stored before has
other fields, which the code can no longer read, and nobody can work out the new ones from them.
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _stop_if_any_application(reason: str) -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM applications)")):
        raise ValueError(
            f"The database holds applications {reason}. If nobody needs them, delete the "
            "database to start afresh; for the demo, delete the folder data/demo."
        )


def upgrade() -> None:
    _stop_if_any_application("with the fields of the earlier dataset")


def downgrade() -> None:
    _stop_if_any_application("that an earlier version cannot read")
