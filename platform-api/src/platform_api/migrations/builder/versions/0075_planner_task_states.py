from alembic import op

revision = "0075"
down_revision = "0074"


def upgrade() -> None:
    # The Planner's task state for one chat (ADR 0083, decisions 1 and 2, proposed), kept only
    # with PLANNER_TASK_STATE on. The next typed turn in the chat follows on from it, in place of
    # the turn before the Portal sends, so a client can't forge that turn.
    #
    # One row for each signed-in person, the person they act as (ADR 0069, section 5; the same
    # person when they act as nobody) and the Portal's chat id. It holds only what the next turn
    # needs: the request the last answer was read from (the composed request, or the typed
    # words), that answer's kind, the one software it named, the stable ids of the workflows it
    # offered to pick from (C06), and its words when it asked or answered in words, as a pending
    # question. Never a prompt, and never a record read from a system.
    #
    # version goes up with each change, so an answer for an older version changes nothing.
    # last_message_at is when the message that made it came in. Two hours after it the row is read
    # as none, and the next turn of the same person deletes it.
    op.execute("""
        CREATE TABLE builder.planner_task_states (
            person text NOT NULL,
            acting_as text NOT NULL,
            chat text NOT NULL,
            request text NOT NULL CHECK (length(request) BETWEEN 1 AND 2000),
            kind text NOT NULL CHECK (length(kind) BETWEEN 1 AND 40),
            software text CHECK (length(software) BETWEEN 1 AND 80),
            offered text[] NOT NULL DEFAULT '{}' CHECK (cardinality(offered) <= 4),
            answer text CHECK (length(answer) BETWEEN 1 AND 600),
            version integer NOT NULL CHECK (version >= 1),
            last_message_at timestamptz NOT NULL,
            PRIMARY KEY (person, acting_as, chat)
        );
        GRANT SELECT, INSERT, UPDATE, DELETE ON builder.planner_task_states TO wab_builder;
    """)


def downgrade() -> None:
    """The chats' task states are short-lived, so going back drops them. Each chat then follows
    on from the turn before the Portal sends, as before."""
    op.execute("DROP TABLE builder.planner_task_states")
