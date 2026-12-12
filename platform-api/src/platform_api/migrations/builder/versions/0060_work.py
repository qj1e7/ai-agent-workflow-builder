from alembic import op

revision = "0060"
down_revision = "0059"


def upgrade() -> None:
    # I28 (ADR 0061, amended 13 Dec 2026): whose work each part of a version is, its time, each
    # block and each setting, as {"part": [{"by": ..., "in": ...}]} (builder/work.py). NULL for a
    # version kept before this, whose every author is read as an author of every part, which
    # refuses more, never less.
    op.execute("ALTER TABLE builder.use_case_versions ADD COLUMN work jsonb;")


def downgrade() -> None:
    op.execute("ALTER TABLE builder.use_case_versions DROP COLUMN work;")
