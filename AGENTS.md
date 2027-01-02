# Team rules for humans and AI agents

This file is the single source of team rules. Claude Code reads it through `CLAUDE.md`. Codex, Copilot and Cursor read it directly. When a tool's default behavior disagrees with this file, this file wins.

## The project

Our sponsor is CODESparks, a team in NCS. Their support staff are not technical and repeat the same Jira and Confluence work. We are building a platform where they describe a task in plain English, a Planner agent decides which specialist agents to bring in, and a workflow goes live through one Deploy to live, which an Approver approves in the app, from a link in Microsoft Teams.

- The AI workflow builder is the main product.
- The live activity view shows agents talking, hand-offs, and where a run failed. It is the demo layer for the professor.
- The November MVP is a public release check, for example new releases of a public GitHub repo such as LangGraph. The sponsor's real use cases (quarterly access review, patch housekeeping) are Phase 2.

Use the names in `GLOSSARY.md`. Never use the old themed names (Flint, Forge, Striker, Spark Map, Scout, Analyst, Messenger, Clerk, Fixer, Kindling, Firebreak, Ember). They confused the sponsor.

## Current focus

As of 14 Dec 2026, work runs in four lanes, each owned by one teammate: Connections, Smarter approvals, Fix without a technical person, and Platform, access and rubric. Small ideas sit in a shared pool. The general workflow builder is open for this work.

- Each lane's GitHub issue is its brief: its scope, its first deliverable, its reserved ADR number, and the rules while the lanes run in parallel. Work inside your issue's scope.
- ADR 0069 (Admin role and Act as) is built. ADR 0070 (approval control) is accepted, and #515 builds it in steps. Built: the risk labels, two Approvers for a version that deletes or changes access, going back to one included, the approval control with its three choices, and the number of records above which an Ask an Approver step asks, with the usual number under Team defaults.

## Architecture

Four bounded contexts. Code in one context does not reach into another context's internals.

| Context | Owns | Commit scope |
|---|---|---|
| Use case builder | Blocks, templates, use case definitions | `builder` |
| Agent runtime | LangGraph agents, the Planner, tools | `runtime` |
| Orchestration | n8n workflows, Teams approvals, triggers | `orchestration` |
| Run monitoring | Event stream, live activity view, AI troubleshooter, traces and the Planner's review loop | `monitoring` |

Other commit scopes: `infra`, `ci`, `docs`.

- n8n workflows do the plumbing. Our own code goes into the builder, the Planner, the live activity view and the AI troubleshooter.
- Agents use LangChain and LangGraph, traced with Langfuse, which we host ourselves and which keeps traces inside (ADR 0050). The backend is Python.
- PostgreSQL is the relational store. Azure Cosmos DB for NoSQL holds the activity log (ADR 0031).
- Infrastructure as code is Terraform, kept working under OpenTofu (ADR 0013).
- Azure first (Container Apps, PostgreSQL, Cosmos DB, Azure OpenAI, Key Vault, App Insights), behind ports and adapters so it can move to AWS.
- Build and prove everything on the open internet first. DevNet (the NCS private network) comes later.
- Keep agents clean and reusable, so they can go into NCS's internal agent hub.

### Open decisions

Do not assume an answer. Ask, or propose an ADR.

- Which AI model provider after handover (ADR 0032). Until then, the Planner runs on Claude Sonnet 5.5 through the AI Singapore gateway (ADR 0048).
- Who owns the code and the reuse rights (waiting on the sponsor).

## Product safety rules

These come from our October feasibility test and from ADR 0061. ADR 0061 made the sponsor's approval rules into options a team chooses, the approval control and the Ask an Approver step, so they never limit what a workflow may do. Change a rule only through an ADR.

