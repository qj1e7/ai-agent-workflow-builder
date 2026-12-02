from alembic import op

revision = "0033"
down_revision = "0032"


def upgrade() -> None:
    # put_back: an Operator put back the approved version on a workflow the drift check turned off
    # (ADR 0058, as amended 3 Dec 2026), kept beside the pauses and resumes with who did it.
    #
    # seq: the order the moves were kept in, which moved_at can't tell apart within one moment.
    # Put back asked again answers the same while it is the newest move.
    op.execute("""
        ALTER TABLE builder.use_case_moves
            DROP CONSTRAINT use_case_moves_move_check,
            ADD CONSTRAINT use_case_moves_move_check
                CHECK (move IN ('pause', 'resume', 'changed_outside', 'put_back')),
            ADD COLUMN seq bigserial NOT NULL;

        GRANT USAGE ON SEQUENCE builder.use_case_moves_seq_seq TO wab_builder;
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM builder.use_case_moves WHERE move = 'put_back';
        ALTER TABLE builder.use_case_moves
            DROP COLUMN seq,
            DROP CONSTRAINT use_case_moves_move_check,
            ADD CONSTRAINT use_case_moves_move_check
                CHECK (move IN ('pause', 'resume', 'changed_outside'));
    """)
