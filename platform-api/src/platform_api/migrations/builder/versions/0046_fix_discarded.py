from alembic import op

revision = "0046"
down_revision = "0045"


def upgrade() -> None:
    # A fix nobody has decided on can be discarded, as a drafted workflow and a change can
    # (principle 9). It stops counting as dropped, with who discarded it, and only then.
    op.execute("""
        ALTER TABLE builder.fixes
            ADD COLUMN dropped_by text,
            DROP CONSTRAINT fixes_dropped_why_check,
            ADD CONSTRAINT fixes_dropped_why_check CHECK (
                dropped_why IN ('declined', 'expired', 'stale', 'never_proposed', 'discarded')
            ),
            ADD CONSTRAINT fixes_discarded_by_someone
                CHECK ((dropped_why = 'discarded') = (dropped_by IS NOT NULL))
    """)


def downgrade() -> None:
    # Code from before reads a discard as a fix the workflow moved past.
    op.execute("""
        ALTER TABLE builder.fixes DROP CONSTRAINT fixes_discarded_by_someone;
        UPDATE builder.fixes SET dropped_why = 'stale' WHERE dropped_why = 'discarded';
        ALTER TABLE builder.fixes
            DROP COLUMN dropped_by,
            DROP CONSTRAINT fixes_dropped_why_check,
            ADD CONSTRAINT fixes_dropped_why_check CHECK (
                dropped_why IN ('declined', 'expired', 'stale', 'never_proposed')
            )
    """)
