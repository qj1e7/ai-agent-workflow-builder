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
4. Read every file before you use it. Then copy the files of its `cloud/` folder into `contracts/fixtures/jira-createmeta/cloud/` and into the practice Jira's copy, `platform-api/src/platform_api/practice_jira/createmeta_samples/cloud/`. platform-api's image has no `contracts/` folder, so the practice Jira carries its own copy, and `tests/test_practice_jira_createmeta.py` fails when the two differ. Set nothing else by hand.
5. Run the Jira contract tests and the practice Jira's tests. A recorded sample may show a shape the docs didn't, such as another paging envelope or how the reporter is marked. Fix the adapter or the practice Jira, not the sample.
6. Note below where and when the sample was recorded, and change `source` in its `sample.json` only if the script didn't.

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

Until a site is recorded, both flavors hold samples shaped from Atlassian's public documentation, marked `"source": "from docs"` in their `sample.json`. They were made by running the documented shapes through the same scrub, so a recorded sample replaces them file for file. Every value in them is made up or a Jira default, such as issue type ids, field names and which fields are required.

| Flavor | Source | Recorded on | Where it came from |
|---|---|---|---|
| Cloud | from docs | | Jira Cloud REST v3 OpenAPI document (`swagger-v3.v3.json`), the operations "Get create metadata issue types for a project" and "Get create field metadata for a project and issue type id": the envelope `issueTypes` or `fields` with `startAt`, `maxResults` and `total`, and the fields' keys. |
| Data Center | from docs | | Jira Data Center REST v2 reference for 8.4 and 9.12, `GET /issue/createmeta/{projectIdOrKey}/issuetypes` and `.../{issueTypeId}`, and the Data Center OpenAPI document (`jira_software_dc_10001_swagger.v3.json`) for the fields' keys. |

What the docs don't settle, and the samples guess:

- **Data Center's paging envelope.** The 9.12 reference names `start`, `size`, `last` and `values`. Answers that Jira users have posted show `startAt`, `maxResults`, `total`, `isLast` and `values`, and the samples follow those. The practice Jira and the adapter read either.
- **An unknown project.** Data Center's reference says 400 for a project that doesn't exist or can't be seen (`unknown-project.400.json`). Cloud's names no answer, and the sample guesses 404 (`unknown-project.404.json`).
- **An account that may only browse.** Data Center's reference says no data is returned without permission to create issues. Both samples guess an empty page with status 200 (`browse-only-issuetypes.200.json`, `browse-only-fields.200.json`). The recorder can't record these, as the job has one account, so they stay from docs until a second account records them by hand.
- **The reporter.** The Cloud sample marks it required with a default. The Data Center sample marks it required with no default, the harder case: Jira fills it with the account making the ticket, so the live check must not count it as missing.
- **The server version.** `serverinfo.200.json` says 9.12.0, a made-up but real Data Center version.
