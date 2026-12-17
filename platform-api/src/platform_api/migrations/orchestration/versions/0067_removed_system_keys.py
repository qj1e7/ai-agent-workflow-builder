"""What the platform keeps of a system's key an Admin removed (ADR 0080): the id n8n knew it by,
which a key added again takes, and how many times it was removed, which each deploy record names.
Neither is secret."""

from alembic import op

revision = "0067"
down_revision = "0065"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE orchestration.system_keys_removed (
            system text PRIMARY KEY,
            key_id text NOT NULL,
            removals integer NOT NULL CHECK (removals > 0)
        );
        GRANT SELECT, INSERT, UPDATE
            ON orchestration.system_keys_removed TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE orchestration.system_keys_removed")
