from alembic import op

revision = "0054"
down_revision = "0053"


def upgrade() -> None:
    # Fix it for me on a change whose test run failed (ADR 0055, amended 6 Dec 2026). The fix
    # starts from the change's version, so it names the change it came from. Its stopped version
    # is the version in use the change was made from, which the fix goes live beside. None for a
    # fix of a version that ran live.
    op.execute("""
        ALTER TABLE builder.fixes
            ADD COLUMN change_id text REFERENCES builder.changes (change_id);
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE builder.fixes DROP COLUMN change_id")
