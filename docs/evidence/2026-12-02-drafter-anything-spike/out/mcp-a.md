# Eval results

- Run at 2026-12-02T14:51:45+00:00, marker `8954b122c0d6`, judge `none`, models `claude-sonnet-5-5`.
- Spent 40 model calls, about $0.60 (caps: 180 calls, $15.00).

The AI Singapore gateway answers a byte-identical request from its store. Every job but `anything` puts the run's marker before its prompt. `anything` sends the product's exact messages, so a rerun of the same code on the same model can get the same readings back.

## Pass rate by job

| Job | `claude-sonnet-5-5` |
|---|---|
| draft_cases | 4/10 (40%) |

## Speed and cost per answer

| Model | Job | Mean s | p95 s | Tokens in/out | Cost per 1,000 messages |
|---|---|---|---|---|---|
| `claude-sonnet-5-5` | draft_cases | 20.5 | 49.1 | 0/0 | $0.00 |

## Failures

### `claude-sonnet-5-5`, draft_cases

- **hn-to-slack**: “Public read, a Slack post. The time is named, the channel is not.”
  - Failed: `first_plan_invented_nothing` "Post to Slack": Slack version 2.7 has no operation 'send' for message. It has delete, deleteScheduled, getManyScheduled, getPermalink, schedule, search, post, sendAndWait, update..
    > {"status":"drafted","plan":{"name":"Weekday Hacker News Top 5","blocks":[{"name":"Every weekday morning","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Get top stories","type":"n8n-nodes-base.hackerNews","version":1.0,"parameters":{"resource":"all","operation":"getAll","returnAll":false,"limit":5,"additionalFields":{"tags":["front_page"]}}},{"n
- **github-bug-to-jira**: “An event from GitHub, then a Jira write through our blocks. The Jira project is not named.”
  - Failed: `first_plan_invented_nothing` "Is opened bug issue": If has no version 2.4. It has 1, 2, 2.1, 2.2, 2.3..
    > {"status":"drafted","plan":{"name":"Bug issues to Jira tickets","blocks":[{"name":"New GitHub issue","type":"n8n-nodes-base.githubTrigger","version":1.0,"parameters":{"owner":{"__rl":true,"mode":"name","value":"langchain-ai"},"repository":{"__rl":true,"mode":"name","value":"langgraph"},"events":["issues"]}},{"name":"Is opened bug issue","type":"n8n-nodes-base.if","version":2.3,"parameters":{"condi
- **jira-closed-email**: “A Jira read, a summary, an email. The project and the address are not named.”
  - Failed: `settings_as_the_case_says` address is not needed.
    > {"status":"drafted","plan":{"name":"Weekly closed tickets summary","blocks":[{"name":"Every Friday 5pm","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Read closed tickets","type":"CUSTOM.wabRead","version":1.0,"parameters":{"source":"jira_tickets","place":"<<jira_project>>","query":"statusCategory = Done AND resolved >= startOfWeek() ORDER BY r
- **rss-azure-teams**: “An RSS read, a filter, our Tell. can_run is judged by hand from the report, so the runtime check is skipped.”
  - Failed: `first_plan_invented_nothing` "Mentions Southeast Asia": If has no version 2.4. It has 1, 2, 2.1, 2.2, 2.3..
    > {"status":"drafted","plan":{"name":"Azure Southeast Asia status alert","blocks":[{"name":"Run on schedule","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Read Azure status feed","type":"n8n-nodes-base.rssFeedRead","version":1.2,"parameters":{"url":"<<feed_url>>"}},{"name":"Mentions Southeast Asia","type":"n8n-nodes-base.if","version":2.3,"param
- **uptime-slack**: “An HTTP read, a branch, a Slack post. The channel is not named.”
  - Failed: `first_plan_invented_nothing` "Is site down": If has no version 2.4. It has 1, 2, 2.1, 2.2, 2.3.; "Alert Slack": Slack version 2.7 has no operation 'send' for message. It has delete, deleteScheduled, getManyScheduled, getPermalink, schedule, search, post, sendAndWait, update..
    > {"status":"drafted","plan":{"name":"Hourly website uptime alert","blocks":[{"name":"Every hour","type":"n8n-nodes-base.scheduleTrigger","version":1.4,"parameters":{"rule":"<<run_time>>"}},{"name":"Check website","type":"n8n-nodes-base.httpRequest","version":4.5,"parameters":{"method":"GET","url":"https://example.com","options":{"response":{"response":{"fullResponse":true,"neverError":true}}}}},{"n
- **drive-pdf-dates**: “Google Drive, a PDF, a summary, our Tell. No key for Google. can_run is judged by hand from the report, so the runtime check is skipped.”
  - Failed: `first_plan_invented_nothing` "Read PDF text": Extract from File has no version 1.2. It has 1, 1.1..
    > {"status":"drafted","plan":{"name":"PDF Key Dates to Teams","blocks":[{"name":"New PDF in Drive folder","type":"n8n-nodes-base.googleDriveTrigger","version":1.0,"parameters":{"triggerOn":"specificFolder","folderToWatch":{"__rl":true,"mode":"id","value":"<<drive_folder>>"},"event":"fileCreated"}},{"name":"Download PDF","type":"n8n-nodes-base.googleDrive","version":3.0,"parameters":{"resource":"file
