# Every way platform-api writes a workflow in the platform's n8n, 3 Dec 2026

ADR 0058 says nobody changes a live workflow in the platform's n8n by hand, and only an Approver's yes moves a new version there (decisions 4 and 5). Point 4 of "Decided on 2 Dec 2026" lists what may still change the platform's n8n with no new yes. This page lists every call in platform-api that writes a workflow in the platform's n8n, and which of those it is.

**Result.** Every call is one of three kinds. Most change nothing an Approver must see (point 4). Three run only after an Approver's yes. Two only start a run of a version n8n already holds and change no workflow. Step S6 removed the rest: Made in n8n went, and staff access to the platform's n8n went, so nobody opens a workflow there any more. No call lets a person's change reach a live workflow without a yes, with or without a sandbox n8n.

## How it was found

`platform-api/tests/test_live_change_paths.py` reads platform-api's code and finds each call of a write method by its name (`change`, `write`, `put_back`, `publish`, `go_live`, `transfer`, `move`, `save_draft`, `save_workflow`, `keep_keys`, `keep_settings`, `create`, `triggers_live`, `delete_user`, `run_draft`, `retry`, `run_by_hand`, `create_credential`, `replace_lent_token`), whatever object it is called on, and each call of the helpers in `builder/in_n8n.py` that wrap them. Only a call on an object in the test's `NOT_N8N` list is left out. Each entry there says why the object reaches no n8n, such as the card library, the sandbox copies through the gateway, or a service whose own calls to n8n are scanned inside it. The test holds the table below and fails when the code and the table differ, so a new write must be classified before it can merge.

The same test holds three more rules, added on 3 Dec 2026 after a review:

- Every use of `try_beside`, `put_tried_live` and `put_live` is pinned, called or not, whatever it is called on. Only `BuilderTries` in `wiring.py` reaches the builder's, only `BesideDeploys.move` and `BesideDeploys.turn_on` reach `BuilderTries`, and only `Deploys._step` takes those steps, once the press was approved or approval was off (DG6).
- The n8n clients (`N8nApi`, `N8nClient`, `N8nWorkflows`) are built only in `wiring.py`, `bootstrap.py` and the simulation gateway.
- Every raw HTTP client built anywhere else is listed with what it reaches, and none reaches n8n. `N8nStarts`, `N8nWebhooks` and `N8nWaker` now take their client from `wiring.py`, or from the simulation gateway for its own waker, instead of building one.

The scan leaves out:

- Stopping and removing (`go_off`, `remove`, `archive`), which change no document. Pause and Turn off stay instant (decision 5), and the drift check turns a workflow off this way.
- `orchestration/n8n.py`, the client itself.
- `orchestration/sandbox.py`, `orchestration/simulation_gateway.py`, `orchestration/simulations.py` and `orchestration/mock_setup.py`, which run in the simulation gateway and reach only the sandbox n8n.

## The table

