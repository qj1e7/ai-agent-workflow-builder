from alembic import op

revision = "0037"
down_revision = "0036"

GOING = "'pressed', 'waiting', 'approved', 'approval_off', 'moved', 'tested'"
BACKFILL = """
        WITH made AS (
        INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,
            approval, approved_by, version, n8n_workflow_id, n8n_version_id, settings, run_digest)
        SELECT 'dep_' || u.use_case_id || '_v' || v.version, u.use_case_id, 'on',
            coalesce(v.published_by, u.owner), v.created_at,
            CASE WHEN yes.by IS NULL THEN 'before_adr_0061' ELSE 'asked' END, yes.by,
            v.version, u.n8n_workflow_id, v.n8n_version_id,
            coalesce(v.document -> 'settings', '{}'::jsonb), v.digest
        FROM builder.use_cases u
        JOIN builder.use_case_versions v ON v.use_case_id = u.use_case_id
        LEFT JOIN LATERAL (
            SELECT d.by FROM orchestration.setup_decisions d
            WHERE d.verdict = 'approve' AND d.approval_id IN (
                SELECT w.set_up_approval FROM builder.drafted_workflows w
                WHERE w.use_case_id = u.use_case_id AND w.set_up_at IS NOT NULL
                    AND v.version = 1
                UNION ALL
                SELECT c.approval_id FROM builder.changes c
                WHERE c.use_case_id = u.use_case_id AND c.live_version = v.version
                UNION ALL
                SELECT f.approval_id FROM builder.fixes f
                WHERE f.use_case_id = u.use_case_id AND f.version = v.version
            )
            ORDER BY d.at DESC, d.step_index DESC LIMIT 1
        ) yes ON true
        WHERE u.engine = 'own' AND NOT u.draft AND u.n8n_workflow_id IS NOT NULL
            AND v.n8n_version_id IS NOT NULL AND v.published_in IS NOT NULL
            AND (v.made IS NULL OR v.made NOT IN ('published_in_n8n', 'settings_changed_in_n8n'))
        ON CONFLICT DO NOTHING
        RETURNING deploy_id, pressed_by, pressed_at
        )
        INSERT INTO builder.deploy_steps (deploy_id, state, by, at, migration)
            SELECT deploy_id, 'on', pressed_by, pressed_at, 'builder 0037' FROM made;
"""
"""Each version n8n published of a workflow that was turned on, as a record in state on, with
its log row. Its own statement, so a test can run the rule again on rows it made. A version
that has a record that counts gets none (deploys_one_record_per_version)."""
PRESSED_AGAIN = """
        WITH made AS (
        INSERT INTO builder.deploys (deploy_id, use_case_id, drafted_id, revision, digest, state,
            pressed_by, pressed_at, approval, next_at)
        SELECT 'dep_' || w.drafted_id || '_r' || r.revision, w.use_case_id, w.drafted_id,
            r.revision, r.digest, 'pressed', r.sent_by, now(), 'asked', now()
        FROM builder.drafted_workflows w
        JOIN LATERAL (
            SELECT q.* FROM orchestration.setup_requests q WHERE q.drafted_id = w.drafted_id
            ORDER BY q.created_at DESC, q.approval_id DESC LIMIT 1
        ) r ON true
        WHERE w.set_up_at IS NULL AND w.discarded_at IS NULL AND r.ended = 'replaced'
            AND NOT EXISTS (
                SELECT 1 FROM orchestration.setup_decisions d
                WHERE d.approval_id = r.approval_id AND d.verdict = 'decline'
            )
            AND (
                SELECT count(*) FROM orchestration.setup_decisions d
                WHERE d.approval_id = r.approval_id
            ) < jsonb_array_length(r.policy)
            AND r.revision = (
                SELECT max(x.revision) FROM builder.drafted_revisions x
                WHERE x.drafted_id = w.drafted_id
            )
            AND EXISTS (
                SELECT 1 FROM builder.drafted_revisions x
                WHERE x.drafted_id = w.drafted_id AND x.revision = r.revision
                    AND x.state = 'drafted' AND x.digest = r.digest
            )
        ON CONFLICT DO NOTHING
        RETURNING deploy_id, pressed_by, pressed_at
        )
        INSERT INTO builder.deploy_steps (deploy_id, state, by, at, migration)
            SELECT deploy_id, 'pressed', pressed_by, pressed_at, 'builder 0037' FROM made;
"""


