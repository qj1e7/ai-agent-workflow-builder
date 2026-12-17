from alembic import op

revision = "0063"
down_revision = "0062"


def upgrade() -> None:
    # An Admin signs in to a system (ADR 0071, build step 8). sign_in_apps holds the app the team
    # registered at each provider, sealed. sign_in_attempts holds one row for each sign-in on its
    # way, by a hash of its state, until it ends or its 10 minutes pass. `sealed` is the PKCE
    # verifier while it is open, and the new tokens while it asks whether to move the system.
    # While it finishes there is nothing to hold, so a copy that stops then leaves no secret.
    op.execute("""
        CREATE TABLE orchestration.sign_in_apps (
            provider text PRIMARY KEY,
            sealed text NOT NULL,
            set_by text NOT NULL,
            set_at timestamptz NOT NULL
        );
        CREATE TABLE orchestration.sign_in_attempts (
            state_hash text PRIMARY KEY,
            provider text NOT NULL,
            system text NOT NULL,
            address text NOT NULL,
            started_by text NOT NULL,
            started_by_real text,
            state text NOT NULL CHECK (state IN ('open', 'finishing', 'asking')),
            sealed text CHECK ((sealed IS NULL) = (state = 'finishing')),
            ends_at timestamptz NOT NULL,
            UNIQUE (system, started_by)
        );
        GRANT SELECT, INSERT, UPDATE, DELETE
            ON orchestration.sign_in_apps, orchestration.sign_in_attempts TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE orchestration.sign_in_attempts;
        DROP TABLE orchestration.sign_in_apps;
    """)
