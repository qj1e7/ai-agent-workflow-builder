from alembic import op

revision = "0047"
down_revision = "0046"


def upgrade() -> None:
    # The Admin role (ADR 0069). Nobody holds it until FIRST_ADMINS or the dev seed names two
    # people, and platform-api refuses to start while nobody does.
    op.execute("""
        ALTER TABLE orchestration.people ADD COLUMN is_admin boolean NOT NULL DEFAULT false;
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE orchestration.people DROP COLUMN is_admin")
