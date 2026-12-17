---
status: proposed
---

# A Jira the company hosts gets a key form, and its address picks it

Settings, Systems can add a Jira only at Atlassian. Its form asks for an email and an API token, which a Jira Data Center doesn't take. Item 4 of lane issue #514 asks for a form for one the company hosts.

This ADR follows ADR 0078 for the form and ADR 0061 for the key. It changes nothing about who approves, and it makes no key rule weaker.

## What the code does already

The platform can talk to Jira Data Center. What's missing is a way for an Admin to add its key.

| Part | Today |
|---|---|
| Our reads | `jira_rest.py` speaks Data Center's REST API v2 and Cloud's v3. `system_jira.py` reads with either kind of key. |
| Our ticket write | The write gateway uses the `JIRA_` writer account from the platform's settings, never the key on Settings, Systems. `JIRA_API_FLAVOR` says which API it speaks. |
| The live check | `create_metadata` reads both APIs' create screens. |
| n8n's key | `attach_keys` sets a Jira block's version to match the key. |

All of it has run only against the practice Jira and samples from Atlassian's docs.

## Decision

### 1. The address picks the form

1. **There is one Jira on the list, and its form asks for the web address first,** as Confluence's does (#603). `atlassian.net`, `jira.com` and `api.atlassian.com` are Jira Cloud's, so the form then asks for an email and an API token. [Atlassian lists the first two for Jira][at-domains], and n8n calls the third with a token that has scopes. Any other address is one the company hosts. Its form asks for a personal access token and when that token ends (ADR 0071, step 6).
2. **The platform has one Jira key at a time,** as for every system. Adding a hosted Jira takes the place of a Cloud one, and asks first when that pauses live workflows.
3. **The address must be `https`.** Plain `http` is refused, except on a test environment to a host with no dot in its name. A host on a private network must be named in `PRIVATE_SYSTEM_HOSTS`. Both are the rules a hosted Confluence has.

### 2. The key is a personal access token

1. **n8n holds it as `jiraSoftwareServerPatApi`,** and it reaches only that Jira's host. AGENTS.md says n8n holds the real key for Jira Data Center until the write proxy is built, and this keeps to that. The token is sealed in our database, is never shown or logged, and never goes into the sandbox.
2. **No password.** n8n's other type for a hosted Jira takes a user name and password. A password can't end on its own or be taken back alone.
3. **It needs Jira 8.14 or later,** where [personal access tokens][at-pat] came. A token can do all its owner can, so the form asks for a shared account.

### 3. Which of n8n's Jira blocks take it

