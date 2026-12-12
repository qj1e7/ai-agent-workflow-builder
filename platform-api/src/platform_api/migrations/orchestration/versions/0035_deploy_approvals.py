from alembic import op

revision = "0035"
down_revision = "0034"


def upgrade() -> None:
    # Deploy to live (ADR 0061): a yes to a drafted workflow now turns it on, where a set-up
    # approval's yes left it off. Every drafted workflow's request still waiting, one-step, or
    # two-step with only its first yes, ends as replaced, and its Teams card is told so. builder
    # 0037 presses Deploy to live again for the same revision and digest in the sender's name, so
    # the worker sends a deploy approval that says what the yes now does. A change's and a fix's
    # requests keep waiting (DEPLOY-GATE-PLAN, Appendix E): their ids don't start with dw_. Only
    # rows still waiting change, so running it again changes nothing.
    op.execute("""
        WITH ended AS (
            UPDATE orchestration.setup_requests r SET ended = 'replaced', ended_at = now()
            WHERE r.ended IS NULL AND r.drafted_id LIKE 'dw\\_%'
                AND NOT EXISTS (
                    SELECT 1 FROM orchestration.setup_decisions d
                    WHERE d.approval_id = r.approval_id AND d.verdict = 'decline'
                )
                AND (
                    SELECT count(*) FROM orchestration.setup_decisions d
                    WHERE d.approval_id = r.approval_id
                ) < jsonb_array_length(r.policy)
            RETURNING r.approval_id
        )
        INSERT INTO orchestration.setup_jobs (approval_id, kind, next_at)
            SELECT approval_id, 'outcome', now() FROM ended
            ON CONFLICT (approval_id, kind) DO NOTHING;
    """)


def downgrade() -> None:
    # A request this ended stays ended: its deploy approval took its place.
    pass
