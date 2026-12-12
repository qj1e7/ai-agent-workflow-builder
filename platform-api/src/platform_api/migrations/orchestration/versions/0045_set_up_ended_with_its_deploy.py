from alembic import op

revision = "0045"
down_revision = "0044"


def upgrade() -> None:
    # A deploy approval nobody decided ends with its deploy, when that deploy ended without going
    # live (ADR 0061, amended 13 Dec 2026, I19).
    op.execute("""
        ALTER TABLE orchestration.setup_requests DROP CONSTRAINT setup_requests_ended_check;
        ALTER TABLE orchestration.setup_requests ADD CONSTRAINT setup_requests_ended_check
            CHECK (ended IN ('expired', 'replaced', 'withdrawn', 'ended'));
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE orchestration.setup_requests SET ended = 'withdrawn' WHERE ended = 'ended';
        ALTER TABLE orchestration.setup_requests DROP CONSTRAINT setup_requests_ended_check;
        ALTER TABLE orchestration.setup_requests ADD CONSTRAINT setup_requests_ended_check
            CHECK (ended IN ('expired', 'replaced', 'withdrawn'));
    """)
