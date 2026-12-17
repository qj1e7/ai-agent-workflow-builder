from alembic import op

revision = "0057"
down_revision = "0056"


def upgrade() -> None:
    # `loaded_at` moves at each bootstrap. This one stays, so a daily check that never runs is late
    # 26 hours after the platform began, however often it is deployed (ADR 0073).
    op.execute("""
        ALTER TABLE orchestration.engine_status ADD COLUMN first_loaded_at timestamptz;
        UPDATE orchestration.engine_status SET first_loaded_at = loaded_at;
        ALTER TABLE orchestration.engine_status
            ALTER COLUMN first_loaded_at SET DEFAULT now(),
            ALTER COLUMN first_loaded_at SET NOT NULL;
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE orchestration.engine_status DROP COLUMN first_loaded_at")
