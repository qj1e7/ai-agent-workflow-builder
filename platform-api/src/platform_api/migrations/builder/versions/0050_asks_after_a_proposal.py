from alembic import op

revision = "0050"
down_revision = "0049"

WORK_OUT_AGAIN = (
    "UPDATE builder.deploys SET asks = NULL WHERE asks IS NOT NULL AND state IN ('pressed',"
    " 'waiting', 'approved', 'approval_off', 'moved', 'tested', 'on', 'carried') AND EXISTS"
    " (SELECT 1 FROM jsonb_each(asks) AS step WHERE NOT step.value ? 'after_a_proposal')"
)


def upgrade() -> None:
    # Walk 9, major M1: an Ask an Approver step with no proposal before it asks about its items
    # on each run. A record's steps say whether a proposal comes before each one only from now,
    # and one that doesn't say asks. So a record whose steps don't say forgets them, and the
    # deploys' worker works them out again from the version within a few seconds, as for a record
    # from before DG-ASK. Until then a run that reaches one of its steps stops there, and nothing
    # after the step runs.
    op.execute(WORK_OUT_AGAIN)


def downgrade() -> None:
    # Code from before reads the steps the worker worked out and leaves the new key alone.
    pass
