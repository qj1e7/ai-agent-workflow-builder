from alembic import op

revision = "0046"
down_revision = "0045"


def upgrade() -> None:
    # The live check's readings of Jira's create screens (ADR 0067, section 5). One row for each
    # account asked, project and issue type: the account is who makes the write, the writer for
    # our block or Jira's System key for n8n's, with a one-way fingerprint of its address and key,
    # never either one. Only a fits reading newer than 10 minutes is reused, and fields keeps that
    # reading's create screen. Every other state is kept with words chosen in code, never Jira's
    # own, and never reused. leased_until is the lease one replica holds while it asks Jira, so
    # the others wait for its reading. A row with no state yet is a first lease.
    op.execute("""
        CREATE TABLE orchestration.live_check_readings (
            identity text NOT NULL,
            project text NOT NULL,
            issue_type text NOT NULL,
            state text
                CHECK (state IN
                    ('fits', 'doesnt_fit', 'key_refused', 'no_answer', 'not_checked')),
            words text,
            fields jsonb,
            read_at timestamptz,
            leased_until timestamptz,
            PRIMARY KEY (identity, project, issue_type),
            CHECK ((state IS NULL) = (read_at IS NULL)),
            CHECK ((state = 'fits') = (fields IS NOT NULL))
        );

        GRANT SELECT, INSERT, UPDATE ON orchestration.live_check_readings TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE orchestration.live_check_readings")
