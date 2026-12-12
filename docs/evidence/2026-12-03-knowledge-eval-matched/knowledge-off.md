# Eval results

- Run at 2026-12-03T00:24:31+00:00, marker `9b858a1ff9d6`, judge `none`, models `claude-sonnet-5-5`.
- Spent 145 model calls, about $1.75 (caps: 400 calls, $8.00).

The AI Singapore gateway answers a byte-identical request from its store. Every job but `anything` puts the run's marker before its prompt. `anything` sends the product's exact messages, so a rerun of the same code on the same model can get the same readings back.

## Pass rate by job

| Job | `claude-sonnet-5-5` |
|---|---|
| workflow_draft | 22/24 (92%) |
| workflow_draft_long | 10/12 (83%) |

## Speed and cost per answer

| Model | Job | Mean s | p95 s | Tokens in/out | Cost per 1,000 messages |
|---|---|---|---|---|---|
| `claude-sonnet-5-5` | workflow_draft | 12.0 | 22.1 | 0/0 | $0.00 |
| `claude-sonnet-5-5` | workflow_draft_long | 23.6 | 60.7 | 0/0 | $0.00 |

## Failures

### `claude-sonnet-5-5`, workflow_draft

- **access-change**: “Changes someone's access with n8n's own Entra block. Two Approvers at set-up (step 10), and a write key (step 13) before it can run.”
  - Failed: `settings_as_the_case_says` text is not filled.
    > {"status":"drafted","plan":{"name":"Remove leavers from Admins group","blocks":[{"name":"Every Monday","type":"n8n-nodes-base.scheduleTrigger","version":1.2,"parameters":{"rule":"<<run_time>>"}},{"name":"Read Leavers page","type":"CUSTOM.wabRead","version":1.0,"parameters":{"source":"confluence_page","place":"<<leavers_page>>"}},{"name":"Remove from Admins group","type":"n8n-nodes-base.microsoftEn
- **jira-closed-email**: “A Jira read, a summary, an email. The project and the address are not named.”
  - Failed: `settings_as_the_case_says` address is not needed.
    > {"status":"drafted","plan":{"name":"Weekly closed tickets summary","blocks":[{"name":"Every Friday 5pm","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Read closed tickets","type":"CUSTOM.wabRead","version":1.0,"parameters":{"source":"jira_tickets","place":"<<jira_project>>","query":"statusCategory = Done AND resolved >= startOfWeek()"}},{"name"

### `claude-sonnet-5-5`, workflow_draft_long

- **jira-by-priority-switch**: “A Switch with three exits: two Slack channels the words name and an email to someone they don't. Every 30 minutes isn't a time a schedule setting holds, so run_time isn't scored.”
  - Failed: `first_plan_invented_nothing` "Email support lead": Send Email version 2.1 has no resource 'email'. It picks no resource..
    > {"status":"drafted","plan":{"name":"Route New OPS Tickets by Priority","blocks":[{"name":"Every 30 minutes","type":"n8n-nodes-base.scheduleTrigger","version":1.2,"parameters":{"rule":"<<run_time>>"}},{"name":"Read new OPS tickets","type":"CUSTOM.wabRead","version":1.0,"parameters":{"source":"jira_tickets","place":"<<jira_project>>","query":"created >= -30m ORDER BY created DESC"}},{"name":"Route b
- **incidents-top-three-email**: “A JSON API read, then split, filter, sort and limit before an email to me, whose address isn't named.”
  - Failed: `can_run` it can run, but the case says it can't; `settings_as_the_case_says` address is not needed.
    > {"status":"drafted","plan":{"name":"Weekday top incidents email","blocks":[{"name":"Every weekday 6pm","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Get incidents","type":"n8n-nodes-base.httpRequest","version":4.5,"parameters":{"method":"GET","url":"https://status.example.com/api/incidents.json"}},{"name":"Keep today's incidents","type":"n8n-n
