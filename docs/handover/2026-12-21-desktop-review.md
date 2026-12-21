# Desktop review and implementation handoff

21 December 2026 · Windows desktop Chrome · Review baseline `621a93c2` · Handoff base `a49186fe`

## Start here

Activity makes it easy to find a stopped step, and a real team request went from creation to reply and closure. Both attempts to draft a Jira workflow through chat timed out, and the only suggested starter led to a generic workflow list. With controlled responses, the Portal also displayed a different pending approval under an old link, put an answer under the wrong question and claimed a rejected draft was saved. I would hold a wider rollout until reviewers can trust what they are approving and creators can recover their work.

**Usability 6/10 · Stability 5/10 · Design 8/10**

34 findings from the reviewed build. 15 high, 16 medium, 3 low. No critical incident was confirmed. F01 to F34 identify findings in this document. They are independent of GitHub issue numbers.

## What changed since the review

The base branch includes [PR 631](https://github.com/qj1e7/ai-agent-workflow-builder/pull/631), merged after the reviewed revision. The following notes come from reading the newer source. The browser tests ran against the earlier build.

- **F15** · Approvals now handles draft loading and failures with Try again. Check that regression first, then independently reproduce the Home and Workflows cases.
- **F25** · Activity now polls less often when idle. Workflow detail passes a use case ID. Measure the current request size and cadence with idle and active runs before considering further work.
- **F08, F10, F11 and F20** · Relevant files changed. Inspect current version matching, the Jira proposal, recovery controls and Teams error handling before editing. An old approval record cannot establish the current writer’s output.

## How to use this handoff

1. Read `AGENTS.md` and the relevant accepted ADRs. Scope this work to desktop. Keep approval policy and deployment gates intact.
2. Pick a finding below. Reproduce it against the current branch with fixtures or test doubles. Treat the source paths and line numbers as pointers into the reviewed revision. A suggested fix is a proposal. Confirm intended behavior before changing it.
3. Add a failing regression test for each confirmed bug, make the smallest relevant change, then run the targeted suite and try the affected desktop journey. For copy and navigation, verify the exact text, destination and recovery action.
4. Track the outcome per ID as reproduced, fixed, already resolved, intentional or still unverified. Record the test command and evidence. Keep unrelated work separate.
5. Reproduction notes describe the original tests. Use simulated integrations for regression tests. This document grants no authority to write to live systems, change credentials, approve, delete or deploy.

## Recommended order and acceptance checks

### 1. Pin every approval to the request the reviewer opened.

Keep the approval-off warning independent of the capabilities service. In a two-request test, the old URL must never display the newer action buttons. An outage must leave both the known policy and a retry path visible.

Findings · F01, F02, F15, F19

### 2. Make chat reliable and recoverable.

Handle timeout responses as failed tasks with an editable retry. Isolate conversations, clear old edit targets and wait for the server before claiming a save. Replay out-of-order replies and a 409. Confirm that the correct card survives.

Findings · F03, F04, F05, F22, F23, F30, F33

### 3. Make the review match what will actually run.

Classify unknown steps honestly, name approval thresholds on writes, keep run evidence version-specific and stop on indeterminate checks. Verify no unresolved Jira expression reaches the final preview. Test 20 and 21 records and a version with no runs.

Findings · F06, F07, F08, F09, F10, F34

### 4. Give users a way to repair a failed workflow.

Start with the three stopped checks on the missing url field. Open the failed step or hand it to support. Call the current editor Change schedule. Hide the broken practice Jira entry when the service is unavailable.

Findings · F11, F16

### 5. Name external effects before the click.

Show the Teams destination before saving a request. Clear manually entered keys on provider changes. Explain untested saves and account effects. A pending write must never offer a cancellation the server cannot honor.

Findings · F12, F13, F14, F17, F18, F21

## Evidence and severity

Local means the running app or its saved history. Live write denotes a new persisted team interaction. Fixture means controlled browser responses, including simulated outages. Isolated test means a function ran with test doubles. Source means an implementation risk identified by inspection. The latter three methods do not prove a live incident.

High means a core task can fail, lose work or mislead a decision about a consequential action. Medium means material friction or an uncertain secondary state with a workaround. Low means local friction or noise. I found no confirmed unauthorized change or irreversible data loss warranting Critical.

## Findings

Each finding includes the observed behavior or risk, how to reproduce it, a proposed change and the relevant files. The original numbering is stable across the review and this handoff.

### F01 · Approvals · old link

**High · Bug · Fixture**

An old link can show a different pending decision with active buttons. The test did not submit a decision or establish a server authorization bypass.

**Reproduce**

Simulate two separate Ask an Approver steps on run_01JB8. Use two responses to represent the two decisions. Give apr_OLD an approved card and no decision rights. Keep apr_01JB8 pending for Bob. Visit /approvals/apr_OLD. The new LangGraph proposal and Approve appear under the old URL.

**Suggested fix**

Pass the URL ID through the run page. Render the old decision read-only and link to the new one. Reset decision state by approval ID.

**Code references**

- `portal/src/screens/run/RunPage.tsx:110–115`
- `portal/src/screens/run/useRunStory.ts:14–17,124–133`
- `portal/src/screens/run/decision.ts:115–147`

### F02 · Approval warning

**High · Bug · Fixture**

A failed capability lookup hides the explicit “Approval is off” warning. The Approval tab also disappears and its URL shows People.

**Reproduce**

Serve settings/me.approval_off.json. Open /settings?tab=approval with /capabilities healthy, then return 503 on a fresh load. The warning and tab disappear. The real setting remained Always ask.

**Suggested fix**

Render the warning from /me. Show loading or Retry in the requested tab until its capabilities are known.

**Code references**

- `portal/src/shell/ApprovalBanner.tsx:15–18`
- `portal/src/api/settingsQueries.ts:178–184`
- `portal/src/screens/settings/settings.ts:58–61`

### F03 · Planner · New chat

**High · Bug · Fixture**

A delayed answer to A is displayed under B. The correct answer to B then disappears.

**Reproduce**

Hold both /planner/answer responses. Send A, click New chat, send B, then release A followed by B. The last visible pair is B and “Answer to A only”.

**Suggested fix**

Key completions and failures by chat and message ID. Ignore abandoned calls and test both arrival orders.

**Code references**

- `portal/src/screens/home/ChatProvider.tsx:96–108`
- `portal/src/screens/home/threadState.ts:58–59,77–78`

### F04 · Home · Saved drafts

**High · Bug · Fixture**

“Your draft is saved” appeared after the save failed with 409. The latest changes can be lost.

**Reproduce**

Open a setup card using planner/answer.setup_card.json with similar set to null. Reject PUT /drafts/{id} with the 20-draft response. Press New chat. The success toast persists after rejection.

**Suggested fix**

Await the save before clearing the card. Keep the edited values and offer Retry or Copy on failure.

**Code references**

- `portal/src/screens/home/ChatProvider.tsx:166–175`
- `portal/src/screens/home/SetupCard.tsx:578–589,619–629`
- `platform-api/src/platform_api/builder/drafts_http.py:25–38`

### F05 · Workflows · New workflow

**High · Bug · Fixture**

The button can leave the composer editing a different, existing workflow.

**Reproduce**

Open builder/drafted.ready.json. Click Ask for a change, then Workflows → New workflow. The box still says “Changing ‘Release check’, revision 2”. The next text targets that draft.

**Suggested fix**

Start a separate creation session. Preserve the old conversation under Resume. Clear the edit target before accepting input.

**Code references**

- `portal/src/screens/workflows/WorkflowsPage.tsx:326–330`
- `portal/src/screens/home/ChatProvider.tsx:142–157`

### F06 · Workflow · Overview

**High · Bug · Fixture**

The Reads row includes unknown operations, even “Resolve incidents”. Someone assessing impact could mistake a change for a read.

**Reproduce**

Open /workflows/uc_01JD0 using builder/use-case.ask-above.json and an empty drafted list. Both generic steps appear as Reads although the checker describes their effects as unknown.

**Suggested fix**

List only proven reads. Show unclassified operations under “Effects unknown” and link to the affected steps.

**Code references**

- `portal/src/screens/workflows/Overview.tsx:18–26`
- `contracts/fixtures/builder/use-case.ask-above.json:94–123`

### F07 · Workflow · Steps

**High · Content · Fixture**

“Writes after approval” overstates protection where a gate asks only above a threshold.

**Reproduce**

In cards/use-case.json set the approval block’s asks_above to 20. Steps displays “Bob, above 20 records” followed by the unconditional write label. A verified cumulative count of 20 or fewer can proceed without that decision.

**Suggested fix**

State the condition on the write too. Ask above 20 records or whenever the count cannot be verified. Test 20, 21 and an unknown count.

**Code references**

- `portal/src/screens/workflows/line.ts:31–38`
- `platform-api/src/platform_api/builder/cards.py:488–501`

### F08 · Workflow · Steps

**High · Bug · Fixture**

A new version can display Done marks from an older version that used the same step names.

**Reproduce**

Change only the version returned for the live release workflow from 1 to 2 in the browser. Keep all runs at version 1. Open Steps. Version 2 shows the prior run’s completed steps.

**Suggested fix**

Match use_case_id and use_case_version before drawing status. Show “No live runs for version 2” with a link to the previous run.

**Code references**

- `portal/src/screens/workflows/WorkflowPage.tsx:235–236`
- `portal/src/screens/workflows/workflow.ts:271–278`
- `portal/src/screens/workflows/flow.ts:54–65`

### F09 · Draft · practice checks

**Medium · Bug · Isolated test**

The ordinary send path proceeds when the simulation is unresolved or still running at the polling limit. This concerns practice checks only.

**Reproduce**

Invoke trySend with an undefined result, then a continuously running result. Replace deploy, read and the timer with test doubles. Both paths invoked the deploy function once, after 0 and 200 waits respectively. The waits were simulated. No server approval or deployment was attempted.

**Suggested fix**

Represent pending, unavailable, failed and timed out separately. Require Retry or explicit Send anyway for an indeterminate check. Keep the server’s independent checks.

**Code references**

- `portal/src/screens/workflows/DraftActions.tsx:63–85`
- `portal/src/screens/drafted/send.ts:42–60,78–82,119–149`

### F10 · Run · Jira proposal

**High · Bug · Local**

A historical approval shows the literal title “New langgraph release {{ $json.name ?? $json.id }}” despite having release data. The run reports a ticket was created. The remote ticket title was not independently checked.

**Reproduce**

Open Activity → Done → 20 Dec, 21:45 → What was approved. Compare title, body and the first release. The unresolved text appears twice. Origin could be generated configuration or a literal supplied by its author. For a portable fixture, give the proposed subject an unresolved expression and provide a real value for the referenced release field.

**Suggested fix**

Flag unresolved expressions before review. Show the final rendered subject and body. Use those same values for approval and writing. Add a regression test using that run.

**Code references**

- `n8n-node-pack/src/nodes/ProposeChange.node.ts:64–73`
- `platform-api/src/platform_api/orchestration/jira.py:243–245`
- `platform-api/src/platform_api/orchestration/jira_rest.py:553`

### F11 · Run · recovery

**High · UX · Local**

The troubleshooter tells Alice to fix a field, but the Change action on this draft edits only the schedule. Three checks already failed on the same field.

**Reproduce**

Open the 20 Dec 22:20 stopped check → Open the workflow → More → Change. The problem is missing “url” in Propose release ticket. The editor asks “Which day should it run?” For a portable fixture, omit url from the release read step and open the failed check as the owner.

**Suggested fix**

Route directly to an editable draft at the failed step. When step editing is unavailable, offer a support handoff with the failed field. Rename the current action Change schedule.

**Code references**

- `portal/src/screens/workflows/WorkflowPage.tsx:243,350`
- `portal/src/screens/home/edit.ts:76–94`

### F12 · Advanced · provider

**High · Bug · Local**

A manually pasted API key remains in the field across provider changes. The next Connect request could use it for the wrong service.

**Reproduce**

Select OpenAI, enter only the dummy text “TEST - please ignore”, then select Anthropic. The field retained the value. I did not press Connect or send that value. This is distinct from reuse of a stored key.

**Suggested fix**

Clear and remask manually entered secrets when the provider or address changes. Bind any pending result to its original destination.

**Code references**

- `portal/src/screens/settings/ModelTab.tsx:274–288,397–403,440–452`

### F13 · Connections · Test connection

**Medium · UX · Source**

Testing also saves. The promise that nothing changes until a test passes is false when a connector has no test.

**Reproduce**

Open Add a system → Zendesk. Inspect the Test connection handler and the existing missing-test case. The handler uses PUT, and the test expects the system to be saved as not_tested. No key was saved during review.

**Suggested fix**

Label the action Test and save. Ask explicitly before keeping an untested credential. Use Done only to close a confirmed result.

**Code references**

- `portal/src/screens/settings/SystemForm.tsx:198–213,241–260`
- `portal/src/screens/settings/systems.ts:169–170`
- `portal/src/api/capabilityQueries.ts:66–71`
- `platform-api/tests/test_system_keys.py:677–685`

### F14 · People · Operator role

**High · UX · Source**

Undo can restore Operator without restoring n8n access. The separate account cleanup may still end the sandbox account.

**Reproduce**

Trace another eligible Admin who is also an Operator with sandbox access and is not the last Operator. Removing Operator clears access. Undo sets only the role. No account or role was changed.

**Suggested fix**

Explain both effects before confirmation. Label the reversal “Restore Operator role only” when that is all it does. Link to separate reprovisioning.

**Code references**

- `portal/src/screens/settings/PeopleTab.tsx:173–196`
- `platform-api/src/platform_api/orchestration/people.py:276–284`
- `platform-api/src/platform_api/orchestration/sandbox_staff.py:289–312`

### F15 · Draft and request reads

**High · Bug · Fixture**

> Retest first. PR 631 changed the Approvals case. Check Home and Workflows separately.

Failures look like a lost draft, no pending requests or an incomplete list. “That draft is gone” on an outage can prompt duplicate work.

**Reproduce**

Return 503 for /drafted-workflows/{id} on /?drafted=dw_01JDRAFTRELEASE. Then fail the list on /approvals and /workflows. The first view says gone, You asked says nothing is waiting and Workflows renders without the unavailable rows.

**Suggested fix**

Reserve gone for a confirmed 404. Give each data source an independent loading and error state. Keep the draft URL, last known data and a Retry button.

**Code references**

- `portal/src/screens/home/HomePage.tsx:194,219–223`
- `portal/src/screens/approvals/ApprovalsPage.tsx:45–47,85–93`
- `portal/src/screens/workflows/WorkflowsPage.tsx:232–245`

### F16 · Jira · navigation

**Medium · Bug · Local**

The visible Jira link leads to a practice list unavailable in this configuration. Real Jira passed Check now.

**Reproduce**

Click Jira → Try again. Both reads of /api/v1/mock-jira/tickets return 404. The direct /jira/TEST-123 route fails too. /config.json contains mode only. The running API omits both practice operations.

**Suggested fix**

Expose the configured Jira mode from the API. Hide the practice entry when absent. Let a stale link explain the mode and return to Workflows. Verify Compose passes the browse URL to the Portal when available.

**Code references**

- `portal/src/shell/Rail.tsx:97,194`
- `platform-api/src/platform_api/app.py:160–162`
- `deploy/compose.yaml:464,614–629`
- `portal/nginx/16-portal-auth.envsh:53–57`

### F17 · Connections · pending actions

**Medium · UX · Source**

Keep the key or Cancel can dismiss a pending operation even though a removal or Teams test and save can still complete.

**Reproduce**

Inspect the pending states in RemoveAsk and TeamsPostForm. The primary button is busy but the secondary action only resets or closes the UI. Reproduce with delayed fake handlers only.

**Suggested fix**

Disable ambiguous cancellation after submission. If dismissal is needed, say “Close while saving” and report the real outcome after the form closes.

**Code references**

- `portal/src/screens/settings/RemoveKey.tsx:41–46,75–83,97–103`
- `portal/src/screens/settings/TeamsPosts.tsx:60–84,133–139`

### F18 · Ask the team · external notice

**High · UX · Live write**

“Save the request” also sends a real Teams notification. The form says the team will see the request, but gives no destination or explicit notice of the post until after submission.

**Reproduce**

For a repeat test, use a test webhook. Ask the Planner for an unsupported task. Choose Ask the team and inspect the note field. On WAB-01, clicking Save the request posted through the configured fallback channel. The card links to the note without copying its contents.

**Suggested fix**

When a channel is connected, say “Save and notify Teams” and name the destination before submitting. If it is a fallback channel, identify it. Keep the request text out of the card. Permit an explicit test label for training.

**Code references**

- `portal/src/screens/home/AskTheTeam.tsx:56–65,93–103`
- `platform-api/src/platform_api/orchestration/teams_posts.py:137–153`
- `platform-api/src/platform_api/orchestration/team_request_card.py:38–58`

### F19 · Run · approval load

**Medium · Bug · Fixture**

A failed approval detail read leaves “Loading the approval” even after repeated errors. There is no targeted Retry.

**Reproduce**

Use views/success.awaiting_approval.json and its events. Return 503 for /approvals/apr_01JB8 on /runs/run_01JB8. After three 503s over about 4.8 seconds the card is still loading. The fixture stream also reported reconnecting, so this is a partial outage test.

**Suggested fix**

Pass query error and retry state through useRunStory. Keep the known waiting status while offering Retry approval.

**Code references**

- `portal/src/screens/run/useRunStory.ts:124–133`
- `portal/src/screens/run/RunPage.tsx:288–307`

### F20 · Teams · drawer

**Medium · Bug · Fixture**

A 503 eventually becomes “No messages yet”. The practice drawer also promises stopped-run messages when real Teams may receive them instead.

**Reproduce**

Fail /teams-stub/messages at first load, open Teams, wait through retries. Compare with the genuine empty list. Both give the same reassurance. In this setup the approval channel is connected.

**Suggested fix**

Show “Can’t load practice messages” with Retry. Mark the rail entry Practice Teams and explain which actions are real and where live notices go.

**Code references**

- `portal/src/shell/TeamsPanel.tsx:19,188–211`
- `platform-api/src/platform_api/orchestration/teams_posts.py:97–105,119–126`

### F21 · Advanced · health

**Medium · UX · Fixture**

A green Connected label survives loss of the connection health service. Users cannot tell how fresh the evidence is.

**Reproduce**

Keep /settings/model successful. Fail /settings/connections on a cold Advanced load. Three 503 responses later it still says Connected. The saved model is present, so the intended meaning of Connected is ambiguous.

**Suggested fix**

Separate Configured from Verified. Include a last-checked time and an unavailable state. Keep the existing model editable.

**Code references**

- `portal/src/screens/settings/ModelTab.tsx:77–79,110,175–186`

### F22 · Planner · long requests

**Medium · UX · Local**

A pasted instruction is silently cut at 2,000 characters. A qualification at the end can disappear.

**Reproduce**

Paste 2,000 letters followed by “ DO NOT POST” into the composer. Only the letters remain and there is no counter or warning. No request was sent.

**Suggested fix**

Keep the full paste visible. Explain the limit, count the overflow and block Send until the text fits.

**Code references**

- `portal/src/screens/home/PlannerBox.tsx:67–80`

### F23 · Planner · Examples

**Medium · UX · Fixture**

Selecting an example sends immediately and destroys existing unsent text, even on failure. The first tour step says only Enter or Send submits.

**Reproduce**

Type a custom request. Choose Examples → Keep track of the LangGraph version. Return 503 to its request. The composer is empty under “That didn’t send”.

**Suggested fix**

Insert the example for review, with undo if it replaces text. Alternatively keep the original until the example succeeds and label the immediate action.

**Code references**

- `portal/src/screens/home/HomePage.tsx:347–351`
- `portal/src/screens/home/chatState.ts:95–96`
- `portal/src/tour/steps.ts:44`

### F24 · Workflows · search

**Medium · UX · Local**

Back clears the search. Users must find their place again each time they inspect a result.

**Reproduce**

Search “langgraph” to get two rows. Open one and use browser Back. The field clears and all three original results return. The Activity header link correctly restored Skipped in a separate check.

**Suggested fix**

Keep query and state in URL search parameters. Restore focus and scroll to the opened row.

**Code references**

- `portal/src/screens/workflows/WorkflowsPage.tsx:217–218`
- `portal/src/shell/Header.tsx:20–35`

### F25 · Activity · refresh

**Medium · Performance · Local**

> Retest first. PR 631 changed idle polling and scoping on the detail page. The figures below are the old measurements.

The client repeatedly downloads all runs. Rendering 50 at a time offers no network saving. Overhead will grow with history.

**Reproduce**

Leave Activity open. GET /runs repeated at 0, 3,042 and 6,056 ms. Before the new test run, the nine-run JSON body measured 5,050 bytes. Workflow detail also asks for all runs every 15 seconds. No large-history slowdown was measured.

**Suggested fix**

Use cursor-based summaries, filter by workflow and version on the server and refresh changes since the last response. Pause unnecessary polling in the background.

**Code references**

- `portal/src/screens/activity/ActivityPage.tsx:45–55`
- `portal/src/api/queries.ts:87–95`
- `portal/src/screens/workflows/WorkflowPage.tsx:189`
- `platform-api/src/platform_api/orchestration/store.py:338–345`

### F26 · Home · Needs you

**Medium · Bug · Source**

A selected filter can keep hiding the last remaining item after the filter controls disappear.

**Reproduce**

Use a simulated refresh from an issue and an approval to only the approval. Leave Issues selected. The filter bar depends on total count, while the list still applies the previous selection.

**Suggested fix**

Return to All when the filters disappear, or keep the active filter and a clear button visible.

**Code references**

- `portal/src/screens/home/NeedsBlock.tsx:28–50`

### F27 · People · input

**Low · UX · Fixture**

A malformed email reaches the request layer before the form flags it. A transient outage masks the format error.

**Reproduce**

Intercept POST /people in a test browser first. Enter invalid-format and a dummy name, then Add. Chrome reports typeMismatch. The request was intercepted locally, and a 503 produced a generic platform message. The server normally validates the address.

**Suggested fix**

Check the email field’s validity before submission. Show a work-email example beside the field. Keep server validation.

**Code references**

- `portal/src/screens/settings/PeopleTab.tsx:523,567`

### F28 · Help and onboarding

**Low · Content · Local**

Setup instructions point to a top-right flag and user menu. Both are at the foot of the left rail. The Planner description understates general workflow creation.

**Reproduce**

Follow README onboarding on a fresh desktop load, then open the person menu → What it can do → Agents → Planner. The description centers on watchlists. Bob also has Admin in this installation, unlike the quick-start example.

**Suggested fix**

Update the guide and task examples. Explain the dev identities as examples and surface What it can do next to Examples.

**Code references**

- `README.md`
- `portal/src/shell/Rail.tsx:191–200`
- `portal/src/screens/agents/agents.ts:15–23`
- `portal/src/screens/agents/WhatItCanDoPage.tsx:28`

### F29 · Portal · console

**Low · Bug · Local**

Chrome logs an unrecognized Permissions-Policy feature on every full load. It adds noise during diagnosis.

**Reproduce**

Open any Portal page in Chrome and inspect the console. The reported feature is interest-cohort. No visible failure was tied to the warning.

**Suggested fix**

Remove the obsolete directive from the template and assert a clean normal page load in the browser smoke test.

**Code references**

- `portal/nginx/default.conf.template:21`

### F30 · Planner · timeout recovery

**High · Performance · Local**

Two realistic Jira workflow requests timed out with HTTP 200. The only starter offered software monitoring. In this setup it opened a generic list. There was no Retry button.

**Reproduce**

In Home ask for a manually triggered Jira ticket in KAN after approval. A detailed request took 12.76 s and a shorter one 13.21 s. Both returned answer=offline. The TaskRead stage logged OpenAITimeoutError at 18:22:59 and 18:23:57 UTC on 20 Dec. No record was created through chat. The separate draft API returned 202 and produced WAB-02 in 22.49 s. For a deterministic test, stub a successful HTTP response with answer=offline and assert that the user can retry with the same request.

**Suggested fix**

Keep the exact text in an editable retry action. Offer a relevant draft path. Count offline replies as failed tasks in metrics. Investigate the read timeout separately from the workflow drafter.

**Code references**

- `platform-api/src/platform_api/builder/planning.py:299–306`
- `portal/src/screens/home/AnswerCards.tsx:520–546`
- `portal/src/shell/routes.tsx:189–217`
- `agent-runtime/src/agent_runtime/api.py:237–254`

### F31 · Following up · closure

**Medium · UX · Live write**

After an asker marks a request Done, feedback says “Added.” and Mark done is still offered on reload. The handler appears to allow a second note and a new closure date on repeat submission.

**Reproduce**

Use an open test request like WAB-01 and sign in as its asker. Submit a closure note with Mark done. Reload. The badge says Done and the same action is available. I did not submit a second closure. Continued notes may be intentional.

**Suggested fix**

Confirm “Marked done” and remove the redundant action once closed. If reopening is intended, give it an explicit action and explain it.

**Code references**

- `portal/src/screens/workflows/RequestView.tsx:144–187`
- `platform-api/src/platform_api/builder/team_requests.py:461–505`

### F32 · Team requests · discoverability

**Medium · UX · Live write**

The responder can open a request by link but has no visible team inbox on Workflows. If the notification is lost, the backup route to find that request is unclear.

**Reproduce**

Alice saved WAB-01. Bob saw zero request links on Workflows. Opening its URL worked and he could reply. Following up shows the asker’s own requests by design. The API already exposes the full list.

**Suggested fix**

Add a compact Team requests filter or inbox for responders. Keep the existing personal list. Access by direct link already works.

**Code references**

- `portal/src/screens/workflows/Sections.tsx:65–91`
- `portal/src/api/requestQueries.ts:9–17`
- `platform-api/src/platform_api/builder/team_requests_http.py:67–79`

### F33 · Draft · refresh

**Medium · UX · Local**

Refreshing a reopened draft drops the user back at a blank Home. The record survives. A copied address also loses the draft ID after it opens.

**Reproduce**

Open a saved test draft like WAB-02 from Workflows as Alice. Wait for revision 2. The address changes from /?drafted=… to /. Reload. The card disappears. Reopen it through Workflows to recover it. Clearing the query is deliberate in code. Its effect on resuming work is the concern.

**Suggested fix**

Keep a stable draft address while its card is active or offer an obvious Resume last draft action. Test refresh, shared links and browser history.

**Code references**

- `portal/src/screens/home/HomePage.tsx:211–230`

### F34 · Draft · risk wording

**Medium · Content · Local**

“Nothing looks risky” sounds like a successful test. WAB-02 can create a Jira issue after approval, and no practice copy was available. The phrase only counts a category of review notes.

**Reproduce**

Open a Jira draft with one approval step and unavailable simulation, like WAB-02. Compare Safety check with Checks. The first has a broad reassurance and the second says practice copies are unavailable. The checks cover different things, so both underlying results can be correct.

**Suggested fix**

Use “No additional risk flags”. Put “Can create one Jira ticket after approval” and “Practice test unavailable” beside it. Explain the independent pre-deployment test.

**Code references**

- `portal/src/screens/drafted/drafted.ts:255–263`

## What to remove or simplify

**Remove the broken practice Jira entry from live mode.** Keep practice tickets in a clearly labelled training area. A second Jira destination that always fails undermines the working connection.

**Show recent workflows once.** The same two live workflows appeared in the rail and Home. Use the freed Home space for two useful starter tasks or Resume draft.

**Combine duplicate proposal summaries.** One exact before-and-after preview, one explanation of who decides and one expandable source record are enough. Keep the full audit record available.

**Put checks in one place and name their purposes.** Lead with Permissions and Test results. Replace repeated status headings and generic Check again prompts with the failed field and the next action.

**Move technical detail behind the task.** Users need to know whether a task is possible. Surface Tasks beside Examples and place the agent catalog, tool names, block internals and Replay under details.

**Shorten first-run guidance.** Start with describing a task, reviewing the proposed change and finding its run. Offer administration and impersonation guidance only when needed. Keep the existing tour available.

**Group connections by service.** Show Jira reads and approved writes together. Keep the different account owners visible. Put Teams routing, test status and practice history under clearly named sections.

## Page and feature coverage

Portal routes are defined in portal/src/shell/routes.tsx (lines 186–296). Authentication and connector returns also pass through portal/src/main.tsx, portal/src/api/oidc.ts and portal/src/connect/signInReturn.ts. A colon inside a path marks a variable. The tab names after a query parameter are alternative values.

### Home and Planner

`/ · /?draft=… · /?drafted=… · /?change=…`

Local + controlled examples · F03, F04, F05, F15, F22, F23, F26, F30

**Worked well**

One obvious starting point. Alice saw a stopped run worth investigating. Bob saw his approval queue and the Planner gave him role-specific examples. Empty input stayed local, Unicode and punctuation rendered, and the conversation showed Working on it.

**Problem**

Both Jira drafting attempts timed out. The most damaging failure is a convincing answer under the wrong question. Unsent input can vanish, a failed save can claim success and a temporary draft outage can look permanent. The large empty composer offers little guidance until Examples is opened.

**Recommendation**

Keep the box and Needs you. Put two role-specific starters beside it. Make the target workflow explicit on every edit and retain a recoverable local draft until the server acknowledges it.

### Draft workspace

`Home side panel · Steps, Overview, Safety check, Checks`

Local + controlled examples + isolated tests · F05, F06, F07, F09, F33, F34

**Worked well**

The side-by-side chat and workflow clearly connect a request to its steps. I reopened WAB-02 from Workflows and answered “Any Approver on the team”. Revision 2 persisted. All four tabs worked. A five-step example also made the point of approval easy to see.

**Problem**

Safety check says “Nothing looks risky” while Checks says practice copies are unavailable. Reload drops the card from view. In two isolated cases the send function proceeded without a settled practice result.

**Recommendation**

Rename the tabs Permissions and Test results. Put a short “What can change” summary above the primary action. Keep block names and sandbox editing under technical details.

### Workflows

`/workflows`

Local + controlled examples · F05, F15, F24, F33

**Worked well**

Search, state filters and Show all workflows make quick triage possible. The initial list held two live workflows and one draft. Spaces showed all three. A 2,010-character query and symbols gave a useful no-match state.

**Problem**

Search is lost on Back. New workflow can resume editing an old one. An empty list points newcomers to the Watchlist even when no watchlist exists.

**Recommendation**

Persist filter and query, start a distinct creation flow and give the empty state one direct action. The state pills are worth keeping.

### Team requests and Following up

`/workflows?request=:requestId · Home → Ask the team`

Live write · F18, F31, F32

**Worked well**

The labelled WAB-01 request saved, posted a notification and opened from Following up. Bob replied through the deep link. Home alerted Alice and she marked it Done. A blank closure note was rejected. Both notes and the Done state persisted after reload.

**Problem**

Before saving there is no explicit warning that Teams will receive a card. Bob had no link from his own Workflows list. The closed request still offers Mark done.

**Recommendation**

Preview who gets notified and where. Give responders a team inbox. Reserve Mark done for open requests. Keep the concise reply thread.

### Workflow detail

`/workflows/:useCaseId · ?tab=overview, steps, history`

Local + controlled examples · F06, F07, F08, F11

**Worked well**

Opened all three original local workflows, their overview, step diagram, safety detail, versions, history and More menus. Owner, next run and status are easy to scan. The history links show meaningful outcomes.

**Problem**

Readers can see unknown steps labeled Reads, a conditional gate described as mandatory, and old status on a new version. The draft’s Change menu only edits scheduling. The product gives too much confidence in summaries that may be wrong.

**Recommendation**

Build descriptions from verified effects. Pair every historical overlay with the executed version. Separate Edit steps from Change schedule. Keep Run now, Pause, Resume, rollback and Delete behind their current permissions.

### Watchlist and software

`/workflows/:useCaseId?software=:rowId · watchlist workflow`

Controlled examples · F28

**Worked well**

The software list showed six packages and differentiated stopped checks, versions and upgrade tickets. A FastAPI detail explained why GitHub could not find the repository and kept the last version read. FastAPI matched one result. A symbol query returned No matches. History, the schedule editor and a source link were available.

**Problem**

Discoverability is poor. A new user must know the watchlist is itself a workflow. The local system had no watchlist, so the old /software address simply opened Workflows.

**Recommendation**

Offer “Track a software release” as an example that opens setup. Keep versions, vulnerabilities, history and ticket links together. Label the current source and last successful check. Add, version edits, scheduling and removal were not committed.

### Activity

`/activity · ?state=…`

Local + controlled examples · F25

**Worked well**

The original nine runs split correctly into two Check passed, three Check stopped, two Done and two Skipped. The row often explains the failure without opening it. The later WAB-03 test added a tenth run. The Activity header link preserved the selected filter. Simulated empty and unavailable states were distinct.

**Problem**

Full-list polling makes history increasingly expensive. The same failed check fills several rows without conveying that the same input is wrong.

**Recommendation**

Keep the status filters. Group repeated identical failures with a count and latest occurrence. Use a compact incremental feed.

### Run detail and troubleshooting

`/runs/:runId`

Local + controlled examples · F10, F11, F19

**Worked well**

Opened the nine historical runs and the new test run. Verified stopped, skipped, successful and test runs, release expansion, Replay and links to workflows. “Changed nothing” is useful. The missing-field explanation identified both affected steps.

**Problem**

The existing release run’s approved title shows raw expression syntax. For Alice on this draft, More → Change edits only the schedule. A failed approval read can stay in a loading state. The successful record repeats its decision, data and outcome in several sections.

**Recommendation**

Lead with result, exact change and next useful action. Keep Replay as optional diagnostic detail. Preserve history but collapse duplicate summaries and large record lists.

### Approvals queue

`/approvals`

Local + controlled examples · F15

**Worked well**

Waiting for you and You asked answer different questions. Local empty states were clear. Example data linked to a run, a deployment and two administrative confirmations.

**Problem**

A draft read failure produces a reassuring empty line. There is no direct route to past decisions in the queue, an intentional deferral in ADR 0081. The audit download is a different task.

**Recommendation**

Keep both queues. Add a small My decisions link, even if it initially opens the existing Planner question. Show a last-updated time for partial reads.

### Run approval

`/approvals/:approvalId`

Controlled examples + local missing ID · F01, F19

**Worked well**

The sample card showed what would be written, the initiator, eligibility, expiry and the AI label. Expanded the proposal and opened Ask Alice. A nonexistent ID gave a useful way Home.

**Problem**

A historical link can pick up a later request on the same run. The detailed card repeats the proposal and can be longer than a first-time reviewer expects.

**Recommendation**

Pin the request ID and display its status above the fold. Show one canonical change preview. Expose Approve, Decline and Ask only for the matching decision.

### Deployment approval

`/deploy-approvals/:approvalId`

Controlled examples + local missing ID · F02, F07, F09

**Worked well**

The example names the workflow owner, schedule, systems and change before Approve and deploy. Details listed safety checks. Decline opened a reason picker with Cancel. A missing record had a recovery link. This screen justifies being separate from run approval.

**Problem**

A reviewer has to distinguish authority to activate the workflow from authority for later writes. That difference can get lost in the details.

**Recommendation**

Put “Activates this version” and “During each run” together above the decision. Keep the detailed evidence available. No deployment or approval was made.

### Teams drawer

`Rail → Teams · no separate URL`

Local + controlled examples · F18, F20, F32

**Worked well**

The drawer explicitly warns that decisions are real. The connected approval destination and practice message history are separate. Sample messages rendered, and the local practice list was empty. One new request returned confirmation of a Teams post through the fallback channel.

**Problem**

The navigation label implies live Teams. The simulated failure and a successful empty result look identical. Only the latest 20 messages display while the count also includes pending deployment approvals.

**Recommendation**

Use Practice Teams in the rail, state which channel receives live notices, and link the count to all pending requests. Keep the warning visible near decisions.

### Practice Jira

`/jira · /jira/:key`

Local + controlled examples · F16

**Worked well**

With example data, MOCK-142 expanded to the description and the source run. Mark done is available in practice. The error screen has Try again.

**Problem**

Every live request here returned 404. Retrying a route that is absent cannot fix it. This is the most obvious broken link on a first visit.

**Recommendation**

Hide this entry when practice routes are absent. Present the real ticket link in the run result and label it external. Keep the simulator for training.

### Settings · Connections

`/settings · ?tab=connections · legacy ?tab=systems`

Local + source · F13, F16, F17, F20

**Worked well**

Check now returned “Checked just now. Jira answered.” The picker offered many services and a searchable catalog. Connected systems describe what they can access.

**Problem**

Jira appears twice with different management paths. “1 of 1 working” describes a narrower list than the five integrations in the health endpoint. The screen says a Power Automate environment is needed while an approval channel is already connected. The test and cancel wording is unreliable.

**Recommendation**

Name the scope of each count. Put read access and approved writes under one Jira entry with their respective owners. Group all Teams delivery modes and explain the difference between an existing connection and adding a new one.

### Settings · People and identity

`/settings?tab=people · person menu`

Local + source · F14, F27, F28

**Worked well**

The role definitions and second-admin notes explain why additions may wait. Carol saw read-only settings. The form caught a missing name. The menu distinguishes acting on behalf of someone from switching development users.

**Problem**

An invalid email still reaches submission. Removing a role can have a secondary account effect that Undo does not reverse. Act as and Switch to offer nearly identical people in development.

**Recommendation**

Separate dev-only identity switching visually. Show the consequences of a role change before confirmation. Keep the role descriptions and history. No permissions were changed.

### Settings · Approval

`/settings?tab=approval`

Local + controlled examples · F02

**Worked well**

Always ask, Ask by risk and Off are easy to compare. Reminder timing, backups, second-admin controls, audit dates and change history belong together. Reversed dates were rejected before download.

**Problem**

A failed capabilities query silently switches this URL to People. The warning can disappear at the moment an admin most needs it.

**Recommendation**

Keep approval policy separate. Show the effective policy unconditionally once known, plus any pending change. Keep the audit export in a shorter disclosure.

### Settings · Advanced

`/settings?tab=advanced · ?tab=model · ?tab=defaults`

Local + controlled examples · F12, F21

**Worked well**

Model, provider, usage history and team defaults loaded. The interface masks saved keys. A simulated model-settings failure showed Retry while other sections remained usable.

**Problem**

Switching providers retains pasted key material. A failed health read leaves a positive status. An open replacement form dominates a screen that most visits only need for status.

**Recommendation**

Lead with provider, health, usage and last test. Put credential editing behind Change model or key. Reset it when the destination changes.

### What it can do

`/what-it-can-do · ?show=can, agents, tools · &agent=:id · legacy /settings?tab=how`

Local · F28

**Worked well**

Tasks, Agents and Tools loaded. The local catalog showed five agents and seven tools. Planner details opened via the legacy URL. The Approver without Operator access returned Home.

**Problem**

The most helpful introduction is buried in the account menu. The agent text concentrates on release checks, although Tasks lists Jira, Confluence and general n8n creation. Redirecting a non-Operator does not explain why.

**Recommendation**

Link Tasks from the composer. Move the technical catalog one level deeper. Tell non-Operators what they can ask or decide.

### Shell, help and access

`Rail · Help and tour · dev identity · startup screens`

Local + controlled examples · F23, F28, F29

**Worked well**

Keyboard Skip to main content focused H1 with a visible ring. Escape returned focus to Examples. The guided tour had 11 steps. Typing completed the first step. Skip, leave and completion screens appeared. Platform failure showed a clear retry prompt.

**Problem**

The README points to controls that moved. The tour misses the example-send exception. The heading in the header often repeats the page title.

**Recommendation**

Use a three-step beginner path, then contextual help for approvals and admin tools. Retain the full tour as optional practice.

### Redirects, sign-in and errors

`/agents/:agentId? · /new/* · /software/* · /workflows/:useCaseId/explain · /setup-approvals/:approvalId · /connect/* · /auth/callback · /signed-out · *`

Local + source · F15, F28

**Worked well**

Old agent links open the catalog for Operators. The old New route goes Home. Software opens its workflow or the workflow list. Explain opens workflow detail. Old setup approvals open deployment approval. Unknown records and unknown pages offered recovery. A provider return without state offered a safe exit. For Operators the old Settings “how” link maps to What it can do in SettingsTabs.tsx, lines 44–47.

**Problem**

The dev session returns Page not found at the two OIDC-only addresses. This is expected in dev mode. A malformed or unavailable draft is the exception to otherwise reasonable recovery.

**Recommendation**

Keep old links for bookmarks. Explain role-based redirects. Verify the real identity-provider round trip in a separate authorized environment. No sign-in or credential change was attempted.

## Integration evidence

The identifiers WAB-01 through WAB-03 are labels for the following scenarios. The records were local to the reviewed installation. Recreate the conditions using test data.

**WAB-01 · Team request**

Alice saved a “TEST - please ignore” request. The app reported one accepted Teams post to the configured fallback channel. The generic card says “New request for the team” and links back to the labelled request. The label stays in the Portal. Bob replied by link. Alice marked it Done. Both notes and the status survived a reload.

**WAB-02 · Saved draft**

After two failed chat attempts I used POST /api/v1/drafted-workflows. The UI showed drafting progress. I reopened “TEST - please ignore WAB-02”, answered the approval question in the Portal and confirmed revision 2 by reading it again. It remains an undeployed draft. No approval request was submitted.

**WAB-03 · n8n test**

I started the existing “Raise a Jira ticket” workflow via the run API in test mode. HTTP 201. The run recorded a proposed write, then test_passed with written=[] in about 2.06 s. The test skipped the approval and writer. It left an Activity record and created no Jira issue.

The available manual Jira workflow had a fixed proposal title and accepted no test title override. The release watcher would also use real release data. A new labelled workflow required deployment, which was out of scope. I kept the labelled draft, used the existing workflow’s test mode and left all integration settings intact. No direct Jira or Confluence write was tested.

**Jira · Fresh read**

Settings → Connections → Check now returned 200 and working in 4.43 s, with visible acknowledgement. The separate practice list returned 404 including on retry. The ticket mentioned in F10 was an existing result. No remote issue was opened or edited.

**GitHub · Fresh read**

The application’s connection check returned 200 and working in 0.21 s. An existing completed run also displayed 11 releases. I did not trigger the release watcher.

**Confluence · Fresh read**

The connection check returned 200 and working in 0.37 s. This verifies the connection check only. No page was changed.

**Microsoft Teams · Live request**

Team requests had no dedicated flow and fell back to the connected approval channel. The separate “Tell” destination was disconnected. Saving the labelled request returned posted_to_teams=true after 3.82 s. The Teams card uses a generic title with a link. The card omits the note and the test label. The Portal displays both. The app confirmed webhook acceptance. I could not verify delivery in the Teams client.

**Planner and model · Mixed**

A capability question as Bob returned 200 in 6.91 s. Questions about pending approvals and past decisions also worked. Both attempts to draft a Jira workflow in chat timed out. These are individual observations. The draft endpoint worked with the configured model. No model or provider was switched for actual requests.

**Langfuse · Trace verified**

Health returned 200. The initial /api/public/traces/{id} lookup returned 410. A follow-up Planner turn returned a trace ID that matched a record from /api/public/v2/observations with HTTP 200. This confirms a traced turn. The earlier 410 alone does not establish an application failure.

**n8n and data stores · Test execution**

n8n returned 200 at / and /healthz on port 5678. PostgreSQL and Cosmos were healthy. The live n8n test of “Raise a Jira ticket” progressed through execution_linked and write_action_proposed to run_succeeded. The result contained test_passed and an empty written list. The approval and writer were skipped.

## Test setup and limitations

### Local setup

The existing seven-service wab stack was running and healthy where probes were defined. I reused it to preserve its data and connections. In a temporary copy I installed 348 locked packages with npm ci --no-audit --no-fund --fetch-retries=1 --fetch-timeout=30000 and ran npm run build. The generated index-DdnRXxcU.js matched the Portal served on port 8080. The API readiness endpoint, docs, n8n root and health endpoint all returned 200. No startup repair or cold restart was required.

### Build and tests

Vite warned about the 944.78 kB entry bundle, 303.91 kB gzipped. npm warned about deprecated eslint@9.39.5. The first npm test had 3,666 passes and five “Test timed out in 5000ms” results in noYesNoun, retiredWords, words and ui/tokens. npm test -- --maxWorkers=3 --testTimeout=60000 passed 3,671 tests in 206 files in 120.09 s. Only the test runner limits changed. Two additional isolated tests reproduced issue 9 with mock functions.

### User journeys

I used Playwright with local Chrome 159 in separate browser contexts for Alice, Bob and Carol. I visited the original three workflows and all nine historical runs, followed filtered lists to details, tried the two approval routes with sample records, opened a change card, and tested stale links and return paths. I used Skip to inspect all 11 tour steps. I separately verified typing completes its first step. Carol saw read-only settings, switching to Alice worked, and an unlisted-person response showed Ask an Admin to add you. The admin impersonation menu was inspected. No action was taken on behalf of a real person.

### Inputs and recovery

Tested whitespace, multilingual text with punctuation and emoji, a 2,000-character paste with an extra instruction, a 2,010-character workflow search, invalid email, reversed dates and absent IDs. A 1.9 s delay on /me showed Loading. After a simulated outage, Try again recovered the composer. Empty Activity and Workflows states and a 503 on Home, Activity, settings, drafts and Teams were checked separately. Browser mocks did not disconnect any real service.

### Layout and accessibility

Reviewed desktop Chrome at 1,366 and 1,024 CSS px. axe-core found no violations under the selected WCAG A and AA checks on 12 desktop snapshots. The Skip control had a visible 3 px focus ring and moved focus to H1. Escape returned focus to Examples. Reduced-motion snapshots showed no persistent animation. These automated checks cover only the tested states.

### Design and project references

Reviewed the light CSS tokens, Atkinson Hyperlegible Next type, spacing, motion, status text, copy, keyboard behavior and desktop layout against README, CONTRIBUTING, AGENTS, CLAUDE, docs/design/ai-native-principles.md and ADR 0081. No systematic color or font inconsistency stood out. Problems centered on misleading labels, repetition and inconsistent feedback.

### Logs

In the initial log sample, wab-platform-api-1 recorded GET /api/v1/mock-jira/tickets HTTP/1.1 with 404 Not Found at 2026-12-20T16:20:23.978127999Z, equivalent to 00:20:23 Singapore time on 21 Dec. Other API 404s in that sample came from intentional missing IDs. nginx logged 499s during rapid navigation and closing test tabs. No corresponding API 5xx or agent-runtime tracebacks appeared in that sample. Chrome logged the Permissions-Policy warning on full loads. The later live write tests returned 201 for the new team request and both replies. Two chat calls returned HTTP 200 despite the runtime timeouts documented in issue 30.

### Planner log correlation

wab-agent-runtime-1 logged “TaskRead: the model call failed: OpenAITimeoutError” at 2026-12-20T18:22:59.586006330Z and 2026-12-20T18:23:57.444652203Z. Both browser calls returned HTTP 200 with answer=offline. The separate draft endpoint accepted the same intent and produced revision 1 in 22.49 s. The timeout is confirmed at the task-reading stage. Its underlying cause and frequency are unknown.

### Limits

No live approval, workflow deployment, Jira create or edit, Confluence write, deletion, commit, push, role, integration setting or credential change. The live actions listed in this report left labelled review records and ordinary activity, health and trace history. I did not run cleanup scripts, send invitations or exercise account removal. External sign-in, direct visual confirmation in Teams, real approval decisions, scheduled firing, rollback, remote issue contents, assistive technology, other browsers and load tests remain unverified.

## Outcomes

Recorded on 21 December 2026. All the pull requests below were merged to main on 21 December. Every fix has a regression test that failed before the change. The pull request's Verification section lists the commands and results.

| ID | Outcome | Pull request |
|---|---|---|
| F01 | Fixed. An approval link reads only the request it names. An older request shows a link to the newer one and no buttons. | [635](https://github.com/qj1e7/ai-agent-workflow-builder/pull/635) |
| F02 | Fixed. The approval-off warning comes from `/me`. The Approval tab shows Loading or Try again until capabilities are known. | 635 |
| F03 | Fixed. Replies and failures carry their chat ID. A reply to an abandoned chat is dropped. | [637](https://github.com/qj1e7/ai-agent-workflow-builder/pull/637) |
| F04 | Fixed. New chat waits for every draft save. A failed save keeps the card and says so. | 637 |
| F05 | Fixed. New workflow ends the change target before a new chat starts. | 637 |
| F06 | Fixed. Reads lists only proven reads. Other steps show under Effects unknown. The row points to Steps but does not link each step. | [638](https://github.com/qj1e7/ai-agent-workflow-builder/pull/638) |
| F07 | Fixed. The write states its approval threshold. Tested at 20, 21 and an unknown count. | 638 |
| F08 | Fixed. Steps draws only runs of the version shown, or says no live runs of that version yet. | 638 |
| F09 | Fixed. An unsettled practice check stops Send with Try again or Send anyway. Server checks are unchanged. | 638 |
| F10 | Fixed. Propose a change stops on an unfilled `{{ }}` expression and names the setting. | [636](https://github.com/qj1e7/ai-agent-workflow-builder/pull/636) |
| F11 | Fixed. The schedule action reads Change schedule. A step fix without a sandbox copy offers Report to support with the failed field. | 636 |
| F12 | Fixed. A typed key clears when the provider or address changes. An answer for the old destination is ignored. | [634](https://github.com/qj1e7/ai-agent-workflow-builder/pull/634) |
| F13 | Fixed. The button reads Test and save. The API keeps an untestable key only after an explicit Save anyway. | 634 |
| F14 | Fixed. Removing an Operator with n8n access names both effects first. The reversal reads Restore Operator role only. | 634 |
| F15 | Fixed. Approvals was already fixed by PR 631, and Try again was added. Home says gone only on a 404. Workflows says when a list is missing or stale. | 635, [633](https://github.com/qj1e7/ai-agent-workflow-builder/pull/633) |
| F16 | Fixed. `/me` says whether the practice Jira is served. The rail hides it when it is off, and a stale link explains and returns to Workflows. | [639](https://github.com/qj1e7/ai-agent-workflow-builder/pull/639) |
| F17 | Fixed. Cancel and Keep the key are disabled while a write is in flight. | 634 |
| F18 | Fixed. The button reads Save and notify Teams and names the channel, fallback included. A request can be marked as practice. | 639 |
| F19 | Fixed. A failed approval read shows an error with Try again. | 635 |
| F20 | Fixed. The rail says Practice Teams. The drawer says where live notices go, and a failed read shows Try again. | 639 |
| F21 | Fixed. The label comes only from the health check, with its time, or says the check is unavailable. | 634 |
| F22 | Fixed. The full paste stays, the overflow is counted and Send waits until it fits. | 637 |
| F23 | Fixed in part, by intent. Examples still send at once, as chosen on 20 Dec. Typed text now survives, and the dialog and tour say what sends. | 637 |
| F24 | Fixed. Search and filter live in the address. Back restores focus to the opened row. | 633 |
| F25 | Fixed. PR 631 scoped and slowed polling. `GET /runs` now pages, and Activity loads 50 at a time and says which runs its counts cover. | 636 |
| F26 | Fixed. Needs you returns to All when the filters hide. | 633 |
| F27 | Fixed. The email is checked before sending, with an example under the field. | 634 |
| F28 | Fixed. README and the Planner description are updated. What it can do sits beside Examples. | 639 |
| F29 | Fixed. `interest-cohort` is gone from the Permissions-Policy. | 639 |
| F30 | Fixed in the Portal and metrics. A failed answer offers Try again, Change it first and a draft path. `wab_planner_offline_answers_total` counts offline replies. The model timeout is a separate investigation. | 637 |
| F31 | Fixed. A closed request offers no second Mark done, and a repeat closure keeps the first date. | 639 |
| F32 | Fixed. Workflows has a Team requests list for responders. | 639 |
| F33 | Fixed. The address keeps the draft ID while its card is the newest in the chat. | 633 |
| F34 | Fixed. The safety line reads No extra risk notes, then what the version can change and what practice showed. | 638 |

After the merges, nine live browser tests still used the old wording. [643](https://github.com/qj1e7/ai-agent-workflow-builder/pull/643) updated them, and CI on main passed in full at `17b7ef3e`.

### Follow-up after the merges

The [desktop regression review](2026-12-21-desktop-regression.md) records the browser checks, nginx results, workflow fixes, monitoring change and remaining Planner issues.

The following items were open at the start of that pass.

- Walk the changed journeys in a desktop browser. Every fix has unit tests, but nobody has clicked through the screens.
- Run the full nginx render test (F29). It needs the pinned image.
- F06: link each step under Effects unknown, not only the Steps tab.
- F30: find why the model times out, and add a dashboard or alert on `wab_planner_offline_answers_total`.
