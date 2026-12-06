from alembic import op

revision = "0044"
down_revision = "0043"


def upgrade() -> None:
    # Teams posts on Settings, Systems (ADR 0063). One row per address an Operator saved: the
    # approval requests, the Tell posts and the team requests. The address is sealed by the vault
    # port, never kept in the clear, and never a System key, so it never reaches n8n. A row with
    # no sealed address is a Disconnect, which wins over the deploy's value. `mark` is a one-way
    # mark of the flow, and `flow_end` the last 4 characters of its id, which tell flows apart.
    #
    # `tell_flows` keeps each time the Tell flow became a flow it wasn't, so a deploy record
    # that named no flow goes by the first one connected after it (section 5). `at_upgrade` marks
    # the flow the deploy's settings gave at the first start. `teams_test_posts` holds each
    # person's last test post, so each gets one a minute. `teams_upgrade` holds when the first
    # start's upgrade was made, so it is made once.
    op.execute("""
        CREATE TABLE orchestration.teams_posts (
            kind text PRIMARY KEY CHECK (kind IN ('approvals', 'requests', 'tell')),
            sealed text,
            mark text,
            flow_end text,
            channel text,
            email_to text[] NOT NULL DEFAULT '{}',
            connected_by text,
            connected_at timestamptz,
            renewed_by text,
            renewed_at timestamptz,
            changed_by text NOT NULL,
            changed_at timestamptz NOT NULL,
            CONSTRAINT teams_posts_sealed_has_its_mark CHECK ((sealed IS NULL) = (mark IS NULL))
        );
        GRANT SELECT, INSERT, UPDATE ON orchestration.teams_posts TO wab_orchestration;

        CREATE TABLE orchestration.tell_flows (
            id bigserial PRIMARY KEY,
            mark text NOT NULL,
            flow_end text,
            connected_by text,
            connected_by_name text,
            connected_at timestamptz NOT NULL,
            at_upgrade boolean NOT NULL DEFAULT false
        );
        GRANT SELECT, INSERT ON orchestration.tell_flows TO wab_orchestration;
        GRANT USAGE, SELECT ON SEQUENCE orchestration.tell_flows_id_seq TO wab_orchestration;

        CREATE TABLE orchestration.teams_test_posts (
            user_id text PRIMARY KEY,
            at timestamptz NOT NULL
        );
        GRANT SELECT, INSERT, UPDATE ON orchestration.teams_test_posts TO wab_orchestration;

        CREATE TABLE orchestration.teams_upgrade (
            one boolean PRIMARY KEY DEFAULT true CHECK (one),
            done_at timestamptz NOT NULL
        );
        GRANT SELECT, INSERT ON orchestration.teams_upgrade TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE orchestration.teams_upgrade;
        DROP TABLE orchestration.teams_test_posts;
        DROP TABLE orchestration.tell_flows;
        DROP TABLE orchestration.teams_posts;
    """)
