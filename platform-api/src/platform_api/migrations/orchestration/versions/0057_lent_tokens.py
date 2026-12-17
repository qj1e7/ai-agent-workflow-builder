from alembic import op

revision = "0057"
down_revision = "0056"


def upgrade() -> None:
    # n8n is lent a system's newest access token (ADR 0071, build step 3). refused says why the
    # provider last refused the sign-in, so the token kept from before goes nowhere. lent_ends_at
    # is when the token n8n holds ends. It sits with the key, since a lend never waits for the
    # sign-in's row, which a copy locks while it asks the provider.
    op.execute("""
        ALTER TABLE orchestration.system_sign_ins ADD COLUMN refused text;
        ALTER TABLE orchestration.system_keys ADD COLUMN lent_ends_at timestamptz;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE orchestration.system_keys DROP COLUMN lent_ends_at;
        ALTER TABLE orchestration.system_sign_ins DROP COLUMN refused;
    """)
