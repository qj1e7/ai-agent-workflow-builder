from alembic import op

revision = "0056"
down_revision = "0055"


def upgrade() -> None:
    # A system that signs in, such as Confluence Cloud with a service account (ADR 0071). Its row
    # in system_keys says where it points and whether it works, as any system's does, and holds no
    # secret. The sign-in's own row holds what platform-api signs in with and the newest access
    # token, each sealed under SETTINGS_ENCRYPTION_KEY. A copy of platform-api holds this row's
    # lock while it asks the provider for a token.
    op.execute("""
        ALTER TABLE orchestration.system_keys
            DROP CONSTRAINT system_keys_source,
            ADD CONSTRAINT system_keys_source
                CHECK (source IN ('settings', 'operator', 'sign_in'));
        CREATE TABLE orchestration.system_sign_ins (
            key_id text PRIMARY KEY REFERENCES orchestration.system_keys (id) ON DELETE CASCADE,
            sealed text NOT NULL,
            scopes text[] NOT NULL,
            token_sealed text NOT NULL,
            token_got_at timestamptz NOT NULL,
            token_ends_at timestamptz NOT NULL
        );
        GRANT SELECT, INSERT, UPDATE, DELETE
            ON orchestration.system_sign_ins TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE orchestration.system_sign_ins;
        DELETE FROM orchestration.system_keys WHERE source = 'sign_in';
        ALTER TABLE orchestration.system_keys
            DROP CONSTRAINT system_keys_source,
            ADD CONSTRAINT system_keys_source CHECK (source IN ('settings', 'operator'));
    """)
