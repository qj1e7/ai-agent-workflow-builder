from alembic import op

revision = "0051"
down_revision = "0050"


def upgrade() -> None:
    # Walk 11, major 1: a fix the scope check refused kept nothing to check the refusal by (P3).
    # It keeps the Fix drafter's draft that code refused, the cause it was asked to fix and how it
    # widened the change. The draft is never a version, so it stays out of `plan`, which holds the
    # version a fix stored, and its cause stays out of `cause`, which only a stored version's
    # checked cause fills, as the approval page reads it.
    op.execute("""
        ALTER TABLE builder.fixes
            ADD COLUMN refused_plan jsonb,
            ADD COLUMN refused_by text,
            ADD COLUMN refused_cause jsonb
    """)


def downgrade() -> None:
    op.execute(
        "ALTER TABLE builder.fixes"
        " DROP COLUMN refused_plan, DROP COLUMN refused_by, DROP COLUMN refused_cause"
    )
