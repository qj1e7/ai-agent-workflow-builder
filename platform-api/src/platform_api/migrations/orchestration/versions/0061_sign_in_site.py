from alembic import op

revision = "0061"
down_revision = "0060"


def upgrade() -> None:
    # The provider's own id of the site a sign-in is for, which its API addresses name (ADR 0071,
    # build step 7). Null until the sign-in's next test.
    op.execute("ALTER TABLE orchestration.system_sign_ins ADD COLUMN site_id text")


def downgrade() -> None:
    op.execute("ALTER TABLE orchestration.system_sign_ins DROP COLUMN site_id")
