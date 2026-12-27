"""Create applications, decisions and audit_events.

Names and values are written out instead of imported, because a migration must keep doing the
same thing when the code changes later.
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# SQLite only: PostgreSQL has no RAISE() in a trigger and needs a function for each instead.
# The insert trigger is there because INSERT OR REPLACE, which PostgreSQL does not have, deletes
# the old row without calling the delete trigger.
AUDIT_TRIGGERS = (
    """
    CREATE TRIGGER audit_events_no_update BEFORE UPDATE ON audit_events
    BEGIN
        SELECT RAISE(ABORT, 'audit_events is insert only');
    END
    """,
    """
    CREATE TRIGGER audit_events_no_delete BEFORE DELETE ON audit_events
    BEGIN
        SELECT RAISE(ABORT, 'audit_events is insert only');
    END
    """,
    """
    CREATE TRIGGER audit_events_no_replace BEFORE INSERT ON audit_events
    WHEN EXISTS (SELECT 1 FROM audit_events WHERE sequence = NEW.sequence)
    BEGIN
        SELECT RAISE(ABORT, 'audit_events is insert only');
    END
    """,
)


def upgrade() -> None:
    if op.get_context().dialect.name != "sqlite":
        # Without its triggers the audit log would look protected and not be.
        raise NotImplementedError("the audit triggers are written for SQLite only")

    op.create_table(
        "decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("reference", sa.String(13), nullable=False),
        sa.Column("probability", sa.Double(), nullable=False),
        sa.Column("flags", sa.String(255), nullable=False),
        sa.Column("bundle_id", sa.String(255), nullable=False),
        sa.Column("lane", sa.String(32), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("policy_version", sa.String(255), nullable=False),
        sa.Column("reviewer_id", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decisions")),
        sa.CheckConstraint(
            "probability >= 0 AND probability <= 1",
            name=op.f("ck_decisions_probability_in_range"),
        ),
        # `IS NOT NULL` is needed: a CHECK also passes when its result is unknown.
        sa.CheckConstraint(
            "state NOT IN ('final_declined', 'contested', 'final_upheld')"
            " OR (reviewer_id IS NOT NULL AND reviewer_id <> '')",
            name=op.f("ck_decisions_decline_needs_reviewer"),
        ),
        sa.CheckConstraint(
            "state <> 'final_approved' OR lane = 'auto_approve'"
            " OR (reviewer_id IS NOT NULL AND reviewer_id <> '')",
            name=op.f("ck_decisions_approval_needs_reviewer"),
        ),
        sa.CheckConstraint(
            "lane <> 'auto_approve' OR flags = ''",
            name=op.f("ck_decisions_flagged_needs_person"),
        ),
        sa.UniqueConstraint("reference", name=op.f("uq_decisions_reference")),
        sa.CheckConstraint(
            "lane IN ('auto_approve', 'borderline', 'decline_proposed')",
            name=op.f("ck_decisions_lane"),
        ),
        sa.CheckConstraint(
            "state IN ('scored', 'in_review', 'final_approved', 'final_declined',"
            " 'contested', 'final_upheld')",
            name=op.f("ck_decisions_state"),
        ),
    )
    op.create_table(
        "applications",
        sa.Column("reference", sa.String(13), nullable=False),
        sa.Column("submitted", sa.JSON(), nullable=False),
        sa.Column("access_code_hash", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("reference", name=op.f("pk_applications")),
        sa.ForeignKeyConstraint(
            ["reference"], ["decisions.reference"], name=op.f("fk_applications_reference")
        ),
    )
    op.create_table(
        "audit_events",
        sa.Column("sequence", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("decision_id", sa.Uuid(), nullable=True),
        sa.Column("payload_hmac", sa.String(64), nullable=False),
        sa.Column("previous_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("sequence", name=op.f("pk_audit_events")),
        sa.ForeignKeyConstraint(
            ["decision_id"], ["decisions.id"], name=op.f("fk_audit_events_decision_id")
        ),
    )
    for trigger in AUDIT_TRIGGERS:
        op.execute(trigger)


def downgrade() -> None:
    op.drop_table("audit_events")  # Takes its triggers with it
    op.drop_table("applications")
    op.drop_table("decisions")
