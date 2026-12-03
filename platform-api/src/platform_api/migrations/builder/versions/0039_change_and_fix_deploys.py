from alembic import op

revision = "0039"
down_revision = "0038"

APPROVER = """
    SELECT d.by FROM orchestration.setup_decisions d
    WHERE d.approval_id = {approval} AND d.verdict = 'approve'
        AND NOT EXISTS (
            SELECT 1 FROM orchestration.setup_decisions x
            WHERE x.approval_id = d.approval_id AND x.verdict = 'decline'
        )
    ORDER BY d.at DESC, d.step_index DESC LIMIT 1
"""
"""Who approved a request, when it was approved and not declined."""

CHANGES = f"""
    WITH made AS (
    INSERT INTO builder.deploys (deploy_id, use_case_id, subject_id, revision, digest, state,
        pressed_by, pressed_at, approval, approval_id, approved_by, version, n8n_workflow_id,
        n8n_version_id, settings, test_run_id, next_at)
    SELECT 'dep_' || c.change_id, c.use_case_id, c.change_id, c.base_version + 1, c.digest,
        CASE WHEN c.tried_at IS NULL THEN 'waiting' ELSE 'moved' END,
        c.sent_by, c.sent_at, 'asked', c.approval_id, yes.by,
        CASE WHEN c.tried_at IS NULL THEN NULL ELSE c.base_version + 1 END,
        CASE WHEN c.tried_at IS NULL THEN NULL ELSE u.n8n_workflow_id END,
        CASE WHEN c.tried_at IS NULL THEN NULL ELSE c.test_draft END,
        CASE WHEN c.tried_at IS NULL THEN NULL
            ELSE coalesce(c.document -> 'settings', '{{}}'::jsonb) END,
        c.test_run_id,
        CASE WHEN c.tried_at IS NULL THEN NULL ELSE now() END
    FROM builder.changes c
    JOIN builder.use_cases u ON u.use_case_id = c.use_case_id
    LEFT JOIN LATERAL ({APPROVER.format(approval="c.approval_id")}) yes ON true
    WHERE c.sent_at IS NOT NULL AND c.approval_id IS NOT NULL AND c.live_at IS NULL
        AND c.test_failed_at IS NULL AND c.ended_at IS NULL
        AND (c.tried_at IS NULL
            OR c.test_run_id IS NOT NULL AND c.test_draft IS NOT NULL AND yes.by IS NOT NULL)
    ON CONFLICT DO NOTHING
    RETURNING deploy_id, state, pressed_by, pressed_at, approved_by
    )
    INSERT INTO builder.deploy_steps (deploy_id, state, by, at, migration)
        SELECT deploy_id, 'pressed', pressed_by, pressed_at, 'builder 0039' FROM made
        UNION ALL
        SELECT deploy_id, 'waiting', NULL, pressed_at, NULL FROM made
        UNION ALL
        SELECT deploy_id, 'approved', approved_by, pressed_at, 'builder 0039' FROM made
            WHERE state = 'moved'
        UNION ALL
        SELECT deploy_id, 'moved', NULL, pressed_at, NULL FROM made WHERE state = 'moved';
"""
"""Each change sent for approval and not over: one still waiting for its request, which the
worker then follows to its answer, or one whose test run was under way, which the worker follows
to its turn on."""

FIXES = f"""
    WITH fix AS (
        SELECT f.*, yes.by AS approver, u.n8n_workflow_id,
            CASE WHEN f.test_run_id IS NOT NULL AND f.test_draft IS NOT NULL
                    AND yes.by IS NOT NULL THEN 'moved'
                WHEN yes.by IS NOT NULL THEN 'approved'
                ELSE 'waiting' END AS state
        FROM builder.fixes f
        JOIN builder.use_cases u ON u.use_case_id = f.use_case_id
        LEFT JOIN LATERAL ({APPROVER.format(approval="f.approval_id")}) yes ON true
        WHERE f.proposed_at IS NOT NULL AND f.approval_id IS NOT NULL
            AND f.dropped_at IS NULL AND f.turned_on_at IS NULL AND f.test_failed_at IS NULL
    ), made AS (
    INSERT INTO builder.deploys (deploy_id, use_case_id, subject_id, revision, digest, state,
        pressed_by, pressed_at, approval, approval_id, approved_by, version, n8n_workflow_id,
        n8n_version_id, settings, test_run_id, next_at)
    SELECT 'dep_' || f.fix_id, f.use_case_id, f.fix_id, f.version, f.digest, f.state,
        CASE WHEN f.state = 'moved' THEN coalesce(f.testing_by, f.answered_by, f.asked_by)
            ELSE coalesce(f.answered_by, f.asked_by) END,
        f.proposed_at, 'asked', f.approval_id, f.approver,
        CASE WHEN f.state = 'moved' THEN f.version END,
        CASE WHEN f.state = 'moved' THEN f.n8n_workflow_id END,
        CASE WHEN f.state = 'moved' THEN f.test_draft END,
        CASE WHEN f.state = 'moved'
            THEN coalesce(f.document -> 'settings', '{{}}'::jsonb) END,
        CASE WHEN f.state = 'moved' THEN f.test_run_id END,
        CASE WHEN f.state = 'moved' THEN now() END
    FROM fix f
    ON CONFLICT DO NOTHING
    RETURNING deploy_id, state, pressed_by, pressed_at, approved_by
    )
    INSERT INTO builder.deploy_steps (deploy_id, state, by, at, migration)
        SELECT deploy_id, 'pressed', pressed_by, pressed_at, 'builder 0039' FROM made
        UNION ALL
        SELECT deploy_id, 'waiting', NULL, pressed_at, NULL FROM made
        UNION ALL
        SELECT deploy_id, 'approved', approved_by, pressed_at, 'builder 0039' FROM made
            WHERE state <> 'waiting'
        UNION ALL
        SELECT deploy_id, 'moved', NULL, pressed_at, NULL FROM made WHERE state = 'moved';
"""
"""Each fix proposed and not over: one waiting for its request, one an Approver approved, which
waits for a press of Deploy to live as it waited for Turn back on, and one whose test run was
under way."""


def upgrade() -> None:
    # A change and a fix go live through Deploy to live (ADR 0061, DEPLOY-GATE-PLAN DG6), so a
    # deploy may be filed under a drafted workflow, a Planner layout's workflow, a change or a
    # fix: its subject. The rename is its own step here, not in 0037, so a stack that ran 0037
    # before this unit comes out the same as one that didn't.
    #
    # A change or a fix on its way when this runs keeps going, as Appendix E of the plan says. A
    # change waiting for approval keeps its request, and an approved one carries on. A fix
    # approved before this unit gets an approved record that waits for a press of Deploy to live,
    # with no new approval: the worker takes only a deploy whose next step is due, and this one
    # has none until someone presses. A fix or change whose test run was under way is moved, so
    # the worker follows its test run and turns it on. Each record is keyed by the change or fix
    # id, so running this again changes nothing.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'builder' AND table_name = 'deploys'
                    AND column_name = 'drafted_id'
            ) THEN
                ALTER TABLE builder.deploys RENAME COLUMN drafted_id TO subject_id;
            END IF;
        END $$;
    """)
    op.execute(CHANGES)
    op.execute(FIXES)


def downgrade() -> None:
    op.execute("ALTER TABLE builder.deploys RENAME COLUMN subject_id TO drafted_id")
