from alembic import op

revision = "0059"
down_revision = "0058"


def upgrade() -> None:
    # ADR 0065: a deploy record keeps the id GitHub gives each repository its version reads, by
    # the name it reads, folded to lower case: {"facebook/react": {"id": 10270250}}. A null id
    # is a name that led to a repository GitHub made after the press. "now" is the name GitHub
    # answered with at a run's read, when the repository moved. NULL until the deploys' worker
    # records them, which it does for every record, old ones included, at its next round.
    op.execute("ALTER TABLE builder.deploys ADD COLUMN repositories jsonb;")


def downgrade() -> None:
    op.execute("ALTER TABLE builder.deploys DROP COLUMN repositories;")
