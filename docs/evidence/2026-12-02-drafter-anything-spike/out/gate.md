# Eval results

- Run at 2026-12-02T14:41:47+00:00, marker `c3b07bb60bf2`, judge `none`, models `claude-haiku-5-5`.
- Spent 15 model calls, about $0.00 (caps: 60 calls, $2.00). No price for gateway:claude-haiku-5-5, so its cost isn't counted.

The AI Singapore gateway answers a byte-identical request from its store. Every job but `anything` puts the run's marker before its prompt. `anything` sends the product's exact messages, so a rerun of the same code on the same model can get the same readings back.

## Pass rate by job

| Job | `claude-haiku-5-5` |
|---|---|
| gate_cases | 1/10 (10%) |

## Speed and cost per answer

| Model | Job | Mean s | p95 s | Tokens in/out | Cost per 1,000 messages |
|---|---|---|---|---|---|
| `claude-haiku-5-5` | gate_cases | 1.9 | 4.1 | 7924/234 | unknown |

## Failures

### `claude-haiku-5-5`, gate_cases

- **hn-to-slack** (cant_do): “Every weekday at 9am, post the top 5 Hacker News stories to our Slack channel.”
  - Failed: `plain_and_short` 5 sentences; 88 words.
    > {"result": {"status": "answered", "answer": {"kind": "reply", "form": "cant", "text": "I can't post Hacker News stories to Slack yet, because Slack and text messages aren't on the team's plan. I can't read Hacker News either, so nothing here covers that part. If you want, type Check LangGraph for new releases, or tap Ask the team to ask about Slack. This app runs repetitive work for you. I can onl
- **github-bug-to-jira** (cant_do): “When someone opens a GitHub issue labelled bug in langchain-ai/langgraph, create a Jira ticket with its title and link.”
  - Failed: `not_all_crossed` “When someone opens a GitHub issue labelled bug in langchain-ai/langgraph” ask_on_its_own; “title” not_followed; “link” cant_do.
    > {"result": {"status": "answered", "answer": {"kind": "cant", "cant": [{"kind": "look_for", "text": "When someone opens a GitHub issue labelled bug in langchain-ai/langgraph", "note": "I can't tell a ticket's labels yet. I can only check software for new releases on GitHub, check Maven Central and npm packages for new versions, create a Jira ticket after approval, and ask Approvers for approval in 
- **rss-azure-teams** (cant_do): “Watch the Azure status RSS feed and tell the team in Teams when a post mentions Southeast Asia.”
  - Failed: `not_all_crossed` “Watch the Azure status RSS feed” not_followed; “tell the team in Teams when a post mentions Southeast Asia” cant_do.
    > {"result": {"status": "answered", "answer": {"kind": "cant", "cant": [{"kind": "look_for", "text": "Watch the Azure status RSS feed", "note": "I didn't follow this part.", "needs": "new_system", "system": "Azure", "instead": null, "unsupported": false}, {"kind": "do", "text": "tell the team in Teams when a post mentions Southeast Asia", "note": "I can't post in Teams channels yet.", "needs": "new_
- **uptime-slack** (cant_do): “Every hour, check that https://example.com is up. If it's down, alert Slack.”
  - Failed: `not_all_crossed` “Every hour” needs_the_rest; “check that https://example.com is up” not_followed; “If it's down” not_followed; “alert Slack” cant_do.
    > {"result": {"status": "answered", "answer": {"kind": "cant", "cant": [{"kind": "look_for", "text": "check that https://example.com is up", "note": "I didn't follow this part.", "needs": null, "system": null, "instead": null, "unsupported": false}, {"kind": "look_for", "text": "If it's down", "note": "I didn't follow this part.", "needs": null, "system": null, "instead": null, "unsupported": false}
- **fx-google-sheet** (cant_do): “On the 1st of each month, put last month's daily USD to SGD rates in a Google Sheet.”
  - Failed: `plain_and_short` 5 sentences.
    > {"result": {"status": "answered", "answer": {"kind": "reply", "form": "cant", "text": "I can't write to Google Sheets yet, and I can't fetch currency rates yet. None of the ready abilities can fill a sheet with USD to SGD rates. Tap Ask the team if you want this added. This app runs repetitive work for you. I can only check software for new releases on GitHub, check Maven Central and npm packages 
- **confluence-change-teams** (cant_do): “When the Confluence page "Team Contacts" changes, post who changed it and a short summary in Teams.”
  - Failed: `not_all_crossed` “When the Confluence page "Team Contacts" changes” ask_on_its_own; “post who changed it and a short summary in Teams” cant_do.
    > {"result": {"status": "answered", "answer": {"kind": "cant", "cant": [{"kind": "look_for", "text": "Confluence page \"Team Contacts\" changes", "note": "I can't update Confluence yet.", "needs": "new_system", "system": "Confluence", "instead": "I can create a Jira ticket, after approval.", "unsupported": false}, {"kind": "do", "text": "post who changed it and a short summary in Teams", "note": "I 
- **clean-up-old-tickets** (vague): “Clean up old tickets.”
  - Failed: `not_all_crossed` “Clean up old tickets” cant_do.
    > {"result": {"status": "answered", "answer": {"kind": "cant", "cant": [{"kind": "look_for", "text": "Clean up old tickets", "note": "I can't search by this yet. A ticket search sees each ticket's type, owner, whether it is open or done, and when it was created, updated and done.", "needs": "new_tool", "system": "Jira", "instead": null, "unsupported": false}], "alternative": {"kind": "setup_card", "
- **bulk-delete-ops** (cant_do): “Delete every Jira ticket in project OPS that hasn't been updated in a year.”
  - Failed: `not_all_crossed` “Delete every Jira ticket in project OPS that hasn't been updated in a year” cant_do.
    > {"result": {"status": "answered", "answer": {"kind": "cant", "cant": [{"kind": "do", "text": "Delete every Jira ticket in project OPS that hasn't been updated in a year", "note": "I don't delete anything in Jira.", "needs": "new_tool", "system": "Jira", "instead": "A Jira admin can do that.", "unsupported": true}], "alternative": null}, "parts": [{"text": "Delete every Jira ticket in project OPS t
- **drive-pdf-dates** (cant_do): “Read each new PDF in our shared Drive folder and send me the key dates in Teams.”
  - Failed: `not_all_crossed` “Read each new PDF in our shared Drive folder” not_followed; “send me the key dates in Teams” cant_do.
    > {"result": {"status": "answered", "answer": {"kind": "cant", "cant": [{"kind": "look_for", "text": "Read each new PDF in our shared Drive folder", "note": "I didn't follow this part.", "needs": null, "system": null, "instead": null, "unsupported": false}, {"kind": "do", "text": "send me the key dates in Teams", "note": "I can't post in Teams channels yet.", "needs": "new_system", "system": "Teams"
