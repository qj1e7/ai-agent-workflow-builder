from alembic import op

revision = "0077"
down_revision = "0076"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE builder.planner_task_states ADD COLUMN draft_origin_version integer;
        ALTER TABLE builder.drafted_revisions
            ADD COLUMN missing text CHECK (
                missing IS NULL OR (missing = 'booking_system' AND state = 'not_drafted')
            ),
            ADD COLUMN stage_sequence integer NOT NULL DEFAULT 0 CHECK (stage_sequence >= 0),
            ADD COLUMN stage text CHECK (
                stage IS NULL OR (
                    state = 'drafting' AND stage_sequence > 0 AND stage IN (
                        'preparing', 'reading_request', 'searching_catalogue',
                        'checking_plan', 'validating'
                    )
                )
            );
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE builder.drafted_revisions
            DROP COLUMN stage, DROP COLUMN stage_sequence, DROP COLUMN missing;
        ALTER TABLE builder.planner_task_states DROP COLUMN draft_origin_version;
    """)
