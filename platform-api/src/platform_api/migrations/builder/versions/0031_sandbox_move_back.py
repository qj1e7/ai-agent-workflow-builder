from alembic import op

revision = "0031"
down_revision = "0030"


def upgrade() -> None:
    # sandbox_move_back: Done kept the copy a person edited as this revision's, and it still sits
    # in their own space in the sandbox n8n. The builder moves it back to the gateway's own space,
    # and the sweep tries again each minute until it goes. Only a built copy moves back, and any
    # other record of the copy clears the mark, as when it is opened for editing again.
    op.execute("""
        ALTER TABLE builder.drafted_revisions
            ADD COLUMN sandbox_move_back boolean NOT NULL DEFAULT false,
            ADD CONSTRAINT drafted_revisions_move_back_built
                CHECK (NOT sandbox_move_back OR sandbox = 'built');
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE builder.drafted_revisions
            DROP CONSTRAINT drafted_revisions_move_back_built,
            DROP COLUMN sandbox_move_back;
    """)
