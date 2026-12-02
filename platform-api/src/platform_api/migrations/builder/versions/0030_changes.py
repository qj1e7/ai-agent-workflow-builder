from alembic import op

revision = "0030"
down_revision = "0029"

MADE = (
    "made IN ('published_in_n8n', 'settings_changed_in_n8n', 'rolled_back', 'yes_put_back',"
    " 'moved_to_n8n', 'fixed'{more})"
)


def upgrade() -> None:
    # A change to a live workflow, made in the sandbox n8n (ADR 0058, decision 5 and point 5). One
    # row for each, keyed by our own id, which its set-up approval is keyed by too.
    #
    # base_version and base_digest are the version in use when the copy was made, and the copy's
    # id in the sandbox n8n is copy_id. read_back_at is when Done read the copy back: document is
    # the candidate with the platform's settings and keys put back, digest its digest, grade and
    # findings the safety checker's. sent_at and approval_id are when it went for approval, and
    # approved_at when the yes came. tried_at and test_run_id are the test run beside the live
    # version, which writes nothing, test_draft n8n's draft it tried. live_at and live_version
    # are when it went live and as which version, stays_paused that a paused workflow kept paused.
    # test_failed_at and problem say the test run didn't pass, or why it couldn't go live.
    # ended_why says why a change stopped counting: declined (with the Approver's reason),
    # expired, stale (a new version came first) or abandoned (someone discarded it). The copy is
    # removed once the change is over, and copy_removed_at says it went.
    #
    # One open change for each workflow at a time: the unique index holds it.
    op.execute(f"""
        CREATE TABLE builder.changes (
            change_id text PRIMARY KEY,
            use_case_id text NOT NULL REFERENCES builder.use_cases (use_case_id),
            name text NOT NULL,
            base_version integer NOT NULL,
            base_digest text NOT NULL,
            opened_by text NOT NULL,
            opened_at timestamptz NOT NULL,
            copy_id text NOT NULL,
            document jsonb,
            digest text,
            grade text,
            findings jsonb,
            read_back_at timestamptz,
            sent_by text,
            sent_at timestamptz,
            approval_id text,
            approved_at timestamptz,
            tried_at timestamptz,
            test_run_id text,
            test_draft text,
            live_at timestamptz,
            live_version integer,
            stays_paused boolean NOT NULL DEFAULT false,
            test_failed_at timestamptz,
            problem text,
            ended_at timestamptz,
            ended_why text CHECK (ended_why IN ('declined', 'expired', 'stale', 'abandoned')),
            reason text,
            copy_removed_at timestamptz,
            CONSTRAINT changes_read_back_whole CHECK (
                (read_back_at IS NULL) = (document IS NULL)
                AND (document IS NULL) = (digest IS NULL)
                AND (digest IS NULL) = (grade IS NULL)
                AND (grade IS NULL) = (findings IS NULL)
            ),
            CONSTRAINT changes_sent_whole CHECK (
                (sent_at IS NULL) = (sent_by IS NULL)
                AND (sent_by IS NULL) = (approval_id IS NULL)
            ),
            CONSTRAINT changes_in_order CHECK (
                (sent_at IS NULL OR read_back_at IS NOT NULL)
                AND (approved_at IS NULL OR sent_at IS NOT NULL)
                AND (tried_at IS NULL OR approved_at IS NOT NULL)
            ),
            CONSTRAINT changes_live_was_tried CHECK (
                (live_at IS NULL) = (live_version IS NULL)
                AND (live_at IS NULL OR test_run_id IS NOT NULL)
            ),
            CONSTRAINT changes_ended_says_why CHECK ((ended_at IS NULL) = (ended_why IS NULL))
        );
        CREATE UNIQUE INDEX changes_one_open ON builder.changes (use_case_id)
            WHERE ended_at IS NULL AND live_at IS NULL AND test_failed_at IS NULL;
        CREATE INDEX changes_use_case ON builder.changes (use_case_id, opened_at DESC);
        GRANT SELECT, INSERT, UPDATE ON builder.changes TO wab_builder;

        ALTER TABLE builder.use_case_versions
            DROP CONSTRAINT use_case_versions_made_check,
            ADD CONSTRAINT use_case_versions_made_check CHECK ({MADE.format(more=", 'changed'")});
    """)


def downgrade() -> None:
    op.execute(f"""
        DROP TABLE builder.changes;
        ALTER TABLE builder.use_case_versions
            DROP CONSTRAINT use_case_versions_made_check,
            ADD CONSTRAINT use_case_versions_made_check CHECK ({MADE.format(more="")});
    """)
