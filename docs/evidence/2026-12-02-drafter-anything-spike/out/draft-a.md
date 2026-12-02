# Eval results

- Run at 2026-12-02T14:47:42+00:00, marker `f5bc6b319b84`, judge `none`, models `claude-sonnet-5-5`.
- Spent 84 model calls, about $0.85 (caps: 420 calls, $15.00).

The AI Singapore gateway answers a byte-identical request from its store. Every job but `anything` puts the run's marker before its prompt. `anything` sends the product's exact messages, so a rerun of the same code on the same model can get the same readings back.

## Pass rate by job

| Job | `claude-sonnet-5-5` |
|---|---|
| workflow_draft | 14/14 (100%) |
| draft_cases | 9/10 (90%) |

## Speed and cost per answer

| Model | Job | Mean s | p95 s | Tokens in/out | Cost per 1,000 messages |
|---|---|---|---|---|---|
| `claude-sonnet-5-5` | workflow_draft | 13.3 | 26.3 | 0/0 | $0.00 |
| `claude-sonnet-5-5` | draft_cases | 13.8 | 29.1 | 0/0 | $0.00 |

## Failures

### `claude-sonnet-5-5`, draft_cases

- **jira-closed-email**: “A Jira read, a summary, an email. The project and the address are not named.”
  - Failed: `settings_as_the_case_says` address is not needed.
    > {"status":"drafted","plan":{"name":"Weekly Closed Tickets Summary","blocks":[{"name":"Every Friday 5pm","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Read closed tickets","type":"CUSTOM.wabRead","version":1.0,"parameters":{"source":"jira_tickets","place":"<<jira_project>>","query":"statusCategory = Done AND resolved >= startOfWeek() ORDER BY r