- A new version reaches the platform's n8n through Deploy to live, or through a path on ADR 0058's point 4 list, such as Save schedule, that makes it from a deployed version and records which. Code sets each version's risk level, never a model, and Admins choose how approval works (ADR 0070). Under Always ask, the default, an Approver who is not a party approves each Deploy to live first. Under Ask by risk, a version that code can show only reads and reports goes live without one. Under both, a version that deletes or changes access needs two different Approvers. Under Off, nobody is asked. Moving to Ask by risk or Off waits for a second Admin (ADR 0069). Each change is logged, and every screen shows a banner while approval is off.
- Only a deployed version runs in the platform's n8n. A version is deployed when its run digest matches a deploy record of its workflow, and each system that record names keeps its address and account. The drift check turns off any other.
- The safety checker explains what a workflow reads, changes and risks. It refuses only what would open the platform or can't run as written, as ADR 0061, section 5, lists it. Among them are a block n8n never loads, a held block, one of our steps set to go on past a stop, an address of the platform's own services, and a value shaped like a key.
- An Approver never approves their own work, a deploy included, except as section 5 of ADR 0069 allows on a test environment. A run waits for Approvers only at an Ask an Approver step the workflow has, such as the access review's two Approvers, one after the other. The step may ask only above a set number of records, which our API counts (ADR 0070).
- A request that nobody answers expires, and never approves itself (ADR 0024). While it waits, its Approvers are reminded twice at most for each step, with the backup Approvers an Admin marked. A reminder or a backup changes nothing about who may decide. When too few people may decide it, the Admins are told (ADR 0076).
- Approval tokens key off our own request ID, never n8n's execution ID.
- n8n error workflows must be active, or n8n skips them.
- Wait a short delay before a retry.
- Log every action with who did it and, with Act as on, who was really acting. Log every deploy with who deployed it, its risk level, and who approved it, or why nobody had to.
- Real keys never go into the sandbox n8n. The platform alone creates credentials in its own n8n, from the keys on Settings, Systems, when a system is added. n8n lets any workflow there use any key there, so the guard is that only a deployed version runs there. Until the write proxy is built, n8n holds the real key for every system, GitLab and Jira Data Center included, except a Confluence the company hosts. That one's access token stays in the platform's own API, which reads the pages itself (ADR 0078). For a system that signs in, such as Confluence Cloud, n8n holds only a lent token, which ends within the hour (ADR 0071). A change to a system's address or account pauses each live workflow that uses it until it is deployed again. So does a sign-in that may do less, for each live workflow that needs more (ADR 0071). Removing a system's key pauses every live workflow that uses it, also when the same key is added again (ADR 0080). Settings names those workflows and asks first.
- Our own blocks write through the write gateway. Today their only write is a new Jira ticket. At the moment of writing, the gateway checks that the run is of a deployed version, and, for a write the deploy recorded with an Ask an Approver step before it on every path, that an Approver approved it (ADR 0026), or that our API recorded the step as at or under its number (ADR 0070).
- A live check asks the real systems whether each write of a live workflow still fits, once a day and at the start of each run (ADR 0067). It only reads, and it asks as the account that makes the write. When a write doesn't fit, the system refuses the key or doesn't answer, the run stops before any block runs, an Approver's yes isn't taken, and Deploy to live waits. A run also stops before any block when the sign-in of a system its deploy record names has ended (ADR 0071).
- n8n loads all its built-in blocks except those that reach its own secrets, disk or host (Execute Command, Local File Trigger, Function, Function Item, LangChain Code and Git), and no community nodes. It runs a workflow's code only in its external task runner, which holds none of n8n's secrets, and bootstrap refuses to start the platform without the settings that keep it so (ADR 0051). A block reaches none of the platform's own services except the routes our blocks call (ADR 0059, ADR 0061).
- A test run writes nothing and posts nothing. Code pins every block that isn't ours and isn't known to only read, and a test run doesn't start while one is unpinned.
- A notice that only reports what was read may go out without approval, under the Tell rule in ADR 0026.

## Designing screens

There are two design targets. Each README says how to use its prototype.

- Direction B, `docs/design/direction-b/prototype.html`, chosen on 19 Dec 2026 (ADR 0081), is the target for the look, the rail and header, Activity, Approvals, the Settings tabs and the workspace's layout.
- The chat-first sketch, `docs/design/chat-first/prototype.html` ("Chat first, on the desktop", version 3), chosen on 13 Nov 2026, stays the target for flows, words and motion that Direction B doesn't show.
- Where both are silent (the Teams drawer, the Jira page, sign-in), the app keeps what it has. Where a prototype and an accepted ADR disagree about what a screen does, the ADR wins.
- Prototype version 4 in `docs/design/ai-native-redesign/`, with its spec and build plan, is kept only as a record. So is the 6 Nov prototype in `docs/design/portal-routines/`.
- `docs/design/prototypes/` is out of date. Do not use it.

Every new or changed screen, component or flow follows `docs/design/ai-native-principles.md`. Read it and the sketch before any UI work. In short, the twelve principles are:

