from alembic import op

revision = "0033"
down_revision = "0032"


def upgrade() -> None:
    # A set-up approval ends withdrawn, with no answer, when its drafted workflow is discarded
    # while it waits.
    op.execute("""
        ALTER TABLE orchestration.setup_requests DROP CONSTRAINT setup_requests_ended_check;
        ALTER TABLE orchestration.setup_requests ADD CONSTRAINT setup_requests_ended_check
            CHECK (ended IN ('expired', 'replaced', 'withdrawn'));
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE orchestration.setup_requests SET ended = 'replaced' WHERE ended = 'withdrawn';
        ALTER TABLE orchestration.setup_requests DROP CONSTRAINT setup_requests_ended_check;
        ALTER TABLE orchestration.setup_requests ADD CONSTRAINT setup_requests_ended_check
            CHECK (ended IN ('expired', 'replaced'));
    """)
