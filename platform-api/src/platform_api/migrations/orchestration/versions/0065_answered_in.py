from alembic import op

revision = "0065"
down_revision = "0064"


def upgrade() -> None:
    # Where an answer was given (ADR 0075, section 5). A note for the reader: the Portal sends it,
    # and no rule reads it. Each answer before this one was given in the app.
    op.execute(
        """
        ALTER TABLE orchestration.approval_decisions
            ADD COLUMN answered_in text NOT NULL DEFAULT 'app'
                CHECK (answered_in IN ('app', 'practice_drawer'));
        ALTER TABLE orchestration.setup_decisions
            ADD COLUMN answered_in text NOT NULL DEFAULT 'app'
                CHECK (answered_in IN ('app', 'practice_drawer'));
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE orchestration.approval_decisions DROP COLUMN answered_in;
        ALTER TABLE orchestration.setup_decisions DROP COLUMN answered_in;
        """
    )
