from alembic import op

revision = "0049"
down_revision = "0048"

NEW_KINDS = "('admin', 'operator', 'approval_off')"


def upgrade() -> None:
    # A second Admin confirms (ADR 0069, sections 3 and 4): a new Admin, a change to your own
    # Operator role, and turning approval off join a new Approver and a new AI model address.
    # The switch names the Admin who confirmed turning it off beside the one who asked.
    op.execute(f"""
        ALTER TABLE orchestration.confirmations DROP CONSTRAINT confirmations_kind_check;
        ALTER TABLE orchestration.confirmations ADD CONSTRAINT confirmations_kind_check
            CHECK (kind IN ('approver', 'model_address') OR kind IN {NEW_KINDS});
        ALTER TABLE orchestration.approval_switch
            ADD COLUMN confirmed_by text,
            ADD CONSTRAINT approval_switch_confirmer_needs_an_asker
                CHECK (confirmed_by IS NULL OR changed_by IS NOT NULL);
    """)
    # The switch-over (ADR 0069, section 6). Approvers and Operators confirmed and asked before,
    # and Admins do now, so every confirmation still waiting is closed and recorded as closed by
    # the deploy. Here it runs once, in the migrations' one transaction, under the People lock
    # every change to people takes. Only a waiting confirmation is closed, so running it again
    # closes nothing. A closed address's key goes with it, and someone left with no role and no
    # request is taken off the list, as when a person's request closes today.
    op.execute("""
        LOCK TABLE orchestration.people IN SHARE ROW EXCLUSIVE MODE;

        WITH closed AS (
            UPDATE orchestration.confirmations
            SET decided_by = 'deploy', decision = 'closed', decided_at = now()
            WHERE decided_at IS NULL
            RETURNING id, kind, about, change, asked_by, asked_at
        )
        INSERT INTO orchestration.settings_changes
            (changed_at, area, changed_by, confirmation_id, summary)
        SELECT
            now(),
            CASE c.kind
                WHEN 'model_address' THEN 'model'
                WHEN 'approval_off' THEN 'approval'
                ELSE 'people'
            END,
            'deploy',
            c.id,
            'The deploy closed ' || coalesce(asker.display, 'a colleague') || '’s request to '
            || CASE c.kind
                WHEN 'approver' THEN 'make '
                    || coalesce(about.display, c.change ->> 'display', 'someone')
                    || ' an Approver'
                WHEN 'model_address' THEN 'use ' || coalesce(c.change ->> 'model', 'a model')
                    || ' at ' || coalesce(c.change ->> 'host', 'a new address')
                WHEN 'approval_off' THEN 'turn approval off'
                ELSE 'change a role'
            END
            || ', because Admins now confirm setup changes.'
            || CASE c.kind
                WHEN 'model_address' THEN ' Its key was deleted.'
                ELSE ' An Admin can ask again.'
            END
        FROM closed c
        LEFT JOIN orchestration.people asker ON asker.id = c.asked_by
        LEFT JOIN orchestration.people about ON about.id = c.about
        ORDER BY c.asked_at, c.id;

        DELETE FROM orchestration.model_setting
        WHERE slot = 'pending'
            AND NOT EXISTS (
                SELECT 1 FROM orchestration.confirmations
                WHERE kind = 'model_address' AND decided_at IS NULL
            );

        WITH dropped AS (
            UPDATE orchestration.people p
            SET removed_at = now(), entra_oid = NULL, bound_at = NULL, n8n_access = false
            WHERE p.removed_at IS NULL
                AND NOT (p.is_operator OR p.is_approver OR p.is_admin)
                AND EXISTS (
                    SELECT 1 FROM orchestration.confirmations c
                    WHERE c.about = p.id AND c.decided_by = 'deploy'
                        AND c.decision = 'closed' AND c.decided_at = now()
                )
                AND NOT EXISTS (
                    SELECT 1 FROM orchestration.confirmations c
                    WHERE c.about = p.id AND c.decided_at IS NULL
                )
            RETURNING p.id, p.display
        )
        INSERT INTO orchestration.settings_changes (changed_at, area, changed_by, summary)
        SELECT now(), 'people', 'deploy',
            display || ' was removed from the list, because ' || display
            || ' has no other role.'
        FROM dropped ORDER BY id;
    """)

    # A switch already off was turned off by one Approver, under the old rules. Turning approval
    # off now takes two Admins, so the switch-over turns it back on, and the history says so
    # (ADR 0069, section 6). An Admin may ask to turn it off again. A switch already on is left
    # as it is, so running this again changes nothing.
    op.execute("""
        WITH turned AS (
            UPDATE orchestration.approval_switch
            SET is_on = true, changed_by = NULL, changed_at = NULL, confirmed_by = NULL
            WHERE NOT is_on
            RETURNING id
        )
        INSERT INTO orchestration.settings_changes (changed_at, area, changed_by, summary)
        SELECT now(), 'approval', 'deploy',
            'The deploy turned approval back on, because one Approver turned it off under the '
            || 'old rules. Turning it off now takes two Admins.'
        FROM turned;
    """)


def downgrade() -> None:
    # The kinds this added go, with their lines of the settings history. What the switch-over
    # closed stays closed.
    op.execute(f"""
        DELETE FROM orchestration.settings_changes
        WHERE confirmation_id IN (
            SELECT id FROM orchestration.confirmations WHERE kind IN {NEW_KINDS}
        );
        DELETE FROM orchestration.confirmations WHERE kind IN {NEW_KINDS};
        ALTER TABLE orchestration.confirmations DROP CONSTRAINT confirmations_kind_check;
        ALTER TABLE orchestration.confirmations ADD CONSTRAINT confirmations_kind_check
            CHECK (kind IN ('approver', 'model_address'));
        ALTER TABLE orchestration.approval_switch DROP COLUMN confirmed_by;
    """)