1. **Start from intent.** People say what they want in the Planner's box on Home, and never have to pick a page first.
2. **Decisions first, details on request.** Each screen leads with what the person must understand or decide.
3. **One primary action per state.** A destructive action sits last and always asks to confirm.
4. **Infer, but show it.** Every guess is visible and can be changed. A time is never guessed, and no part of a request is dropped.
5. **Never claim more than the platform can do.** One capability registry decides what every screen says. Nothing unbuilt is shown as working.
6. **People approve each deploy to live, as much as its risk needs.** Admins choose Always ask, Ask by risk or Off. The AI's summary is help for the reader, never the check.
7. **Honest states, one source per fact.** The same words mean the same state everywhere, and counts never disagree.
8. **Show what the AI is doing.** Plain step names, and the live activity view while a run is going.
9. **The person stays in control.** They can review, correct, pause, retry, discard and delete, and no button is shown dead.
10. **Not chat-only.** Chips, menus and buttons wherever they are faster than typing.
11. **Calm, plain and accessible.** A calm Home, plain words, the keyboard, a responsive web view from a narrow window to a wide screen, and reduced motion. No phone-only design.
12. **Evidence, not looks.** Measure the tasks, and test with real users.

- Design a new screen or component in the design target first, then build it in the Portal.
- Walk the checklist there before you build. If you break a principle on purpose, say why in the design note or an ADR.
- In the pull request, say under Verification which principles applied and how you checked each one.
- Never ship anything on that page's "Never" list. It includes an unbuilt feature shown as working, part of a request dropped silently, and the AI's summary used as the check.
- Review a screen or flow with the `better-interface` skill, and a branch or pull request with `interface-review`. Both are in `.claude/skills/`, with the `better-*` skills they load. Where a skill disagrees with this file, the principles or the sketch, those win.

## How we work with AI: pstack

Everyone uses pstack, at the version locked in `.claude/settings.json`. `CONTRIBUTING.md` explains the setup for each tool.

Use the `poteto-mode` skill when a task:

- touches more than one file, or changes a signature that other files call
- involves a design or architecture choice
- is a bug whose cause is not yet known, or a performance issue

For a smaller task, such as one file with an obvious test, a question or a one-line edit, work directly and verify on the real thing. When the intent is already clear, go straight to `tdd`, `architect`, `how`, `why`, `arena` or `interrogate`.

Our additions to pstack's playbooks are in `.agents/playbooks/`. Claude Code, Codex and Copilot apply them automatically. Cursor's pstack does not read them, so Cursor users follow those steps by hand.

## Team rules

### Branches and pull requests

- `main` is always in a working state. Work on a short-lived branch and open a PR to `main`. Never push to `main` directly.
- PR titles use Conventional Commits with a scope from the Architecture table, for example `feat(runtime): add Planner routing`.
- PR descriptions use pstack's sections: Why, What changed, Scope, Tradeoffs (only when needed), Blast Radius, Verification. The PR template has them.
- Start the description with `Closes #<issue>` when the PR closes an issue.
- Verification names real commands or runs and what they showed. "It compiles" is not verification.
- Agents never approve PRs. A PR merges (squash) only when a human asks for the merge.
- One exception: Dependabot's patch and minor bumps, and its new builds of the same image tag, merge by themselves once every required check on `main` has passed. A major version, and any PR a person opened, still waits for a human. `.github/workflows/dependabot-auto-merge.yml` does this, and `test-merged-bumps.yml` runs the full tests on `main` afterwards.

### Decisions and names

- A big decision gets an ADR in `docs/adr/` before its code lands: a new service, data store, cloud service or external dependency, or any change to the approval gate or the safety checker. Use the `domain-modeling` skill.
- Add new domain terms to `GLOSSARY.md`.
- In the app, "workflow" means the task an Operator sets up (a use case in the code). In code and docs, write "n8n workflow" or "Jira workflow" for those, never "workflow" alone.

### Evidence

- Save rubric evidence (pipeline runs, SAST and DAST reports, load test results) in `docs/evidence/`, or link it from the PR.

### Secrets

- Never commit secrets, keys or tokens. Use Azure Key Vault or GitHub Actions secrets. `.env` files stay out of git.
- A made-up key in a test is built from pieces at run time, never written out whole.

### Writing for the sponsor or the professor

- Use plain language and short sentences, with no jargon and no em dashes. Run `unslop` on anything that leaves the team.

## What always needs a human

- Merging to `main`, except Dependabot's small bumps once the tests pass, deploying, and changing cloud resources or repository settings.
- Any message to the sponsor or the professor.
- Deleting data, or force-pushing a shared branch.