def upgrade() -> None:
    # Deploy to live (ADR 0061): one row for each press, each live version from before it, and,
    # from DG7, each carry. The press goes pressed, then waiting for an Approver or approval_off,
    # then approved, moved into the platform's n8n, tested and on, or it ends test_failed, failed,
    # declined, withdrawn or expired. A record counts as deployed once it is on.
    #
    # Each record keeps what an Approver decides on and what a run is checked against: the
    # version's digest (what an approval binds), who pressed, who approved or that approval was off
    # and who turned it off, n8n's workflow and version ids and the settings it was deployed with
    # (spike DG-S2: n8n's version id and the settings say what runs, as n8n fills defaults into
    # what it runs), the run digest of the version as the platform stored it, each system's
    # address and account, and, for each write, whether every path to it passes an Ask an
    # Approver step. systems and writes are null until the worker works them out from the stored
    # version, as for a record this migration writes. next_at, attempt, gave_up_at and error drive
    # the worker, which does each step once and again after a restart.
    #
    # deploy_steps is the deploy's log: each state it reached, when, and who, or null for the
    # platform's own step, and each press, as a press may try a deploy that gave up again.
    # migration names the migration that wrote a row in that person's name, and is null for a
    # step the platform took as it ran.
    #
    # The backfill: each version n8n published of a workflow that was turned on (On, Paused,
    # Changed outside, or deleted from one of those) is a record in state on, with its publisher
    # as the one who pressed, and the Approver of its set-up, change or fix where one approved it,
    # else before_adr_0061. A Draft gets none, so it goes through Deploy to live. A use case's
    # version has one record that counts at most.
    #
    # A drafted workflow whose request orchestration 0035 ended as replaced is pressed again in
    # its sender's name, asking an Approver whatever the switch says, since the sender asked for
    # one. Each row either insert makes is logged in the person's name as this migration's. Both
    # inserts skip a row already there, so running this again changes nothing.
    op.execute(f"""
        CREATE TABLE builder.deploys (
            deploy_id text PRIMARY KEY,
            use_case_id text NOT NULL,
            drafted_id text,
            revision integer,
            digest text,
            state text NOT NULL CHECK (state IN (
                'pressed', 'waiting', 'approved', 'approval_off', 'moved', 'tested', 'on',
                'test_failed', 'failed', 'declined', 'withdrawn', 'expired'
            )),
            pressed_by text NOT NULL,
            pressed_at timestamptz NOT NULL,
            approval text NOT NULL CHECK (approval IN ('asked', 'off', 'before_adr_0061')),
            approval_id text,
            approved_by text,
            approval_off_by text,
            approval_off_at timestamptz,
            version integer,
            n8n_workflow_id text,
            n8n_version_id text,
            settings jsonb,
            run_digest text,
            systems jsonb CHECK (jsonb_typeof(systems) = 'array'),
            writes jsonb CHECK (jsonb_typeof(writes) = 'array'),
            test_run_id text,
            words text,
            next_at timestamptz,
            attempt integer NOT NULL DEFAULT 0,
            gave_up_at timestamptz,
            error text,
            CONSTRAINT deploys_off_names_who
                CHECK ((approval = 'off') = (approval_off_by IS NOT NULL)
                    AND (approval_off_by IS NULL) = (approval_off_at IS NULL)),
            CONSTRAINT deploys_approved_names_who
                CHECK (approval <> 'asked' OR state NOT IN ('approved', 'moved', 'tested', 'on')
                    OR approved_by IS NOT NULL),
            CONSTRAINT deploys_moved_names_its_version
                CHECK (state NOT IN ('moved', 'tested', 'on')
                    OR (version IS NOT NULL AND n8n_version_id IS NOT NULL))
        );
        CREATE UNIQUE INDEX deploys_one_going ON builder.deploys (use_case_id)
            WHERE state IN ({GOING});
        CREATE UNIQUE INDEX deploys_one_record_per_version ON builder.deploys (use_case_id, version)
            WHERE state = 'on';
        CREATE INDEX deploys_of_use_case ON builder.deploys (use_case_id, pressed_at DESC);
        CREATE INDEX deploys_due ON builder.deploys (next_at)
            WHERE next_at IS NOT NULL AND gave_up_at IS NULL;

        CREATE TABLE builder.deploy_steps (
            deploy_id text NOT NULL REFERENCES builder.deploys (deploy_id),
            state text NOT NULL,
            by text,
            at timestamptz NOT NULL,
            migration text,
            PRIMARY KEY (deploy_id, state, at)
        );
        CREATE UNIQUE INDEX deploy_steps_once ON builder.deploy_steps (deploy_id, state)
            WHERE state <> 'pressed';

        GRANT SELECT, INSERT, UPDATE ON builder.deploys TO wab_builder;
        GRANT SELECT, INSERT ON builder.deploy_steps TO wab_builder;
    """)
    op.execute(BACKFILL)
    op.execute(PRESSED_AGAIN)


def downgrade() -> None:
    op.execute("""
        DROP TABLE builder.deploy_steps;
        DROP TABLE builder.deploys;
    """)
