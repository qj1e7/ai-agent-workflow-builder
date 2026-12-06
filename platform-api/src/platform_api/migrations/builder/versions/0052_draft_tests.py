from alembic import op

revision = "0052"
down_revision = "0051"


def upgrade() -> None:
    # ADR 0061, amended 6 Dec 2026: an Operator may test-run a new workflow's draft again after its
    # deploy's test run failed. Each press keeps one record, bound to its run by the run's id. The
    # record names the failed deploy and what that deploy moved into the platform's n8n: the n8n
    # workflow and version, its run digest and settings, and the pins checked at the press. A
    # record ends once, with why, and never counts again. At most one record of a workflow is
    # open, held by the database.
    op.execute("""
        CREATE TABLE builder.draft_tests (
            test_id text PRIMARY KEY,
            use_case_id text NOT NULL,
            deploy_id text NOT NULL REFERENCES builder.deploys (deploy_id),
            n8n_workflow_id text NOT NULL,
            n8n_version_id text NOT NULL,
            run_digest text NOT NULL,
            settings jsonb NOT NULL,
            pins text,
            pressed_by text NOT NULL,
            pressed_at timestamptz NOT NULL,
            run_id text UNIQUE,
            ended_at timestamptz,
            ended_why text,
            CONSTRAINT draft_tests_end_says_why
                CHECK ((ended_at IS NULL) = (ended_why IS NULL))
        );
        CREATE UNIQUE INDEX draft_tests_one_open ON builder.draft_tests (use_case_id)
            WHERE ended_at IS NULL;
        CREATE INDEX draft_tests_of_version ON builder.draft_tests (n8n_workflow_id, n8n_version_id)
            WHERE ended_at IS NULL;
        GRANT SELECT, INSERT, UPDATE ON builder.draft_tests TO wab_builder;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE builder.draft_tests")