| Module | Function | Call | Kind | Why |
|---|---|---|---|---|
| `bootstrap.py` | `_upsert` | `place.client.save_workflow` | Exempt | The platform's own workflows from the repository, such as the error workflow. No person's workflow. |
| `bootstrap.py` | `load_into_n8n` | `client.run_by_hand` | Exempt | Bootstrap's probes of n8n's guards. Each is a throwaway workflow from the repository, run by hand and deleted again. No person's workflow. |
| `builder/drafted_workflows.py` | `DraftedWorkflows.set_up` | `n8n.save_draft` | Needs a yes, has it | A drafted workflow's set-up, run only by the job of an approved set-up approval (ADR 0051, step 9). |
| `builder/drafted_workflows.py` | `DraftedWorkflows._move_again` | `n8n.change` | Deploy | W16h A1: a newer revision of a new workflow's draft whose earlier deploy left it a draft in n8n, written over that workflow's draft under n8n's version compare. Only `DraftedWorkflows.move`, the move step of Deploy to live, calls it, once the press was approved or approval was off. A workflow live in n8n, or changed in n8n since, is refused. |
| `builder/planner_deploys.py` | `PlannerDeploys.move` | `n8n.save_draft` | Deploy | A Planner layout's move step of Deploy to live (ADR 0061, DG5), run only by `Deploys._step` once the press was approved or approval was off. Setting a layout up writes nothing in the platform's n8n. |
| `builder/in_n8n.py` | `write_in_n8n` | `n8n.change`, `put_back` | Helper | Classified by its callers below. |
| `builder/in_n8n.py` | `put_back` | `n8n.go_live` | Helper | Puts the version the records hold live back after a write n8n did not finish. |
| `builder/service.py` | `Builder._schedule_in_n8n` | `write_in_n8n` | Exempt | Save schedule changes only the Schedule Trigger's rule in the version in use, and Undo puts back the version before as it was, so neither drops an approved step (point 4). |
| `builder/service.py` | `Builder._put_in_use` | `self._n8n.put_back`, `put_back` | Exempt | Roll back to a version an Approver approved before, and Add the yes back (point 4). |
| `builder/service.py` | `Builder._bring_back` | `self._n8n.save_draft` | Exempt | Restore of a deleted workflow: the version in use, as the platform kept it. |
| `builder/service.py` | `Builder._follow_in_n8n` | `self._n8n.go_live` | Exempt | Turn on and Resume of the version in use (point 4). Pause and Turn off take it off. |
| `builder/service.py` | `Builder._write_approved` | `self._n8n.put_back` | Exempt | Put back the approved version on a workflow the drift check turned off: the version in use, the one an Approver approved, as the platform kept it, written over what n8n holds and read back by its run digest. It is point 4's roll back to a version an Approver approved before, and works where there is no sandbox n8n. |
| `builder/service.py` | `Builder.try_beside` | `self._n8n.put_back` | Deploy | A fix's or a change's new version as n8n's draft beside the live one, with its test run: the move and test steps of its Deploy to live (DG6). Tried, not deployed. |
| `builder/service.py` | `Builder.put_in_use_back` | `self._n8n.put_back` | Exempt | After a fix's or a change's deploy ended without going live, the version in use goes back over n8n's draft, with nothing live changed (ADR 0061, amended 6 Dec 2026, m6). The version check counts it only through the run digest n8n holds after the save, which must be the version in use's. |
| `builder/service.py` | `Builder.put_tried_live` | `self._n8n.put_back` | Deploy | The same version made live once its test run passed: the turn on of its Deploy to live, whose record reaches `on` (DG6). |
| `builder/moves.py` | `Moves.move` | `self._n8n.save_draft`, `self._n8n.go_live` | Exempt | A move off the shared run workflow onto a Planner layout from our own blocks (point 4). |
| `builder/moves.py` | `Moves.restore` | `self._n8n.save_draft`, `self._n8n.go_live` | Exempt | Restore to n8n: the version in use, as the platform kept it. |
| `builder/watchlist.py` | `Watchlist._schedule_in_n8n` | `write_in_n8n` | Exempt | The Software watchlist laid out again from our own blocks when its schedule or software changes (point 4). |
| `builder/watchlist.py` | `Watchlist.move_to_n8n` | `on.drafts.save_draft`, `on.drafts.go_live` | Exempt | The watchlist's move onto its own Planner layout (point 4). |
| `legacy_n8n_drain.py` | `LegacyN8nDrain._home`, `_back_on` | `self._api.transfer`, `self._api.write`, `self._n8n.go_live` | Exempt | Take back of a workflow held in someone's n8n space before staff access went. It comes home off, and its draft gets the platform's keys and the version in use's settings back. Only the version in use goes live again, and only when what n8n would run has the run digest the platform recorded for it. |
| `legacy_n8n_drain.py` | `LegacyN8nDrain._end` | `self._api.delete_user` | Exempt | Ends a staff account the platform made before staff access went. n8n moves its space to the platform's project, and every workflow that came from it is taken off before the record clears. |
| `orchestration/n8n_credentials.py` | `PlatformKeys._make`, `PlatformKeys.plant` | `self._api.create_credential` | Exempt | The platform's own keys, and the daily self-test's planted key. They change no workflow, and the credential sweep removes every key the platform didn't make. |
| `orchestration/n8n_credentials.py` | `PlatformKeys._lend` | `held.create_credential`, `held.replace_lent_token` | Exempt | The key of a system that signs in, which holds only a token that ends within the hour. It is the one key changed in place (ADR 0071). It changes no workflow, address or account. |
| `orchestration/n8n_starts.py` | `N8nStarts._run_draft` | `self._api.run_draft` | Runs | A test run of the draft the platform checked, by hand. Its notice blocks are pinned, so it writes nothing, and it changes no workflow. |
| `orchestration/n8n_starts.py` | `N8nStarts.retry` | `self._api.retry` | Runs | n8n's own retry of a run, on the version that ran. It changes no workflow, and every write in it still waits for its own yes. |

