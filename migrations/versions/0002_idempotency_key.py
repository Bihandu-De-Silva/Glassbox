"""Remember the idempotency key of each application, as a hash.

No service has written to the table yet, so it is empty. A row without a key stops the migration.
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQLite cannot add such a column to a table, so this builds a new one and moves the rows.
    # Nothing points at `applications`, so its foreign key is the only one involved.
    with op.batch_alter_table("applications") as table:
        table.add_column(sa.Column("idempotency_key_hash", sa.String(64), nullable=False))
        table.create_unique_constraint(
            op.f("uq_applications_idempotency_key_hash"), ["idempotency_key_hash"]
        )


def downgrade() -> None:
    with op.batch_alter_table("applications") as table:
        table.drop_constraint(op.f("uq_applications_idempotency_key_hash"), type_="unique")
        table.drop_column("idempotency_key_hash")
