from alembic import op

revision = "0042"
down_revision = "0041"


def upgrade() -> None:
    # When the sweep stopped looking for the execution of a start no execution used: n8n, read
    # after Start from the Portal could no longer take it, held none. Until then the sweep looks,
    # whatever its run did meanwhile, so an outage hides no execution from the version check (the
    # Fable review of W9b, finding 2).
    op.execute("ALTER TABLE orchestration.starts ADD COLUMN lapsed_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE orchestration.starts DROP COLUMN lapsed_at")
