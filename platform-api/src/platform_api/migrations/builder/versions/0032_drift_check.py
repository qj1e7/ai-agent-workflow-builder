from alembic import op

revision = "0032"
down_revision = "0031"


def upgrade() -> None:
    # digest: the version as n8n runs it, recorded when the platform writes it to its n8n. The
    # versions sweep compares what n8n runs with it (ADR 0058, decision 5). Null until the next
    # sweep records it from the platform's own record of the version, for one written before this.
    #
    # changed_outside_at, changed_outside: the workflow was changed in the platform's n8n outside
    # the platform, so the sweep turned it off. changed_outside is what changed, in plain words.
    # Only a change through the sandbox, and an Approver's yes, clears it.
    #
    # use_case_moves keeps the sweep's turn-off beside the pauses and resumes people make. The
    # platform made it, so it names nobody, and it keeps what changed.
    op.execute("""
        ALTER TABLE builder.use_case_versions ADD COLUMN digest text;

        ALTER TABLE builder.use_cases
            ADD COLUMN changed_outside_at timestamptz,
            ADD COLUMN changed_outside jsonb,
            ADD CONSTRAINT use_cases_changed_outside_whole
                CHECK ((changed_outside_at IS NULL) = (changed_outside IS NULL));

        ALTER TABLE builder.use_case_moves
            DROP CONSTRAINT use_case_moves_move_check,
            ADD CONSTRAINT use_case_moves_move_check
                CHECK (move IN ('pause', 'resume', 'changed_outside')),
            ALTER COLUMN moved_by DROP NOT NULL,
            ALTER COLUMN via DROP NOT NULL,
            ADD COLUMN changes jsonb,
            ADD CONSTRAINT use_case_moves_by_a_person_or_the_sweep
                CHECK ((move = 'changed_outside')
                    = (moved_by IS NULL AND via IS NULL AND changes IS NOT NULL));
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM builder.use_case_moves WHERE move = 'changed_outside';
        ALTER TABLE builder.use_case_moves
            DROP CONSTRAINT use_case_moves_by_a_person_or_the_sweep,
            DROP COLUMN changes,
            ALTER COLUMN via SET NOT NULL,
            ALTER COLUMN moved_by SET NOT NULL,
            DROP CONSTRAINT use_case_moves_move_check,
            ADD CONSTRAINT use_case_moves_move_check CHECK (move IN ('pause', 'resume'));

        ALTER TABLE builder.use_cases
            DROP CONSTRAINT use_cases_changed_outside_whole,
            DROP COLUMN changed_outside,
            DROP COLUMN changed_outside_at;

        ALTER TABLE builder.use_case_versions DROP COLUMN digest;
    """)
