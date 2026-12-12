from alembic import op

revision = "0058"
down_revision = "0057"


def upgrade() -> None:
    # A refinement that ended with nothing kept holds its version until the practice result it
    # worked from is tried again because it was outdated: graded on facts that changed since, as
    # when the grader's rule or an agent's tools change (browser check of 025bc0203). A plain
    # Test run of the same version never releases it, so nobody loops paid refinements on one
    # version (security review of 56447e2b3). 0057's replaced_at and its indexes stay as they
    # are: they mark a refinement released so when the next one starts.
    #
    # regraded_at is when the digest's try last began again for that reason, set only by the
    # re-run of an outdated result. Test run and Try again leave it as it was.
    op.execute("ALTER TABLE builder.simulations ADD COLUMN regraded_at timestamptz;")


def downgrade() -> None:
    op.execute("ALTER TABLE builder.simulations DROP COLUMN regraded_at;")
