from alembic import op

revision = "0074"
down_revision = "0073"


def upgrade() -> None:
    # A team request's card that was sent but got no answer in time may have reached the channel,
    # so it is kept apart from one Teams refused or that never left (C18).
    op.execute("""
        ALTER TABLE builder.team_requests
            DROP CONSTRAINT team_requests_teams_post_check,
            ADD CONSTRAINT team_requests_teams_post_check CHECK (
                teams_post IN ('posting', 'posted', 'no_channel', 'failed', 'not_confirmed')
            );
    """)


def downgrade() -> None:
    """A card that may have gone reads as failed again, as it did before."""
    op.execute("""
        UPDATE builder.team_requests SET teams_post = 'failed'
            WHERE teams_post = 'not_confirmed';
        ALTER TABLE builder.team_requests
            DROP CONSTRAINT team_requests_teams_post_check,
            ADD CONSTRAINT team_requests_teams_post_check CHECK (
                teams_post IN ('posting', 'posted', 'no_channel', 'failed')
            );
    """)
