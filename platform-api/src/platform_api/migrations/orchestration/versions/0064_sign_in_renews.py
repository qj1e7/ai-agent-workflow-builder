from alembic import op

revision = "0064"
down_revision = "0063"


def upgrade() -> None:
    # Tells one sign-in from the next, as a renewal changes what is sealed. And when a renewal was
    # asked for whose answer isn't kept yet, so it is asked again soon (ADR 0071, section 1, point
    # 5).
    op.execute(
        """
        ALTER TABLE orchestration.system_sign_ins
            ADD COLUMN sign_in_id text NOT NULL DEFAULT md5(random()::text),
            ADD COLUMN renewing_at timestamptz;
        ALTER TABLE orchestration.system_sign_ins ALTER COLUMN sign_in_id DROP DEFAULT;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE orchestration.system_sign_ins
            DROP COLUMN sign_in_id,
            DROP COLUMN renewing_at;
        """
    )
