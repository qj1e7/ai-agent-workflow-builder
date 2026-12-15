from alembic import op

revision = "0067"
down_revision = "0066"


def upgrade() -> None:
    # ADR 0070, section 4: Roll back to a high-risk version two people never approved goes through
    # Deploy to live, as a change that holds that version from the start. back_to is the version's
    # number, until a fix or an edit may change the candidate. started_from is the same number, and
    # stays, so everyone that version names never approves what was made from it. Such a change has
    # no sandbox copy until someone opens it in the sandbox n8n, so copy_id may be empty.
    op.execute("""
        ALTER TABLE builder.changes
            ADD COLUMN back_to integer,
            ADD COLUMN started_from integer,
            ALTER COLUMN copy_id DROP NOT NULL;
    """)


def downgrade() -> None:
    # A change with no copy reads as one whose copy is gone, which the platform before this drops.
    op.execute("UPDATE builder.changes SET copy_id = '' WHERE copy_id IS NULL;")
    op.execute("""
        ALTER TABLE builder.changes
            ALTER COLUMN copy_id SET NOT NULL,
            DROP COLUMN back_to,
            DROP COLUMN started_from;
    """)
