from alembic import op

revision = "0031"
down_revision = "0030"


def upgrade() -> None:
    # Each Operator's account in the sandbox n8n (ADR 0058, decision 3 and point 7), which the
    # simulation gateway makes by email when the person needs it. Its password link is a secret
    # until used, so it is kept sealed, and only while the account waits for its password. The
    # sandbox n8n's database is in memory, so a row is what the gateway answered last, checked
    # again a minute after, never proof that the account is still there. The platform's own n8n
    # accounts stay on people, apart.
    op.execute("""
        CREATE TABLE orchestration.sandbox_accounts (
            person_id text PRIMARY KEY REFERENCES orchestration.people (id) ON DELETE CASCADE,
            email text NOT NULL,
            n8n_user_id text NOT NULL,
            sealed_link text,
            checked_at timestamptz NOT NULL
        );

        GRANT SELECT, INSERT, UPDATE, DELETE ON orchestration.sandbox_accounts
            TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE orchestration.sandbox_accounts")
