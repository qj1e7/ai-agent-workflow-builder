# Every way platform-api writes a workflow in the platform's n8n, 3 Dec 2026

ADR 0058 says nobody changes a live workflow in the platform's n8n by hand, and only an Approver's yes moves a new version there (decisions 4 and 5). Point 4 of "Decided on 2 Dec 2026" lists what may still change the platform's n8n with no new yes. This page lists every call in platform-api that writes a workflow in the platform's n8n, and which of those it is.

**Result.** Every call is one of two kinds. Most change nothing an Approver must see (point 4). Three run only after an Approver's yes. Step S6 removed the rest: Made in n8n went, and staff access to the platform's n8n went, so nobody opens a workflow there any more. No call lets a person's change reach a live workflow without a yes, with or without a sandbox n8n.

## How it was found

`platform-api/tests/test_live_change_paths.py` reads platform-api's code and finds each call of a write method on the platform's n8n client (`change`, `write`, `put_back`, `publish`, `go_live`, `transfer`, `move`, `save_draft`, `save_workflow`, `keep_keys`, `keep_settings`, `create`, `triggers_live`), and each call of the helpers in `builder/in_n8n.py` that wrap them. The test holds the table below and fails when the code and the table differ, so a new write must be classified before it can merge.

The scan leaves out:

- Stopping and removing (`go_off`, `remove`, `archive`), which change no document. Pause and Turn off stay instant (decision 5), and the drift check turns a workflow off this way.
- `orchestration/n8n.py`, the client itself.
- `orchestration/sandbox.py`, `orchestration/simulation_gateway.py` and `orchestration/mock_setup.py`, which run in the simulation gateway and reach only the sandbox n8n.

## The table

| Module | Function | Call | Kind | Why |
|---|---|---|---|---|
| `bootstrap.py` | `_upsert` | `place.client.save_workflow` | Exempt | The platform's own workflows from the repository, such as the error workflow. No person's workflow. |
| `builder/drafted_workflows.py` | `DraftedWorkflows.set_up` | `n8n.save_draft` | Needs a yes, has it | A drafted workflow's set-up, run only by the job of an approved set-up approval (ADR 0051, step 9). |
| `builder/in_n8n.py` | `write_in_n8n` | `n8n.change`, `put_back` | Helper | Classified by its callers below. |
| `builder/in_n8n.py` | `put_back` | `n8n.go_live` | Helper | Puts the version the records hold live back after a write n8n did not finish. |
| `builder/service.py` | `Builder._schedule_in_n8n` | `write_in_n8n` | Exempt | Save schedule changes only the Schedule Trigger's rule in the version in use, and Undo puts back the version before as it was, so neither drops an approved step (point 4). |
| `builder/service.py` | `Builder._put_in_use` | `self._n8n.put_back`, `put_back` | Exempt | Roll back to a version an Approver approved before, and Add the yes back (point 4). |
| `builder/service.py` | `Builder._bring_back` | `self._n8n.save_draft` | Exempt | Restore of a deleted workflow: the version in use, as the platform kept it. |
| `builder/service.py` | `Builder._follow_in_n8n` | `self._n8n.go_live` | Exempt | Turn on and Resume of the version in use (point 4). Pause and Turn off take it off. |
| `builder/service.py` | `Builder._draft_in_n8n` | `n8n.save_draft` | Exempt | A new workflow the Planner laid out from our own blocks (point 4). |
| `builder/service.py` | `Builder._write_approved` | `self._n8n.put_back` | Exempt | Put back the approved version on a workflow the drift check turned off: the version in use, the one an Approver approved, as the platform kept it, written over what n8n holds and read back by its run digest. It is point 4's roll back to a version an Approver approved before, and works where there is no sandbox n8n. |
| `builder/service.py` | `Builder.try_beside` | `self._n8n.put_back` | Needs a yes, has it | A fix's or a change's new version as n8n's draft beside the live one, for the test run. Called only through `BuilderTries`, from Fix it for me and the change record after their approval. |
| `builder/service.py` | `Builder.put_tried_live` | `self._n8n.put_back` | Needs a yes, has it | The same version made live once its test run passed. |
| `builder/moves.py` | `Moves.move` | `self._n8n.save_draft`, `self._n8n.go_live` | Exempt | A move off the shared run workflow onto a Planner layout from our own blocks (point 4). |
| `builder/moves.py` | `Moves.restore` | `self._n8n.save_draft`, `self._n8n.go_live` | Exempt | Restore to n8n: the version in use, as the platform kept it. |
| `builder/watchlist.py` | `Watchlist._schedule_in_n8n` | `write_in_n8n` | Exempt | The Software watchlist laid out again from our own blocks when its schedule or software changes (point 4). |
| `builder/watchlist.py` | `Watchlist.move_to_n8n` | `on.drafts.save_draft`, `on.drafts.go_live` | Exempt | The watchlist's move onto its own Planner layout (point 4). |
| `legacy_n8n_drain.py` | `LegacyN8nDrain._home`, `_back_on` | `self._api.transfer`, `self._api.write`, `self._n8n.go_live` | Exempt | Take back of a workflow held in someone's n8n space before staff access went. It comes home off, its draft gets the platform's keys and the version in use's settings back, and only the version in use, as the platform kept it, goes live again. |

Step S6c deleted the holds code (`builder/n8n_holds.py`), the staff accounts code (`orchestration/n8n_staff.py`), and the Open in n8n and Take back routes. What they may have left on a deployed system is drained by `legacy_n8n_drain.py`, kept apart so it can go on its own: at start and each minute it takes back every held or stranded workflow and ends every staff account the platform made in its n8n, clearing each record only once n8n confirms the step, and it stops once nothing is left. n8n's public API can't disable a member or end their sessions, so after an account ends the drain reads every workflow that came from that space into the platform's project and takes it off, and the account's record clears only once n8n shows each of them off. Until then `builder/held_before.py` refuses every write and run on a workflow still held, and Pause still works. Azure was last deployed on 12 Nov 2026 (`2ea47c16`), before staff access came on 15 Nov (`282a486d`), so the drain is expected to find nothing there. Delete both once every deployed system has logged "the legacy n8n drain has nothing left". The `held_by`, `held_since` and `n8n_stranded_at` columns and the `builder.n8n_holds` table stay, so no record is lost.

## The drift check

`VersionsSweep` (`builder/sweep.py`) no longer keeps a version published in the platform's n8n as a new version. Each look compares the run digest of what n8n runs with the one the platform recorded as it wrote the version in use. On a difference the platform didn't make, it turns the workflow off, marks it changed outside the platform with what changed, and records the turn-off in the workflow's moves (decision 5). `test_the_drift_check_never_keeps_a_change_made_in_n8n_as_a_version` holds this: no code makes a version published in n8n, the sweep writes no version, and it only reads n8n and turns workflows off. The ways back are Put back the approved version, which writes the version in use, the one an Approver approved, back to the platform's n8n and checks its read-back run digest, and a change through the sandbox, made from the approved version.

## Where people edit

`wiring.n8n_editing_of` decides it. The platform's own n8n is never one of the answers, and `N8N_STAFF_ACCESS` is gone.

- Where a sandbox n8n with its editor is linked, people edit only there. A live workflow changes through the change record (`builder/changes.py`): a sandbox copy, Done, Send, an Approver's yes, the test run, then live. A new workflow from nothing starts with Build it in the sandbox (point 6), and Done reads it back as a drafted workflow.
- Where there is none, as on Azure today, nothing is offered. The change view says "Editing in n8n isn't available here." (decision 6).
