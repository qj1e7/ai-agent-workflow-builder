from alembic import op

revision = "0072"
down_revision = "0071"


def upgrade() -> None:
    # A change the drafter couldn't make keeps the draft it was asked of: the revision is the one
    # before it, as it was, and not_changed says why the change wasn't made. Only a drafted
    # revision has it.
    op.execute("""
        ALTER TABLE builder.drafted_revisions
            ADD COLUMN not_changed text,
            ADD CONSTRAINT drafted_revisions_not_changed_is_drafted
                CHECK (not_changed IS NULL OR state = 'drafted');
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE builder.drafted_revisions
            DROP CONSTRAINT drafted_revisions_not_changed_is_drafted,
            DROP COLUMN not_changed;
    """)
