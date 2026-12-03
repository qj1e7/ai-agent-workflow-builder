# Approve and deploy from a Teams card (spike DG-S3)

Path: docs/evidence/prototypes/p12-teams-approve-and-deploy/README.md

This spike answers DG-S3 in `docs/design/chat-first/DEPLOY-GATE-PLAN.md`, for ADR 0061, section 3: "An Approver who may decide gets **Approve and deploy** and Open in AI Workflow Builder. Everyone else gets Open in AI Workflow Builder only." It ran on 3 Dec 2026 on a laptop, with a practice copy of Teams and of the flow. Nothing ran in a Microsoft tenant. Nothing here is product code. DG8 builds the real thing.

`findings.md` has the answers, the chosen path, the callback design, the steps for the team lead, and what DG8 must change. `flow-definition.json` is the Power Automate flow the team lead creates in the team's tenant.

## The question

1. Can a card posted through our Workflows webhook (`orchestration/teams.py:549 TeamsWorkflowsWebhook`) carry a button that reaches our API?
2. If not, how does a press in Teams reach platform-api, from the right person only?
3. What would the other path, a bot with Universal Actions, cost?
4. How does platform-api bind the person who pressed to the People list, refuse an unknown person or a party, and never act on the same press twice?
5. How long does it take from the press to the recorded decision?

## What is in the folder

| Path | What it is |
|---|---|
| `findings.md` | The answers, with the evidence for each. |
| `flow-definition.json` | The flow, as a Power Automate workflow definition. The team lead builds it in the designer from the steps in `findings.md`. |
| `harness/callback.py` | The callback's checks as one pure function, and the table of verdicts and their words. |
| `harness/cards.py` | The deploy card for one Approver's chat, the channel card, and trunk's set-up card. |
| `harness/stub.py` | One local server with three parts: a stand-in for platform-api, the practice copy of the flow and of the Workflows webhook, and the callback route. It decides with the real `platform_api.orchestration.approvals.decide`. |
| `harness/check.sh` | Sends signed, unsigned, replayed and wrong-person callbacks, and the other cases, to the stub, and prints each verdict. |
| `harness/lanes.sh` | Writes the plan's lane evidence into `raw/`. |
| `harness/perf_stub.sh`, `harness/perf_stub.py` | Times 20 presses on the practice copy, from the press to the recorded decision. |
| `harness/lib.sh` | Starts and stops the stub for the scripts above. |
| `harness/lab_test.py` | The same checks against the real set-up approval gate over a throwaway PostgreSQL, and the timing against trunk's approval page. |
| `raw/` | The lane transcripts, the card pictures and the timings from the run on 3 Dec 2026. |

## How to run it

From the repository root, with Docker running for the lab test only:

```sh
cd platform-api && uv sync && cd ..
docs/evidence/prototypes/p12-teams-approve-and-deploy/harness/check.sh
docs/evidence/prototypes/p12-teams-approve-and-deploy/harness/lanes.sh
cd platform-api && PYTHONPATH=. uv run pytest \
  ../docs/evidence/prototypes/p12-teams-approve-and-deploy/harness/lab_test.py -q -s -p no:cacheprovider
```

`check.sh` prints one line per case and exits 0 only when every verdict is the expected one. `perf_stub.sh` writes `raw/perf-stub.txt`, and the lab test writes `raw/perf-lab.txt`. `lanes.sh` needs `npx` and the Chromium that Playwright 1.55.1 uses. The lab test starts and removes its own PostgreSQL container, as the platform-api tests do. None of them touches the `wab` or `wab-sim` stacks.

The stub also takes `--people <file> --tenant <id>`, so the team lead can point a real flow at it. `findings.md`, "Steps for the team lead", gives the commands.
