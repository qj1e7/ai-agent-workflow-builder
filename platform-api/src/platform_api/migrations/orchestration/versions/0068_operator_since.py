"""When each person last became an Operator on the People list. A schedule is held while its
owner isn't one, so its missed runs count only from then. Someone already an Operator goes by when
they were added, as nothing earlier says when a hold of theirs ended."""

from alembic import op

revision = "0068"
down_revision = "0067"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE orchestration.people ADD COLUMN operator_since timestamptz;
        UPDATE orchestration.people SET operator_since = added_at
        WHERE is_operator AND removed_at IS NULL;
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE orchestration.people DROP COLUMN operator_since")
