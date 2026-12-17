from alembic import op

revision = "0054"
down_revision = "0053"


def upgrade() -> None:
    # A Confluence the company hosts knows its user by an id, which `account` holds and deploy
    # records compare. The name beside it is for people to read, and may change (ADR 0078).
    op.execute("ALTER TABLE orchestration.system_keys ADD COLUMN account_name text")


def downgrade() -> None:
    op.execute("""
        DELETE FROM orchestration.system_keys WHERE system = 'confluence';
        ALTER TABLE orchestration.system_keys DROP COLUMN account_name;
    """)
