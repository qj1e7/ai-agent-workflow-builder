from alembic import op

revision = "0043"
down_revision = "0042"


def upgrade() -> None:
    # Each Ask an Approver step of the version a record names, by block name, with its Approver
    # count and the steps after its Yes exit in plain words (DG-ASK). The gateway reads the count
    # from here, never from the block's call. A record from before has none, so its steps ask
    # nobody until the deploys' worker works them out from the version, which leaves its systems
    # and writes as the press recorded them.
    op.execute("ALTER TABLE builder.deploys ADD COLUMN asks jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE builder.deploys DROP COLUMN asks")
