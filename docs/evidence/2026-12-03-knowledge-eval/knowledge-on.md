# Eval results

- Run at 2026-12-02T17:05:40+00:00, marker `ac75009f240a`, judge `none`, models `claude-sonnet-5-5`.
- Spent 146 model calls, about $1.79 (caps: 400 calls, $8.00).

The AI Singapore gateway answers a byte-identical request from its store. Every job but `anything` puts the run's marker before its prompt. `anything` sends the product's exact messages, so a rerun of the same code on the same model can get the same readings back.

## Pass rate by job

| Job | `claude-sonnet-5-5` |
|---|---|
| workflow_draft_knowledge | 23/24 (96%) |
| workflow_draft_long_knowledge | 8/12 (67%) |

## Speed and cost per answer

| Model | Job | Mean s | p95 s | Tokens in/out | Cost per 1,000 messages |
|---|---|---|---|---|---|
| `claude-sonnet-5-5` | workflow_draft_knowledge | 14.7 | 28.0 | 0/0 | $0.00 |
| `claude-sonnet-5-5` | workflow_draft_long_knowledge | 22.8 | 46.7 | 0/0 | $0.00 |

## Failures

### `claude-sonnet-5-5`, workflow_draft_knowledge

- **jira-closed-email**: “A Jira read, a summary, an email. The project and the address are not named.”
  - Failed: `settings_as_the_case_says` address is not needed.
    > {"status":"drafted","plan":{"name":"Weekly closed tickets summary","blocks":[{"name":"Every Friday 5pm","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Read closed tickets","type":"CUSTOM.wabRead","version":1.0,"parameters":{"source":"jira_tickets","place":"<<jira_project>>","query":"statusCategory = Done AND resolved >= startOfWeek() ORDER BY r

### `claude-sonnet-5-5`, workflow_draft_long_knowledge

- **github-regressions-to-jira**: “An approval-gated Jira write from GitHub, no Slack: Schedule, GitHub issues, a label and date filter, then our three write blocks.”
  - Failed: `must_use` CUSTOM.wabAskForYes; CUSTOM.wabMakeApprovedChanges.
    > {"status":"drafted","plan":{"name":"Regression issues to Jira tickets","blocks":[{"name":"Weekday 10am","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Get regression issues","type":"n8n-nodes-base.github","version":1.1,"parameters":{"resource":"repository","operation":"getIssues","owner":{"mode":"name","value":"langchain-ai"},"repository":{"mod
- **jira-by-priority-switch**: “A Switch with three exits: two Slack channels the words name and an email to someone they don't. Every 30 minutes isn't a time a schedule setting holds, so run_time isn't scored.”
  - Failed: `first_plan_invented_nothing` "Email support lead": Send Email version 2.1 has no resource 'email'. It picks no resource..
    > {"status":"drafted","plan":{"name":"Route new OPS tickets by priority","blocks":[{"name":"Every 30 minutes","type":"n8n-nodes-base.scheduleTrigger","version":1.2,"parameters":{"rule":"<<run_time>>"}},{"name":"Read new OPS tickets","type":"CUSTOM.wabRead","version":1.0,"parameters":{"source":"jira_tickets","place":"<<jira_project>>","query":"created >= -30m ORDER BY created ASC"}},{"name":"Route by
- **npm-newer-version-to-jira**: “A version compare from npm, then an approval-gated Jira write: Schedule, npm or HTTP Request, If, our three write blocks.”
  - Failed: `must_use` CUSTOM.wabAskForYes; CUSTOM.wabMakeApprovedChanges.
    > {"status":"drafted","plan":{"name":"Express upgrade ticket check","blocks":[{"name":"Every Monday","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Get latest express version","type":"n8n-nodes-base.httpRequest","version":4.5,"parameters":{"method":"GET","url":"https://registry.npmjs.org/express/latest"}},{"name":"Is newer than 4.21.2","type":"n8
- **incidents-top-three-email**: “A JSON API read, then split, filter, sort and limit before an email to me, whose address isn't named.”
  - Failed: `can_run` it can run, but the case says it can't; `settings_as_the_case_says` address is not needed.
    > {"status":"drafted","plan":{"name":"Top 3 incidents today by email","blocks":[{"name":"Weekday 6pm schedule","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Get incidents","type":"n8n-nodes-base.httpRequest","version":4.5,"parameters":{"method":"GET","url":"https://status.example.com/api/incidents.json"}},{"name":"Keep today's incidents","type":
