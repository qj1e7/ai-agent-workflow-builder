from alembic import op

revision = "0035"
down_revision = "0034"


def upgrade() -> None:
    # A drafted workflow its drafter discarded: it leaves every list and its sandbox copies go,
    # but the row and its revisions stay, with who discarded it and when, for the record. A
    # discarded one is never set up, and one set up is never discarded.
    op.execute("""
        ALTER TABLE builder.drafted_workflows
            ADD COLUMN discarded_at timestamptz,
            ADD COLUMN discarded_by text,
            ADD CONSTRAINT drafted_workflows_discarded_by_someone
                CHECK ((discarded_at IS NULL) = (discarded_by IS NULL)),
            ADD CONSTRAINT drafted_workflows_discarded_never_set_up
                CHECK (discarded_at IS NULL OR set_up_at IS NULL);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE builder.drafted_workflows
            DROP CONSTRAINT drafted_workflows_discarded_never_set_up,
            DROP CONSTRAINT drafted_workflows_discarded_by_someone,
            DROP COLUMN discarded_by,
            DROP COLUMN discarded_at;
    """)