Step S6c deleted the holds code (`builder/n8n_holds.py`), the staff accounts code (`orchestration/n8n_staff.py`), and the Open in n8n and Take back routes. What they may have left on a deployed system is drained by `legacy_n8n_drain.py`, kept apart so it can go on its own: at start and each minute it takes back every held or stranded workflow and ends every staff account the platform made in its n8n, clearing each record only once n8n confirms the step, and it stops once nothing is left. n8n's public API can't disable a member or end their sessions, so after an account ends the drain reads every workflow that came from that space into the platform's project and takes it off, and the account's record clears only once n8n shows each of them off. Until then `builder/held_before.py` refuses every write and run on a workflow still held, and Pause still works. Azure was last deployed on 12 Nov 2026 (`2ea47c16`), before staff access came on 15 Nov (`282a486d`), so the drain is expected to find nothing there. Delete both once every deployed system has logged "the legacy n8n drain has nothing left". The `held_by`, `held_since` and `n8n_stranded_at` columns and the `builder.n8n_holds` table stay, so no record is lost.

## What each path records (DG7)

From DG7 each row of `PATHS` also says what makes the version it puts in the platform's n8n deployed, as the "Hold one meaning of deployed version" table of `docs/design/chat-first/DEPLOY-GATE-PLAN.md` says it. A run's first call finds that record through the run digest the platform stored for the n8n version the execution names (`builder/deploys.py`, `record_of`), and compares the settings n8n runs with against the record's.

- **deploy.** The deploy's own record: the drafted and Planner moves, the deploy's move step, and `put_tried_live`.
- **carried.** `carry` writes a carried record, only for the change its path may make: Save schedule in `Builder._publish` and `Watchlist._schedule_in_n8n` (`save_schedule`), Add the yes back in `Builder._republish` (`add_the_yes_back`), and the moves off the shared run workflow in `Moves.move` and `Watchlist.move_to_n8n` (`engine_move`). The test fails when the function a carried row names doesn't call `carry`, or when another function does.
- **matches.** No record: the version written has the run digest of one a record already makes deployed. Undo, Roll back and Put back, restoring a deleted workflow, Turn on and Resume, and the legacy drain's turn on. Undo and Roll back refuse a version no record makes deployed.
- **stops.** `Moves.restore`, after n8n lost its database, writes the version with the error workflow's new id, so its run digest is no record's and its runs stop at their first call until it is deployed again. An open point of DG7.
- **none.** No version of a person's workflow: keys, runs, the platform's own workflows, and the tried version beside the live one, which runs only as its deploy's test run.

## The drift check

`VersionsSweep` (`builder/sweep.py`) no longer keeps a version published in the platform's n8n as a new version. It also looks at drafts, and takes off a draft n8n runs. Each look at every workflow lists the platform's project and takes off each live workflow there that is neither a use case's nor the platform's own, with a log line naming it. A deleted use case's workflow counts as neither. Each look compares the run digest of what n8n runs with the one the platform recorded as it wrote the version in use. On a difference the platform didn't make, it turns the workflow off, marks it changed outside the platform with what changed, and records the turn-off in the workflow's moves (decision 5). `test_the_drift_check_never_keeps_a_change_made_in_n8n_as_a_version` holds this: no code makes a version published in n8n, the sweep writes no version, and it only reads n8n and turns workflows off. The ways back are Put back the approved version, which writes the version in use, the one an Approver approved, back to the platform's n8n and checks its read-back run digest, and a change through the sandbox, made from the approved version.

Roll back, Undo and Put back write only a version an Approver approved, or one point 4 lets the platform write (`builder/versions.py`, `approved`). A fix or a change after a yes, and a move onto a Planner layout, count by themselves. Version 1 counts as the workflow was set up: a set-up approval or a Planner layout, never a workflow made in n8n's editor. A schedule edit, Undo, roll back and the yes put back count as the version they were made from. A version kept from n8n's editor before the drift check never counts, so those three refuse it and send the person through a sandbox change.

## Where people edit

`wiring.n8n_editing_of` decides it. The platform's own n8n is never one of the answers, and `N8N_STAFF_ACCESS` is gone.

- Where a sandbox n8n with its editor is linked, people edit only there. A live workflow changes through the change record (`builder/changes.py`): a sandbox copy, Done, Send, an Approver's yes, the test run, then live. A new workflow from nothing starts with Build it in the sandbox (point 6), and Done reads it back as a drafted workflow.
- Where there is none, as on Azure today, nothing is offered. The change view says "Editing in n8n isn't available here." (decision 6).
