from alembic import op

revision = "0056"
down_revision = "0055"


def upgrade() -> None:
    # The reminders of a request nobody answered (ADR 0076, section 8), a run's or a deploy's. One
    # row for each: the step, the end the request had when its times were worked out, which of the
    # two it is and when it is due. `queued_at` is set once, so each is queued once. `came_of`
    # says whether Teams took it, with who it named and where it went.
    #
    # A deploy's reminder is a deploy job, so the jobs' key gains the step and the moment. Every
    # other job keeps step 0 and no moment, so there is still one of each kind for a request.
    # `asked_again_at` is when a request came to need one more Approver and got two working days
    # again, which starts its reminders again.
    #
    # The practice Teams copy keeps a reminder as a message of its own. It has no approval_id,
    # as the message that asked is the one that is edited.
    op.execute("""
        CREATE TABLE orchestration.reminders (
            approval_id text NOT NULL,
            step_index integer NOT NULL,
            ends_at timestamptz NOT NULL,
            moment text NOT NULL CHECK (moment IN ('first', 'last')),
            due_at timestamptz NOT NULL,
            queued_at timestamptz,
            came_of text CHECK (came_of IN ('sent', 'dropped', 'gave_up')),
            came_of_at timestamptz,
            named jsonb,
            channel text,
            PRIMARY KEY (approval_id, step_index, ends_at, moment),
            CONSTRAINT reminders_came_of_has_its_time
                CHECK ((came_of IS NULL) = (came_of_at IS NULL))
        );
        GRANT SELECT, INSERT, UPDATE ON orchestration.reminders TO wab_orchestration;

        ALTER TABLE orchestration.setup_requests ADD COLUMN asked_again_at timestamptz;

        ALTER TABLE orchestration.setup_jobs
            ADD COLUMN step_index integer NOT NULL DEFAULT 0,
            ADD COLUMN moment text NOT NULL DEFAULT '',
            DROP CONSTRAINT setup_jobs_kind_check,
            ADD CONSTRAINT setup_jobs_kind_check
                CHECK (kind IN ('announce', 'outcome', 'set_up', 'remind')),
            DROP CONSTRAINT setup_jobs_pkey,
            ADD PRIMARY KEY (approval_id, kind, step_index, moment);
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM orchestration.setup_jobs WHERE kind = 'remind';
        ALTER TABLE orchestration.setup_jobs
            DROP CONSTRAINT setup_jobs_pkey,
            ADD PRIMARY KEY (approval_id, kind),
            DROP CONSTRAINT setup_jobs_kind_check,
            ADD CONSTRAINT setup_jobs_kind_check
                CHECK (kind IN ('announce', 'outcome', 'set_up')),
            DROP COLUMN step_index,
            DROP COLUMN moment;
        ALTER TABLE orchestration.setup_requests DROP COLUMN asked_again_at;
        DROP TABLE orchestration.reminders;
    """)
