from alembic import op

revision = "0078"
down_revision = "0077"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE builder.planner_discovery (
            person text NOT NULL,
            acting_as text NOT NULL,
            chat text NOT NULL,
            plan_id text NOT NULL,
            revision integer NOT NULL CHECK (revision >= 1),
            review_id text UNIQUE,
            review_until timestamptz,
            content jsonb,
            cursor bigint NOT NULL CHECK (cursor >= 1),
            expires_at timestamptz NOT NULL,
            reply jsonb,
            PRIMARY KEY (person, acting_as, chat),
            CHECK ((review_id IS NULL) = (review_until IS NULL)),
            CHECK (review_id IS NULL OR (content IS NOT NULL AND review_until <= expires_at))
        );
        CREATE INDEX planner_discovery_expiry ON builder.planner_discovery (person, expires_at);

        CREATE TABLE builder.planner_turns (
            person text NOT NULL,
            acting_as text NOT NULL,
            chat text NOT NULL,
            turn_key text NOT NULL,
            fingerprint text NOT NULL,
            cursor bigint NOT NULL,
            PRIMARY KEY (person, acting_as, chat, turn_key),
            FOREIGN KEY (person, acting_as, chat)
                REFERENCES builder.planner_discovery (person, acting_as, chat) ON DELETE CASCADE
        );

        CREATE TABLE builder.planner_receipts (
            person text NOT NULL,
            acting_as text NOT NULL,
            chat text NOT NULL,
            plan_id text NOT NULL,
            revision integer NOT NULL CHECK (revision >= 1),
            review_id text PRIMARY KEY,
            request_key text NOT NULL,
            fingerprint text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('structured', 'general')),
            draft_id text NOT NULL UNIQUE,
            name text NOT NULL,
            pending_schedule jsonb CHECK (pending_schedule IS NULL OR kind = 'structured'),
            reviewed_effects jsonb CHECK ((reviewed_effects IS NOT NULL) = (kind = 'general')),
            created_at timestamptz NOT NULL,
            UNIQUE (person, acting_as, chat, request_key),
            UNIQUE (person, acting_as, chat, plan_id)
        );

        GRANT SELECT, INSERT, UPDATE, DELETE ON builder.planner_discovery TO wab_builder;
        GRANT SELECT, INSERT, DELETE ON builder.planner_turns TO wab_builder;
        GRANT SELECT, INSERT, UPDATE (pending_schedule) ON builder.planner_receipts TO wab_builder;
    """)


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM builder.planner_receipts WHERE pending_schedule IS NOT NULL)
            THEN RAISE EXCEPTION 'Finish pending Planner schedules before downgrading';
            END IF;
        END $$;
        DROP TABLE builder.planner_receipts;
        DROP TABLE builder.planner_turns;
        DROP TABLE builder.planner_discovery;
    """)
