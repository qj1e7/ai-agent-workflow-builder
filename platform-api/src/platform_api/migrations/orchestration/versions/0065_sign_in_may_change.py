from alembic import op

revision = "0065"
down_revision = "0064"


def upgrade() -> None:
    # The Admin's choice of Read and change over Read, held to when the sign-in finishes (ADR
    # 0071, section 4, point 2).
    op.execute(
        "ALTER TABLE orchestration.sign_in_attempts"
        " ADD COLUMN may_change boolean NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE orchestration.sign_in_attempts DROP COLUMN may_change")
