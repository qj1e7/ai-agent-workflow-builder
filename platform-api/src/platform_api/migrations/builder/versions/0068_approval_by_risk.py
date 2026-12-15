from alembic import op

revision = "0068"
down_revision = "0067"

BEFORE = (
    "'pressed', 'waiting', 'approved', 'approval_off', 'moved', 'tested', 'on', 'carried',"
    " 'test_failed', 'failed', 'declined', 'withdrawn', 'expired'"
)
GOING = "'pressed', 'waiting', 'approved', 'approval_off', 'moved', 'tested'"


def upgrade() -> None:
    # ADR 0070, sections 1 and 6: each press keeps the approval control's choice, the version's
    # level and why, and whether nobody had to approve it. `reasons` takes high_risk's place: it
    # says why a version is Normal too. A record from before has a level only when it was high.
    op.execute(f"""
        ALTER TABLE builder.deploys RENAME COLUMN high_risk TO reasons;
        ALTER TABLE builder.deploys
            ADD COLUMN choice text
                CHECK (choice IN ('always_ask', 'ask_by_risk', 'off')),
            ADD COLUMN level text
                CHECK (level IN ('reads_and_reports', 'normal', 'high')),
            DROP CONSTRAINT deploys_state_check,
            ADD CONSTRAINT deploys_state_check
                CHECK (state IN ({BEFORE}, 'approval_not_needed')),
            DROP CONSTRAINT deploys_approval_check,
            ADD CONSTRAINT deploys_approval_check
                CHECK (approval IN ('asked', 'off', 'not_needed', 'before_adr_0061'));
        UPDATE builder.deploys SET level = 'high'
            WHERE reasons IS NOT NULL AND jsonb_array_length(reasons) > 0;
        -- Nobody had to approve it only under Ask by risk, and only as it reads and reports.
        ALTER TABLE builder.deploys ADD CONSTRAINT deploys_not_needed_only_reads
            CHECK (approval <> 'not_needed'
                OR (choice = 'ask_by_risk' AND level = 'reads_and_reports') IS TRUE);
        DROP INDEX builder.deploys_one_going;
        CREATE UNIQUE INDEX deploys_one_going ON builder.deploys (use_case_id)
            WHERE state IN ({GOING}, 'approval_not_needed');
    """)


def downgrade() -> None:
    # A press nobody had to approve that is still on its way ends, and one that went live reads
    # as one from before Deploy to live: no Approver is on record for it. The same press's steps
    # keep their names.
    op.execute(f"""
        ALTER TABLE builder.deploys DROP CONSTRAINT deploys_not_needed_only_reads;
        UPDATE builder.deploys SET state = 'withdrawn', next_at = NULL
            WHERE state = 'approval_not_needed';
        UPDATE builder.deploys SET approval = 'before_adr_0061' WHERE approval = 'not_needed';
        UPDATE builder.deploys SET reasons = '[]'::jsonb
            WHERE reasons IS NOT NULL AND level IS DISTINCT FROM 'high';
        DROP INDEX builder.deploys_one_going;
        CREATE UNIQUE INDEX deploys_one_going ON builder.deploys (use_case_id)
            WHERE state IN ({GOING});
        ALTER TABLE builder.deploys
            DROP CONSTRAINT deploys_state_check,
            ADD CONSTRAINT deploys_state_check CHECK (state IN ({BEFORE})),
            DROP CONSTRAINT deploys_approval_check,
            ADD CONSTRAINT deploys_approval_check
                CHECK (approval IN ('asked', 'off', 'before_adr_0061')),
            DROP COLUMN choice,
            DROP COLUMN level;
        ALTER TABLE builder.deploys RENAME COLUMN reasons TO high_risk;
    """)