Read from the block in the pinned n8n 2.42.6, and from [Atlassian's docs for Jira 9.12][at-912].

All three can take the token: Jira, the Jira tool an agent uses, and Jira Trigger. The platform now puts the key on all three and sets their version. Before, it did that for the Jira block alone. Jira Trigger makes a webhook, which Jira lets only its administrators do, so it needs a token of one.

Five things the Jira block offers don't work there:

| In the block | What happens | Why |
|---|---|---|
| Labels on a new or changed ticket | **n8n drops them and says nothing.** The ticket is made without them. | n8n shows its Labels field for Cloud, or for a user name and password, and never for a token. We ran n8n's own code to check. |
| Get a person, delete a person | The step fails. | n8n sends `accountId`. A hosted Jira asks for `username` or `key`. |
| Email people about a ticket, picked by person | They aren't named in a way Jira knows. | n8n sends `accountId` here too. Groups, the assignee and the reporter work. |
| Get a ticket's changelog | The step fails. | Jira 9.12's docs have no such address. "Get an issue" can bring the changelog. |

**A version that has one of these waits at Deploy to live, with a line that says which block and what to do.** The same line stops every other way to live. This isn't a new limit on what a workflow may do: none of the five works, and the first would lose part of the request in silence.

### 4. Where Data Center's API differs

| | Cloud, v3 | Data Center, v2 | Who handles it |
|---|---|---|---|
| Text | Atlassian's document format | Wiki markup | Our adapter, in `jira_format.py`. n8n's block sends the text as it is. |
| A person | `accountId` | `name`, the user name | Our ticket write names nobody. n8n's block sends `name` for an assignee or reporter, so a ticket's assignee is a user name there. |
| Create screens | `createmeta/{project}/issuetypes` | The same from Jira 8.4. It pages with `values` and `isLast`. | Our adapter. An older Jira says Not checked (ADR 0067). |
| Search | `/search/jql` | `/search` | Our adapter, and n8n's block. |
| A refused token | May look like an empty answer | A 401 | Our adapter. |

Nothing changes in the gateway, the reads or the live check. With this form the live check asks for n8n's Jira block as the new key.

### 5. The test, and whose token it is

1. **Our API asks Jira whose token it is,** with `GET /rest/api/2/myself`. Jira gives a 401 for a token it doesn't take. Then n8n runs its own test, so we know n8n can reach that Jira too. Both must pass.
2. **The account is the user's `key`, such as `JIRAUSER10100`.** A user name can change, or pass to someone else. The key changes only when Jira [makes a user anonymous][at-gdpr]. The deploy record keeps the key and shows the name, as for Confluence. Another key or address pauses each live workflow that uses Jira until it is deployed again. A new token or name for the same user pauses nothing.
3. **A key from the platform's settings names no account, as now.** Giving it one would pause every live workflow on the day of the upgrade. A key at the practice Jira names none either, since our guarded client never calls the platform's own addresses.

### 6. What the form says

- "Workflows read whatever this key can read, for anyone who builds them. Use a key that sees only what the team should read." Jira's form has this line today.
- "The token can do all its owner can. Use a shared account that can do only what workflows need."
- "It needs Jira 8.14 or later."
- "Tested against a stand-in, not yet a real Jira your company hosts." The pull request with evidence from a real one takes this out.

## Every rule it touches

| Rule | Now | Strength |
|---|---|---|
| ADR 0061, section 4, every key reaches only its own system | The token is held to its Jira's host. | Same |
| Same section, a changed system pauses its live workflows | The address and the user's `key` are in the deploy record. | Same |
| Same section, real keys stay in the platform | Sealed in our database and in the platform's n8n, never in the sandbox. | Same |
| The writer's token is never a System key | Refused on this form too. | Same |
| ADR 0026, our own writes go through the gateway | The gateway and its account don't change. | Same |
| ADR 0067, the live check | It asks as the new key. | Same |
| ADR 0069 and ADR 0070, who connects and who approves | Don't change. | Same |

## Considered options

| Option | Why not |
|---|---|
| **A second entry, "Jira Data Center"** | Deploy records, the report and our blocks all name one Jira. People would have to know which product they have. The address says it. |
| **Keep the token in platform-api, as for Confluence** | n8n's Jira block works with a hosted Jira, and n8n's Confluence block doesn't. Without the key in n8n, a workflow could only read. The write proxy is the way to take it out. |
| **n8n's test alone** | It doesn't say whose token it is, so another person's token would pause nothing. |
| **Let the labels go** | A ticket would be made without part of what was asked, and nobody would know. |

## What still needs a real one

- That a token from the company's version passes the test, and what Jira answers once it has ended.
- That `/myself` gives a `key`. Without one the test doesn't pass.
- The shape of its create screens, which `scripts/record_jira_createmeta.py` can record.
- That a ticket we write looks right, since a Jira can turn wiki text off for a field.
- That n8n reaches it inside DevNet, with the company's certificate.

[at-domains]: https://support.atlassian.com/organization-administration/docs/ip-addresses-and-domains-for-atlassian-cloud-products/
[at-pat]: https://confluence.atlassian.com/enterprise/using-personal-access-tokens-1026032365.html
[at-912]: https://docs.atlassian.com/software/jira/docs/api/REST/9.12.0/
[at-gdpr]: https://confluence.atlassian.com/adminjira/gdpr-changes-in-jira-968684265.html
