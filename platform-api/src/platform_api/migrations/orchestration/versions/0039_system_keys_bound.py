from alembic import op

revision = "0039"
down_revision = "0038"


def upgrade() -> None:
    # Whether n8n holds a System key to its system's own host, by the key's allowed domains, as
    # the platform made it (the Fable review of DG9, M3). Only a bound key goes to a block outside
    # its own system's blocks, such as HTTP Request, since n8n would send an unbound one wherever
    # that block points. A key made before this is unbound until the sweep makes it again.
    op.execute(
        "ALTER TABLE orchestration.system_keys ADD COLUMN bound boolean NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE orchestration.system_keys DROP COLUMN bound")
