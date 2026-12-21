# The Jira contract suite against a real Jira

`platform-api/tests/test_jira_contract.py` says what the platform needs from any Jira (ADR 0035). CI runs it against the practice Jira on every pull request. This folder keeps the runs against a real one.

| Run | Jira | Result |
|---|---|---|
| `2026-11-21-cloud-sandbox.txt` | Jira Cloud | 5 passed, 5 failed, 16 skipped. #341 lists the 5. They are fixed against the practice Jira, and no run against a real Cloud site has shown it yet. |

## The jira-contract job

`.github/workflows/jira-contract.yml` runs the suite against a Jira Cloud sandbox, by hand and every Monday. Its summary lists each test that passed, failed or was skipped. Some tests run only against practice Jira because only that adapter can be told to fail.

**It writes.** Each run makes 16 tickets in one project and moves 3 of them to Done. Every ticket has the label `wab-contract-test`. The job deletes nothing. To clear them, search Jira for `labels = "wab-contract-test"` and use Bulk change.

**Its log is public,** so it holds each test's name and how it ended, and never why one failed. To see why, run the suite from your own machine, as below. The job first runs `tests/test_jira_contract_job.py`, which checks this with a made-up account.

| Setting | Where | What it holds |
|---|---|---|
| `JIRA_CONTRACT_PROJECT` | Repository variable | The key of the one project the tests may write in, such as `SCRUM` |
| `JIRA_URL` | Repository secret | Only the site's address, such as `https://example.atlassian.net` |
| `JIRA_USER` | Repository secret | Only the account's email address |
| `JIRA_API_TOKEN` | Repository secret | An API token made without scopes. A scoped token works only through another address |

Each run also signs in about 15 times with a made-up token, to check what a wrong key looks like. If Atlassian then asks the account for a CAPTCHA, sign in to the site once in a browser. If the account's own token is refused, the run stops at that first sign-in and says so.

With a secret missing, the job skips and names it. With no project named, a run by hand fails, and a weekly run skips. In each case the summary says **Jira Cloud not tested**. A green settings check alone gives no evidence of a Cloud pass. The summary looks back through up to 12 completed workflow runs for a suite job whose sandbox step ran, linking its result when available. That lookup reads only GitHub Actions metadata. The settings check makes no Jira calls.

## Before the first run

A person has to do these, because no one has confirmed them:

1. Check that the site in `JIRA_URL` is a sandbox, and that nobody works in the project you will name. The address can't be read back from GitHub, so ask whoever saved it, or save it again.
2. Save the three secrets again. The last `record-jira-createmeta` run, on 14 Dec 2026, said "The account signs in: no (401)".
3. Check that the project has the issue type Task, that a new ticket starts in To Do with nobody assigned, and that it can move straight to Done. The site needs an issue type named Epic.
4. Check that the account may create tickets in the project and move them.
5. Set the variable: `gh variable set JIRA_CONTRACT_PROJECT --body <key>`. From then on the weekly run writes there too.
6. Run it: `gh workflow run jira-contract.yml`.

When it passes, save the log here as `<date>-cloud-sandbox.txt`, add it to the table, and close #341. Read the file before you commit it.

## From your own machine

```sh
cd platform-api
export JIRA_CONTRACT_URL=https://example.atlassian.net JIRA_CONTRACT_FLAVOR=cloud
export JIRA_CONTRACT_EMAIL=... JIRA_CONTRACT_TOKEN=... JIRA_CONTRACT_PROJECT=...
uv run pytest tests/test_jira_contract.py -k sandbox -v
```

This prints why a test failed, with the Jira accounts on its tickets. Keep that output out of the repository.

For Data Center, set the flavor to `datacenter`, use a personal access token, and leave the email out.
