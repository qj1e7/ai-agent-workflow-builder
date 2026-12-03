# Spike P10: keys on Systems on n8n 2.42.6 (DG-S1)

Path: docs/evidence/prototypes/p10-system-keys/README.md

DG-S1 of [the deploy gate plan](../../../design/chat-first/DEPLOY-GATE-PLAN.md) asks whether Settings, Systems ([ADR 0061](../../../adr/0061-the-only-approval-is-at-deploy-to-live-and-an-approval-switch-in-settings-can-turn-it-off.md)) can be built on n8n 2.42.6 as the sketch draws it: one form for any system, drawn from what n8n says each key needs, a connection test, a Microsoft sign-in with no person in n8n, and a credential sweep that keeps a key n8n refreshed. It gates DG9. The answers are in [findings.md](findings.md).

On the same stack it also runs four checks the safety review of the plan asked for (B1, B2 and M4): pins on every kind of block, settings that carry a run past Record the run, a block before Record the run, and what an HTTP Request block can reach. They are in findings.md under "The review's checks".

None of this is product code. Nothing here should be built on.

## What runs

`harness/compose.yaml` starts compose project `p10` with three containers on their own network:

- `n8n`: the platform's image, `wab/n8n:dev`, which is `n8nio/n8n:2.42.6` with our node pack, built from `deploy/n8n/Dockerfile`. It is set up as `deploy/compose.yaml` sets n8n, with SSRF protection on. The differences are listed in the compose file.
- `postgres`: PostgreSQL 17, n8n's database, and the database the Postgres key tests against.
- `stand-in`: one Python file, `harness/standin.py`, that answers for every system. It answers over TLS under the names that n8n's fixed-address keys call, such as `slack.com` and `api.notion.com`, with a certificate authority it makes at start and n8n trusts. A key whose value holds `p10good` passes, and one that holds `p10bad` gets 401. It also stands in for a Microsoft sign-in server, a chat model, and platform-api's calls from our blocks.

Every key value is made up. The owner's login and the API key are made at start and kept in `harness/p10-secrets.json`, which git ignores. Each raw file goes through a writer that refuses to save the owner's login, and writes each made-up key value as `<the key>`.

## Run it again

```sh
docs/evidence/prototypes/p10-system-keys/harness/check.sh          # boot, run every lane and check, remove the stack
P10_KEEP=1 P10_ONLY="l7 l8" docs/evidence/prototypes/p10-system-keys/harness/check.sh
P10_OUT=/tmp/swarm-dg-s1/worker-1 P10_ONLY=l2 docs/evidence/prototypes/p10-system-keys/harness/check.sh
docs/evidence/prototypes/p10-system-keys/harness/check.sh down     # remove the p10 containers, network and volumes
```

It needs Docker, Python 3.10 or later with no packages, and the image `wab/n8n:dev` (set `P10_N8N_IMAGE` for another tag). It prints one `PASS` or `FAIL` line per question and exits 0 when every lane's pass rule holds. It removes only what compose project `p10` made, and builds no image.

| Name | Question | File in `raw/` |
|---|---|---|
| l1 | Do trunk's three keys still pass `test_credential`'s route? | `l1-trunk-keys` |
| l2 | What does the Jira Cloud schema give? | `l2-jira-schema` |
| l3 | What does the GitLab schema give? | `l3-gitlab-schema` |
| l4 | What do the Slack and Postgres schemas give? | `l4-slack-postgres` |
| l5 | Can the Portal draw each of the 21 systems' forms? | `l5-all-schemas` |
| all | What does n8n say to made-up data, and which types have a connection test? | `create-and-test-all` |
| l6 | What does n8n say for a wrong key, and is anything left behind? | `l6-bad-key` |
| l7, l7b | Can Teams sign in with no person in n8n? | `l7-oauth`, `l7-oauth-skip-auth` |
| l8 | Does a refresh move `updatedAt`, and does the proposed vouch rule keep the key? | `l8-refresh` |
| l9 | Can a workflow that wasn't made with a key use it (P8 Q5)? | `l9-any-workflow` |
| l10 | Does a fixed id survive delete and remake? | `l10-fixed-id` |
| perf | How long from create to the test's answer, per system? | `perf` |
| r1 | Do pins stop each kind of block in a test run, sub-nodes included? | `r1-pins` |
| r2 | Does a setting on Record the run let the next block run after the platform says stop? | `r2-go-on` |
| r3 | Does an HTTP Request before Record the run run before any version check? | `r3-order` |
| r4 | What can an HTTP Request block reach with SSRF protection on? | `r4-reach` |

Each `.txt` file has one numbered line a step, and each `.json` file has the same results to read by machine.
