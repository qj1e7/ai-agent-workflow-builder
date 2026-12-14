# Jira create metadata samples (ADR 0067)

ADR 0067's live check asks Jira, before a run and once a day, whether a write still fits the project's create screen. Its tests run against the practice Jira, which can only answer as well as its samples. These samples are Jira's own answers to the create metadata calls, recorded from a real site and scrubbed, so the tests don't only prove our own guess at Jira's answers.

## What is recorded

`scripts/record_jira_createmeta.py` reads one project with GET calls only:

- the issue types the account may create in the project, every page:
  Cloud `GET /rest/api/3/issue/createmeta/{project}/issuetypes`, Data Center `GET /rest/api/2/issue/createmeta/{project}/issuetypes` (Jira 8.4 or later);
- the fields of each issue type, every page: `.../issuetypes/{issueTypeId}`;
- what Jira answers for a project that doesn't exist (the key `ZZWABNONE`);
- on Data Center, the server version: `GET /rest/api/2/serverInfo`.

It writes them to `<out>/<flavor>/`, by default `contracts/fixtures/jira-createmeta/<flavor>/`:

| File | What it holds |
|---|---|
| `issuetypes.200.json` | Every issue type, all pages in one answer, in the envelope of Jira's first page |
| `fields-<issue type>.200.json` | The fields of one issue type, such as `fields-task.200.json`, all pages in one answer |
| `unknown-project.<status>.json` | Jira's answer for a project that doesn't exist, with the status Jira gave in the name |
| `serverinfo.200.json` | Data Center only: the version |
| `sample.json` | `source` (`recorded` or `from docs`), the day, the flavor, the API version and how many pages each answer took |

A new recording replaces only these files. A file it can't record, such as an answer for an account that may only browse, stays as it was.

## What the scrub keeps

Each answer goes through an allow list before anything is written. A field the list doesn't name is left out, whatever it holds.

- An issue type keeps its `id`, its `name` and `subtask`. An id that isn't a number, or a name with an odd character in it, is replaced.
- A field keeps `fieldId`, `key`, `required`, `hasDefaultValue`, `operations`, and `schema`'s `type`, `items`, `system` and `custom`.
- A system field keeps its name, such as Summary or Reporter.
- A custom field's name becomes "Custom field N", the same N in every issue type's file. A few names that Jira or Jira Software makes are kept: Component, Components, Component/s, Sprint, Epic Link, Epic Name, Story Points, Story point estimate, Start date, Team and Flagged.
- A custom field type keeps its name only when it is Atlassian's own (`com.atlassian.` or `com.pyxis.greenhopper.`). Any other becomes `app:custom-field-type`, as an in-house app's name can say whose Jira it is.
- Allowed values, default values, links, avatars, descriptions, configuration and `customId` are dropped.
- An error keeps its shape, but each of Jira's words becomes "Jira's words, left out."
- The server version keeps `version`, `versionNumbers` and `deploymentType`.
- The page envelope keeps `startAt`, `maxResults`, `total`, `isLast`, `start`, `size` and `last`, whichever Jira sent, so the samples show each flavor's real paging shape.

Then the script refuses to write anything when the scrubbed text still holds the site's host name, a Cloud site's name, the account's email, the token, a web address, or anything shaped like an email, an Atlassian account id or a key (the shapes in `contracts/fixtures/agent/key-shapes.json`). It never prints a secret or any of Jira's answers, only counts, statuses and its own words. It follows no redirect, so the token goes to no other address.

`scripts/test_record_jira_createmeta.py` checks the scrub and the guard with made-up answers. CI runs it on every pull request, and the job below runs it before it reads Jira.

## How to record Jira Cloud

The repository secrets `JIRA_URL`, `JIRA_USER` and `JIRA_API_TOKEN` hold a Jira Cloud site and its account. Only a CI job can use them.

1. In GitHub, open Actions, then `record-jira-createmeta`, then Run workflow. Or run `gh workflow run record-jira-createmeta.yml -f project=SCRUM`.
2. Give the project's key (default `SCRUM`) and, if you want only some, the issue type names, comma separated.
3. When it passes, download the `jira-createmeta-cloud` artifact. GitHub keeps it for 7 days.
4. Read every file before you use it. Then copy the files of its `cloud/` folder into `contracts/fixtures/jira-createmeta/cloud/` and set nothing else by hand.
5. Note below where and when the sample was recorded.

The job has `contents: read` only. It doesn't commit or push. The repository is public, so anyone who can see its Actions can download the artifact: that is why only scrubbed samples are kept.

## How to record Jira Data Center

There is no Data Center site in reach yet. When one is, run the script from a machine that can reach it:

```sh
export JIRA_CONTRACT_URL=https://jira.example.com
export JIRA_CONTRACT_FLAVOR=datacenter
export JIRA_CONTRACT_TOKEN=...   # a personal access token
export JIRA_CONTRACT_PROJECT=SUP
python3 -I -B scripts/record_jira_createmeta.py --issue-types Task --out /tmp/jira-createmeta
```

Then check and copy `datacenter/` the same way. On a Jira older than 8.4 the createmeta calls don't exist, so the script stops and writes nothing. Note the version here instead.

## Samples on record

| Flavor | Source | Recorded on | Where |
|---|---|---|---|
| Cloud | none yet | | |
| Data Center | none yet | | |
