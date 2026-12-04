from alembic import op

revision = "0048"
down_revision = "0047"

PRACTICE = "'%/practice-jira'"
ACCOUNT = "'practice@platform.invalid'"
APPROVED = "'Jira, for approved changes'"


def _set(column: str, account: str, where: str) -> None:
    op.execute(f"""
        UPDATE builder.deploys d SET {column} = (
            SELECT jsonb_agg(
                CASE WHEN s ->> 'system' = {APPROVED} AND s ->> 'address' LIKE {PRACTICE}
                    AND {where} THEN jsonb_set(s, '{{account}}', {account}) ELSE s END
                ORDER BY n)
            FROM jsonb_array_elements(d.{column}) WITH ORDINALITY AS e(s, n))
        WHERE jsonb_typeof(d.{column}) = 'array' AND EXISTS (
            SELECT 1 FROM jsonb_array_elements(d.{column}) AS s
            WHERE s ->> 'system' = {APPROVED} AND s ->> 'address' LIKE {PRACTICE} AND {where})
    """)


def upgrade() -> None:
    # Walk 4, minor 9: a record named no account for "Jira, for approved changes" on the practice
    # Jira, though the write connector signs in there as the practice account
    # (wiring.jira_account). The platform now names that account, so each record that names the
    # practice Jira with none gets it, and the sweep finds nothing moved. A real Jira's record
    # already names JIRA_EMAIL, or none for a Data Center token, and stays as it was.
    for column in ("systems", "systems_before"):
        _set(column, f"to_jsonb({ACCOUNT}::text)", "s ->> 'account' IS NULL")


def downgrade() -> None:
    # Code from before names no account there, so its sweep would find each record moved.
    for column in ("systems", "systems_before"):
        _set(column, "'null'::jsonb", f"s ->> 'account' = {ACCOUNT}")
