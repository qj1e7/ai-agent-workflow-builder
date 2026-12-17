from alembic import op

revision = "0070"
down_revision = "0069"


def upgrade() -> None:
    # ADR 0074, section 1: the deploy of the last approved version, as code found it at the press.
    # A press that found none keeps that too, so it never reads as a request from before this.
    op.execute("""
        ALTER TABLE builder.deploys
            ADD COLUMN last_approved text REFERENCES builder.deploys (deploy_id),
            ADD COLUMN last_approved_kept boolean NOT NULL DEFAULT false,
            ADD CONSTRAINT deploys_last_approved_kept
                CHECK (last_approved IS NULL OR last_approved_kept);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE builder.deploys
            DROP COLUMN last_approved,
            DROP COLUMN last_approved_kept;
    """)
