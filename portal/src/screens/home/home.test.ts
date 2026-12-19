import { describe, expect, it } from 'vitest'
import aliceHome from '../../../../contracts/fixtures/builder/home.alice.json'
import bobHome from '../../../../contracts/fixtures/builder/home.bob.json'
import dayOne from '../../../../contracts/fixtures/builder/home.day-one.json'
import declinedTest from '../../../../contracts/fixtures/builder/home.alice.declined-test.json'
import noAnswerForAlice from '../../../../contracts/fixtures/builder/home.alice.no-answer.json'
import questionForAlice from '../../../../contracts/fixtures/builder/home.alice.question.json'
import type { RenamingView, AddressItem, ApprovalItem, ConfirmationItem, ConnectionItem, FollowingUpItem, HomeOut, LiveCheckItem, NeedsPage, ReplyView, StoppedItem, UnansweredItem, WaitingItem } from '../../api/types'
import { withNeedsPages } from '../../api/homeQueries'
import capabilities from '../../../../contracts/fixtures/planner/capabilities.json'
import missingRepo from '../../../../contracts/fixtures/troubleshooting/missing-repo.json'
import { displayName } from '../../api/people'
import type { CapabilitiesView } from '../../api/types'
import { actionsOf, approverHeading, approverLine, drawnKeys, draftWords, groupOf, lineOf, needsOf, needsTotal, openPathOf, panelItemOf, pinnedOf, retriedFirstWords, retryProblem, suggestionsOf, examplesListOf, APPROVER_SUGGESTIONS, waitingWords, wordsOf, type Need } from './home'

/** Bob's Home without their deploy approval, which the tests of the deploy row bring in themselves. */
const BOB: HomeOut = { ...(bobHome as HomeOut), deploy_approvals: [] }
const ALICE = aliceHome as HomeOut
const DAY_ONE = dayOne as HomeOut
const DECLINED_TEST = declinedTest as HomeOut
const QUESTION_FOR_ALICE = questionForAlice as HomeOut
const NOW = new Date('2026-11-03T15:00:00+08:00')

const [ASK] = BOB.approvals as [ApprovalItem]
const [STOP] = ALICE.stopped as [StoppedItem]
const [WAIT] = ALICE.waiting_on_others as [WaitingItem]

function ask(runId: string, startedAt: string): ApprovalItem {
  return { ...ASK, run_id: runId, approval_id: `apr_${runId}`, started_at: startedAt }
}

function stop(runId: string, stoppedAt: string): StoppedItem {
  return { ...STOP, run_id: runId, stopped_at: stoppedAt }
}

const keys = (needs: readonly Need[]) => needs.map((need) => need.key)

describe('the order of what needs you', () => {
  it('puts stopped runs first, then approvals, then confirmations', () => {
    const home: HomeOut = { ...BOB, stopped: [STOP], stopped_total: 1 }
    expect(needsOf(home).shown.map((need) => need.kind)).toEqual(['stopped', 'approval', 'confirmation', 'confirmation'])
  })

  it('puts a connection that needs attention after approvals and before confirmations, counts it, and checks it again in place', () => {
    const connection = (ALICE.connections as [ConnectionItem])[0]
    const home: HomeOut = { ...BOB, connections: [connection], stopped: [STOP], stopped_total: 1, replied: [(ALICE.replied as [FollowingUpItem])[0]] }
    const needs = needsOf(home)
    expect(needs.shown.map((need) => need.kind)).toEqual(['stopped', 'approval', 'connection', 'reply', 'confirmation', 'confirmation'])
    expect(needs.total).toBe(needsTotal(home))
    const need = needs.shown.find((item) => item.kind === 'connection') as Need
    expect(actionsOf(need)).toEqual([{ kind: 'open', label: 'See it in Settings', to: '/settings?tab=systems', item: { kind: 'connection', id: 'jira' } }])
    expect(wordsOf(need, NOW).title).toBe('Jira is not answering.')
  })

  it('sends an AI model that refuses its calls to Settings, AI model, in the platform’s words', () => {
    const model: ConnectionItem = {
      id: 'model',
      name: 'AI model',
      state: 'needs_attention',
      problem: 'Anthropic refused the last call: your credit or quota is used up.',
      fix: 'Add credit with the provider, then try again.',
      checked_at: '2026-11-09T01:00:00Z',
      last_ok_at: null,
      expires_at: null,
    }
    const home: HomeOut = { ...BOB, approvals: [], approvals_total: 0, confirmations: [], connections: [model] }
    const need = needsOf(home).shown.find((item) => item.kind === 'connection') as Need
    expect(actionsOf(need)).toEqual([{ kind: 'open', label: 'See it in Settings', to: '/settings?tab=model', item: { kind: 'connection', id: 'model' } }])
    expect(wordsOf(need, NOW).title).toBe(model.problem)
    expect(wordsOf(need, NOW).note).toBe(model.fix)
  })

  it('words the platform’s no AI model row as the prototype does, in Do now, with Connect a model and Open going there', () => {
    const model: ConnectionItem = { id: 'model', name: 'AI model', state: 'not_set_up', problem: 'No AI model is turned on.', fix: 'Add an AI model under Settings, AI model.', checked_at: null, last_ok_at: null, expires_at: null }
    const home: HomeOut = { ...BOB, approvals: [], approvals_total: 0, confirmations: [], connections: [model] }
    const [need] = needsOf(home).shown as [Need]
    expect(groupOf(need)).toBe('now')
    expect(keys(needsOf({ ...ALICE, connections: [...ALICE.connections, model] }).shown)[0], 'it leads the list, as nothing that needs it can run').toBe('connection:model')
    const words = wordsOf(need, NOW)
    expect([words.title, words.meta]).toEqual(['No AI model connected', 'Settings, AI model'])
    expect(words.note).toContain('the Planner can’t read new requests')
    expect(actionsOf(need)).toEqual([{ kind: 'open', label: 'Connect a model', to: '/settings?tab=model' }])
    expect(openPathOf(need)).toBe('/settings?tab=model')
    expect(pinnedOf(home)).toEqual({ need, more: 0 })
  })

  it('puts a moved or missing repository after the connections, counts it, and opens that software’s own page', () => {
    const [moved, lost] = ALICE.addresses as [AddressItem, AddressItem]
    const home: HomeOut = { ...BOB, connections: [(ALICE.connections as [ConnectionItem])[0]], addresses: [moved, lost], stopped: [STOP], stopped_total: 1 }
    const needs = needsOf(home)
    expect(needs.shown.map((need) => need.kind)).toEqual(['stopped', 'approval', 'connection', 'address', 'address', 'confirmation', 'confirmation'])
    expect(needs.total).toBe(needsTotal(home))
    const [first, second] = needs.shown.filter((need) => need.kind === 'address') as [Need, Need]
    expect(actionsOf(first)).toEqual([{ kind: 'open', label: 'Show it on the watchlist', to: `/software/${moved.software_id}`, item: { kind: 'software', id: moved.software_id } }])
    expect(wordsOf(first, NOW).title).toBe('GitHub moved FastAPI from tiangolo/fastapi to fastapi/fastapi.')
    expect(wordsOf(second, NOW).title).toBe('GitHub can’t find langchain-ai/langserve, the address saved for LangServe.')
  })

  it('lists a workflow that can’t run in Needs you, counts it, and opens what to fix', () => {
    const fix = { use_case_id: 'uc_fix', use_case_name: 'LangGraph release check', why: 'cant_run' } as const
    const home = { ...BOB, fixes: [fix], stopped: [STOP], stopped_total: 1 } as HomeOut
    const needs = needsOf(home)
    expect(needs.shown.map((need) => need.kind)).toEqual(['stopped', 'approval', 'fix', 'confirmation', 'confirmation'])
    expect(needs.total).toBe(needsTotal(home))
    expect(needsTotal(home)).toBe(needsTotal({ ...home, fixes: [] }) + 1)
    const [row] = needs.shown.filter((need) => need.kind === 'fix') as [Need]
    expect(groupOf(row)).toBe('now')
    expect(actionsOf(row), 'the workflow’s page says what to fix').toEqual([{ kind: 'open', label: 'See what to fix', to: '/workflows/uc_fix' }])
    expect(wordsOf(row, NOW).title).toBe('LangGraph release check needs a fix')
  })

  it('lists a workflow the platform turned off in Needs you, says why and its next step, and opens its page to turn it back on', () => {
    const moved = { use_case_id: 'uc_moved', use_case_name: 'Weekly closed tickets to Teams', why: 'system_moved' } as const
    const changed = { use_case_id: 'uc_changed', use_case_name: 'Software watchlist', why: 'changed_in_n8n' } as const
    const home = { ...BOB, fixes: [moved, changed] } as HomeOut
    expect(needsTotal(home)).toBe(needsTotal({ ...home, fixes: [] }) + 2)
    const fixes = needsOf(home).shown.filter((need) => need.kind === 'fix')
    const [first, second] = [fixes.find((need) => need.key === 'fix:uc_moved'), fixes.find((need) => need.key === 'fix:uc_changed')] as [Need, Need]
    expect(groupOf(first)).toBe('now')
    expect(lineOf(first, NOW)).toEqual({ tone: 'err', subject: 'Weekly closed tickets to Teams', rest: 'was turned off', short: 'turned off' })
    expect(wordsOf(first, NOW)).toMatchObject({
      title: 'Weekly closed tickets to Teams was turned off',
      meta: 'Turned off',
      why: 'A system it uses has another address or account now.',
    })
    expect(wordsOf(second, NOW)).toMatchObject({
      title: 'Software watchlist was turned off',
      why: 'Someone changed it in n8n outside the platform. Put it back to undo the change.',
    })
    expect(actionsOf(first)).toEqual([{ kind: 'open', label: 'Turn it back on', to: '/workflows/uc_moved' }])
    expect(actionsOf(second)).toEqual([{ kind: 'open', label: 'Turn it back on', to: '/workflows/uc_changed' }])
    // W9a's M2 follow-up: once the platform says the way back is a change through a sandbox copy, the button says that step.
    expect(actionsOf(first, false, 'Change it through a sandbox copy')).toEqual([{ kind: 'open', label: 'Change it through a sandbox copy', to: '/workflows/uc_moved' }])
    expect(actionsOf(second, false, 'Change it through a sandbox copy'), 'Put back is the way back for a change made in n8n').toEqual([{ kind: 'open', label: 'Turn it back on', to: '/workflows/uc_changed' }])
  })

  it('puts a reply from the team last of Do now, before the Set up group, and counts it', () => {
    const reply = (ALICE.replied as [FollowingUpItem])[0]
    const home: HomeOut = { ...BOB, replied: [reply], stopped: [STOP], stopped_total: 1 }
    expect(needsOf(home).shown.map((need) => need.kind)).toEqual(['stopped', 'approval', 'reply', 'confirmation', 'confirmation'])
    expect(needsTotal(home)).toBe(1 + BOB.approvals_total + BOB.confirmations.length + 1)
  })

  it('orders replies newest reply first and gives each a link to its request', () => {
    const [first] = ALICE.replied as [FollowingUpItem]
    const older: FollowingUpItem = { ...first, request_id: 'trq_old', latest_reply: { ...(first.latest_reply as ReplyView), replied_at: '2026-11-03T08:30:00Z' } }
    const needs = needsOf({ ...DAY_ONE, replied: [older, first] })
    expect(keys(needs.shown)).toEqual(['reply:trq_01JD5RP', 'reply:trq_old'])
    expect(actionsOf(needs.shown[0] as Need)).toEqual([{ kind: 'open', label: 'Read the reply', to: '/workflows?request=trq_01JD5RP' }])
  })

  it('names who replied and quotes the reply, cut short when it is long', () => {
    const [first] = ALICE.replied as [FollowingUpItem]
    const long: FollowingUpItem = { ...first, latest_reply: { ...(first.latest_reply as ReplyView), text: 'x'.repeat(300) } }
    const words = wordsOf(needsOf({ ...DAY_ONE, replied: [first] }).shown[0] as Need, NOW)
    expect(words.title).toBe('Bob replied to your report')
    expect(words.note).toBe('Looking into it.')
    expect(wordsOf(needsOf({ ...DAY_ONE, replied: [long] }).shown[0] as Need, NOW).note).toHaveLength(160)
  })

  it('shows the newest first within each kind, whatever order they came in', () => {
    const home: HomeOut = {
      ...DAY_ONE,
      approvals: [ask('run_old', '2026-11-01T01:00:00Z'), ask('run_new', '2026-11-03T01:00:00Z'), ask('run_mid', '2026-11-02T01:00:00Z')],
      approvals_total: 3,
      stopped: [stop('run_s1', '2026-11-01T01:00:00Z'), stop('run_s2', '2026-11-02T01:00:00Z')],
      stopped_total: 2,
    }
    expect(keys(needsOf(home).shown)).toEqual(['stopped:run_s2', 'stopped:run_s1', 'approval:apr_run_new', 'approval:apr_run_mid', 'approval:apr_run_old'])
  })

  /** Walk of 18 Dec: on Bob's Home a request that ended today at 18:00 came after one that ended on Tuesday. */
  it('puts the request that ends soonest first, whichever kind it is and whenever it was sent', () => {
    const later = { ...ask('run_new', '2026-11-03T01:00:00Z'), expires_at: '2026-11-08T06:00:00Z' }
    const sooner = { ...(bobHome as HomeOut).deploy_approvals[0]!, approval_id: 'dap_soon', sent_at: '2026-11-01T01:00:00Z', expires_at: '2026-11-03T10:00:00Z' }
    const home: HomeOut = { ...DAY_ONE, approvals: [later], approvals_total: 1, deploy_approvals: [sooner] }
    expect(keys(needsOf(home).shown)).toEqual(['deploy:dap_soon', 'approval:apr_run_new'])
  })

  it('keeps the same order for the same moment, so a refresh never swaps two rows', () => {
    const same = '2026-11-03T01:00:00Z'
    const once = needsOf({ ...DAY_ONE, approvals: [ask('run_b', same), ask('run_a', same)], approvals_total: 2 })
    const again = needsOf({ ...DAY_ONE, approvals: [ask('run_a', same), ask('run_b', same)], approvals_total: 2 })
    expect(keys(once.shown)).toEqual(keys(again.shown))
  })

  it('shows everything the platform returned, and counts what it left out from its totals', () => {
    const approvals = Array.from({ length: 10 }, (_, n) => ask(`run_${String(n).padStart(2, '0')}`, `2026-11-03T01:${String(n).padStart(2, '0')}:00Z`))
    const home: HomeOut = { ...BOB, approvals, approvals_total: 50, stopped: [STOP], stopped_total: 1 }
    const needs = needsOf(home)
    expect(needs.shown).toHaveLength(10 + 1 + BOB.confirmations.length)
    expect(needs.shown[0]?.key).toBe('stopped:run_01JB9')
    expect(needs.total).toBe(53)
  })

  it('cuts the list to a limit with the most urgent first, and counts the same total', () => {
    const approvals = Array.from({ length: 7 }, (_, n) => ask(`run_${n}`, `2026-11-03T01:0${n}:00Z`))
    const home: HomeOut = { ...BOB, approvals, approvals_total: 7, stopped: [STOP], stopped_total: 1 }
    const onHome = needsOf(home, 5)
    expect(keys(onHome.shown)).toEqual(['stopped:run_01JB9', 'approval:apr_run_6', 'approval:apr_run_5', 'approval:apr_run_4', 'approval:apr_run_3'])
    expect(onHome.total).toBe(needsOf(home).total)
    expect(onHome.total).toBe(needsTotal(home))
  })

  it('lists the keys with what to act on first and what to set up after, as the rows are drawn', () => {
    const needs = needsOf(BOB).shown
    expect(drawnKeys(needs)).toEqual([...needs.filter((need) => groupOf(need) === 'now'), ...needs.filter((need) => groupOf(need) === 'set')].map((need) => need.key))
  })
})

describe('Needs you with the pages Show more read', () => {
  const page = (runs: readonly string[], total: number, next: string | null): NeedsPage => ({
    approvals: runs.map((run, n) => ask(run, `2026-11-03T01:${String(59 - n).padStart(2, '0')}:00Z`)),
    approvals_total: total,
    stopped: [],
    stopped_total: 0,
    declined: [],
    declined_total: 0,
    questions_for_me: [],
    questions_for_me_total: 0,
    next,
  })
  const firstTen = Array.from({ length: 10 }, (_, n) => `run_${String(n).padStart(2, '0')}`)

  it('is Home itself until Show more is pressed', () => {
    const home: HomeOut = { ...BOB, ...page(firstTen, 12, 'c1'), needs_next: 'c1' }
    expect(withNeedsPages(home, undefined)).toBe(home)
  })

  it('holds every row of every page read, so the rows reach the count', () => {
    const home: HomeOut = { ...BOB, ...page(firstTen, 12, 'c1'), needs_next: 'c1' }
    const merged = withNeedsPages(home, [page(firstTen, 12, 'c1'), page(['run_10', 'run_11'], 12, null)])
    const needs = needsOf(merged)
    expect(needs.shown.filter((need) => need.kind === 'approval')).toHaveLength(12)
    expect(needs.total).toBe(12 + BOB.confirmations.length)
    expect(needs.shown).toHaveLength(needs.total)
    expect(merged.needs_next).toBeNull()
  })

  it('counts from the newest page read, the same read as its rows', () => {
    const home: HomeOut = { ...BOB, ...page(firstTen, 12, 'c1'), needs_next: 'c1' }
    const merged = withNeedsPages(home, [page(firstTen, 12, 'c1'), page(['run_10', 'run_11'], 13, 'c2')])
    expect(merged.approvals_total).toBe(13)
    expect(merged.needs_next).toBe('c2')
  })
})

describe('each item in words', () => {
  const [approval, address, approver] = needsOf(BOB).shown as [Need, Need, Need]
  const [stopped] = needsOf(ALICE).shown as [Need]

  it('says how many tickets wait for your yes, which workflow, who started it and when, and lists them', () => {
    expect(wordsOf(approval, NOW)).toEqual({
      tone: 'wait',
      title: '1 ticket is waiting for your approval',
      meta: 'Software watchlist · Started by Alice, Today, 10:14',
      lines: ['Upgrade LangGraph from 1.2.14 to 1.2.16'],
      note: null,
      why: null,
    })
  })

  it('names the step of two, and says how many more changes there are than it lists', () => {
    const two = { ...approval, item: { ...ASK, step: 1, steps: 2, changes: 5, first_changes: [{ connector: 'jira', operation: 'update_page', title: null }] } } as Need
    const words = wordsOf(two, NOW)
    expect(words.title).toBe('5 changes are waiting for your approval')
    expect(words.meta).toBe('Software watchlist · Started by Alice, Today, 10:14 · Step 2 of 2')
    expect(words.lines).toEqual(['A change in Jira', 'and 4 more'])
  })

  it('calls the changes tickets only when every one of them is known to be a ticket', () => {
    const ticket = { connector: 'jira', operation: 'create_ticket', title: 'Upgrade LangGraph' }
    const three = [ticket, ticket, ticket]
    expect(wordsOf({ ...approval, item: { ...ASK, changes: 3, first_changes: three } } as Need, NOW).title).toBe('3 tickets are waiting for your approval')
    expect(wordsOf({ ...approval, item: { ...ASK, changes: 5, first_changes: three } } as Need, NOW).title).toBe('5 changes are waiting for your approval')
  })

  it('names a schedule that started a run', () => {
    const scheduled = { ...approval, item: { ...ASK, trigger: 'schedule' } } as Need
    expect(wordsOf(scheduled, NOW).meta).toBe("Software watchlist · Started by Alice’s schedule, Today, 10:14")
  })

  it('says a schedule or someone no longer on the list started a run when the platform names no one', () => {
    const gone = { ...approval, item: { ...ASK, started_by_name: null } } as Need
    expect(wordsOf(gone, NOW).meta).toBe('Software watchlist · Started by someone no longer on the list, Today, 10:14')
    const scheduled = { ...approval, item: { ...ASK, started_by_name: null, trigger: 'schedule' } } as Need
    expect(wordsOf(scheduled, NOW).meta).toBe('Software watchlist · Started by a schedule, Today, 10:14')
  })

  it('asks to confirm a new Approver, and a new AI model address', () => {
    expect(wordsOf(approver, NOW)).toMatchObject({ tone: 'tool', title: 'Confirm Dave as an Approver', meta: 'Asked by Alice, Mon 9 Nov, 11:41' })
    expect(wordsOf(address, NOW)).toMatchObject({ tone: 'tool', title: 'Confirm a new AI model address', meta: 'Use ncs-llm-small at ai-gateway.ncs.example · Asked by Alice' })
    expect(wordsOf(address, NOW).note).toContain('Until you confirm it, runs keep using the current model.')
  })

  it('asks a second Admin to confirm a new Admin, someone giving up a role, and turning approval off (ADR 0069)', () => {
    const asked = { ...(approver.item as ConfirmationItem) }
    const as = (item: Partial<ConfirmationItem>) => ({ ...approver, item: { ...asked, ...item } }) as Need
    expect(wordsOf(as({ kind: 'admin', about_name: 'Carol' }), NOW)).toMatchObject({ title: 'Confirm Carol as an Admin', note: 'Admins change Settings and confirm each other’s setup changes.' })
    expect(wordsOf(as({ kind: 'operator', about_name: 'Bob', on: false }), NOW)).toMatchObject({ title: 'Confirm Bob giving up the Operator role', note: null })
    const off = as({ kind: 'approval', about_name: null, on: false, summary: 'Turn approval off', asked_by_name: 'Bob' })
    expect(wordsOf(off, NOW)).toMatchObject({ title: 'Confirm turning approval off', meta: 'Asked by Bob, Mon 9 Nov, 11:41' })
    expect(wordsOf(off, NOW).note).toBe('Deploy to live would no longer wait for an Approver. The request ends after 24 hours.')
    expect(lineOf(off, NOW)).toEqual({ tone: 'wait', subject: 'Bob', rest: 'asked to turn approval off', short: 'waits to be confirmed' })
    const byRisk = as({ kind: 'approval', about_name: null, on: true, summary: 'Move to Ask by risk', asked_by_name: 'Bob' })
    expect(wordsOf(byRisk, NOW)).toMatchObject({
      title: 'Confirm moving to Ask by risk',
      note: 'A workflow that only reads and reports could go live without an Approver. The request ends after 24 hours.',
    })
    expect(lineOf(byRisk, NOW)).toMatchObject({ subject: 'Bob', rest: 'asked to move approval to Ask by risk' })
    expect(actionsOf(byRisk)).toEqual(actionsOf(off))
    expect(lineOf(as({ kind: 'admin', about_name: 'Bob', on: false }), NOW)).toMatchObject({ subject: 'Bob', rest: 'asked to give up the Admin role' })
    expect(actionsOf(off)).toEqual([{ kind: 'open', label: 'Review in Settings', to: '/settings?tab=approval' }])
    expect(actionsOf(as({ kind: 'admin' }))).toEqual([{ kind: 'open', label: 'Review in Settings', to: '/settings?tab=people' }])
  })

  it('says a run stopped, when, and the AI troubleshooter’s one sentence, the words its row and run say, and what to do', () => {
    expect(wordsOf(stopped, new Date('2026-11-04T15:00:00+08:00'))).toEqual({
      tone: 'bad',
      title: 'Software watchlist stopped',
      meta: 'Today, 10:14',
      lines: [],
      note: null,
      why: "GitHub didn’t answer. Retry the run. If it fails again, check whether that service is up.",
    })
  })

  it('falls back to the troubleshooter’s explanation against a platform that does not send the sentence yet, never “undefined”', () => {
    const older = { ...STOP, what_happened: undefined }
    const why = wordsOf({ ...stopped, item: older } as unknown as Need, NOW).why
    expect(why).toBe('An agent could not finish its work. Retry the run. If it fails again, check whether that service is up.')
  })

  it('never uses the retired names in the troubleshooter’s words', () => {
    const unbound = { ...stopped, item: { ...STOP, what_happened: 'The agents proposed an action this use case cannot carry out.' } } as Need
    expect(wordsOf(unbound, NOW).why).toMatch(/^The agents proposed an action this workflow cannot carry out\./)
  })
})

describe('what each item lets you do', () => {
  const [approval, address, approver] = needsOf(BOB).shown as [Need, Need, Need]
  const [stopped] = needsOf(ALICE).shown as [Need]

  it('opens the run at the decision, and never decides on Home', () => {
    expect(actionsOf(approval)).toEqual([{ kind: 'open', label: 'Review and decide', to: '/runs/run_01JB8', item: { kind: 'approval', id: 'run_01JB8' } }])
  })

  it('sends a confirmation to its Settings tab', () => {
    expect(actionsOf(approver)).toEqual([{ kind: 'open', label: 'Review in Settings', to: '/settings?tab=people' }])
    expect(actionsOf(address)).toEqual([{ kind: 'open', label: 'Review in Settings', to: '/settings?tab=model' }])
  })

  it('retries a stopped run the platform can retry, and otherwise opens it', () => {
    expect(actionsOf(stopped)).toEqual([
      { kind: 'retry', label: 'Retry the run', runId: 'run_01JB9' },
      { kind: 'open', label: 'See the run', to: '/runs/run_01JB9', item: { kind: 'run', id: 'run_01JB9' } },
    ])
    const final = { ...stopped, item: { ...STOP, retryable: false } } as Need
    expect(actionsOf(final)).toEqual([{ kind: 'open', label: 'See why it stopped', to: '/runs/run_01JB9', item: { kind: 'run', id: 'run_01JB9' } }])
  })

  it('offers no Retry for a repository GitHub does not have, as the run page does', () => {
    // Re-check of dadc3812: Home reads the same fact as the run page, the run's retryable, from the run the platform failed.
    const missing = { ...stopped, item: { ...STOP, retryable: missingRepo.failure.retryable } } as Need
    expect(actionsOf(missing)).toEqual([{ kind: 'open', label: 'See why it stopped', to: '/runs/run_01JB9', item: { kind: 'run', id: 'run_01JB9' } }])
    expect(missingRepo.answers.safe_to_retry).toMatch(/^No\. /)
  })

  it('waits for the model instead of offering a retry that would fail again, and says so', () => {
    expect(actionsOf(stopped, true)).toEqual([{ kind: 'open', label: 'See the run', to: '/runs/run_01JB9', item: { kind: 'run', id: 'run_01JB9' } }])
    expect(wordsOf(stopped, NOW, true).note).toBe('Can run again once an AI model is connected.')
    expect(wordsOf(stopped, NOW).note).toBeNull()
    const final = { ...stopped, item: { ...STOP, retryable: false } } as Need
    expect(actionsOf(final, true)).toEqual(actionsOf(final))
    expect(wordsOf(final, NOW, true).note).toBeNull()
  })
})

describe('a test run an Approver declined', () => {
  const [need] = needsOf(DECLINED_TEST).shown as [Need]

  it('is in its starter’s Do now, counted with the rest', () => {
    expect(need.kind).toBe('declined')
    expect(groupOf(need)).toBe('now')
    expect(needsTotal(DECLINED_TEST)).toBe(1)
  })

  it('says who declined it and gives the rest of the declined record, with the reason, beside an X', () => {
    const words = wordsOf(need, NOW)
    expect(words.tone).toBe('off')
    expect(words.title).toBe('Bob declined your check')
    expect(words.meta).toMatch(/^Weekly closed-ticket summary · /)
    expect(words.note).toBe('Nothing was written. Reason: Something in it is wrong.')
  })

  it('opens the run, in the side panel from the chat, and offers a new test run of its workflow', () => {
    expect(actionsOf(need)).toEqual([
      { kind: 'open', label: 'See the run', to: '/runs/run_01JD7TS', item: { kind: 'run', id: 'run_01JD7TS' } },
      { kind: 'test', label: 'Check again', useCaseId: 'uc_01JD7TS' },
    ])
    expect(openPathOf(need)).toBe('/runs/run_01JD7TS')
  })

  it('with no AI model offers only the run, and says when a test can start again', () => {
    expect(actionsOf(need, true).map((action) => action.label)).toEqual(['See the run'])
    expect(wordsOf(need, NOW, true).note).toBe('Nothing was written. Reason: Something in it is wrong. A check can start again once an AI model is connected.')
  })

  /** Test 21 (ADR 0061, amended 6 Dec 2026): a draft's test run starts again only while the platform's check says it would. */
  it('offers Check again only when the platform says the start would go, and otherwise says why, with Deploy to live as the step', () => {
    const declined = need as Extract<Need, { kind: 'declined' }>
    const refused = 'Its last test was over 7 days ago. Deploy to live tests it again.'
    const draft: Need = { ...declined, item: { ...declined.item, test_refused: refused } }
    expect(actionsOf(draft).map((action) => action.label)).toEqual(['See the run'])
    expect(wordsOf(draft, NOW).note).toBe(`Nothing was written. Reason: Something in it is wrong. ${refused}`)
    expect(wordsOf(draft, NOW, true).note, 'the reason, not a test that can start once a model is back').toBe(`Nothing was written. Reason: Something in it is wrong. ${refused}`)
    expect(actionsOf({ ...declined, item: { ...declined.item, test_refused: null } }).map((action) => action.label)).toEqual(['See the run', 'Check again'])
  })
})

describe('a retry the platform refused', () => {
  const words = () => 'Check your connection, or try again in a moment.'

  it('says who retried it first when another press beat this one, by the name the run’s log gives them', () => {
    const nameOf = (id: string) => displayName([{ id: 'carol', display: 'Carol' }], id)
    expect(retriedFirstWords('carol', 'alice', nameOf)).toBe('Carol already retried this run.')
    expect(retriedFirstWords('alice', 'alice', nameOf), 'their own press in another tab').toBe('You already retried this run.')
    expect(retriedFirstWords('0f8fad5b-d9cb-469f-a165-70867728950e', 'alice', nameOf), 'someone the Portal can’t name').toBe('A colleague already retried this run.')
    expect(retriedFirstWords(null, 'alice', nameOf), 'the run names nobody').toBe('This run isn’t stopped any more. Someone may have retried it already.')
  })

  it('says it could not retry, in the app’s words for anything else', () => {
    expect(retryProblem(new TypeError('Failed to fetch'), words)).toBe('Could not retry the run. Check your connection, or try again in a moment.')
  })
})

describe('what you wait on, and your drafts', () => {
  it('says whose yes a run waits for and why it is not yours', () => {
    expect(waitingWords(WAIT, NOW)).toEqual({ name: 'Waiting for an Approver on Software watchlist', sub: 'You started it · Today 10:14', to: '/runs/run_01JB8' })
    expect(waitingWords({ ...WAIT, trigger: 'schedule' }, NOW).sub).toBe('Your schedule started it · Today 10:14')
    expect(waitingWords({ ...WAIT, because: 'retried' }, NOW).sub).toBe('You retried it · Today 10:14')
    expect(waitingWords({ ...WAIT, because: 'owns' }, NOW).sub).toBe('It is your workflow · Today 10:14')
    expect(waitingWords({ ...WAIT, because: 'decided_earlier', step: 2, steps: 3 }, NOW)).toMatchObject({
      name: 'Waiting for another Approver on Software watchlist',
      sub: 'You already approved an earlier step · Today 10:14',
    })
  })

  it('names a draft, or calls it New workflow, with its step and when it was saved', () => {
    const [draft] = ALICE.drafts
    expect(draftWords(draft!, NOW)).toEqual({ name: 'Nudge stale tickets', sub: 'Step 2 of 4. Last saved Wed 4 Nov, 14:24.' })
    expect(draftWords({ ...draft!, name: null }, NOW).name).toBe('New workflow')
  })
})

describe('the Approver’s heading', () => {
  it('tells an Approver how many changes wait for their yes, in the sketch’s words, and their heading says the same with no full stop', () => {
    expect(approverLine({ ...BOB, confirmations: [], approvals_total: 1 })).toBe('1 change needs your approval.')
    expect(approverLine({ ...BOB, confirmations: [], approvals_total: 5 })).toBe('5 changes need your approval.')
    expect(approverLine({ ...BOB, approvals: [], approvals_total: 0, confirmations: [] })).toBe('Nothing needs your approval.')
    const ask = BOB.approvals[0]
    if (!ask) throw new Error('the fixture has no request')
    const bare = { ...ask, changes: 0, first_changes: [] }
    expect(approverLine({ ...BOB, confirmations: [], approvals: [bare], approvals_total: 1 })).toBe('1 request waits for your approval.')
    expect(approverLine({ ...BOB, confirmations: [], approvals: [bare, bare], approvals_total: 2 })).toBe('2 requests wait for your approval.')
    expect(wordsOf({ kind: 'approval', key: 'a', at: bare.started_at, item: bare }, NOW).title).toBe('A run’s next steps wait for your approval')
    expect(approverLine(BOB), 'a request and two confirmations').toBe('3 things need you.')
    expect(approverHeading({ ...BOB, confirmations: [], approvals_total: 1 })).toBe('1 change needs your approval')
    expect(approverHeading({ ...BOB, approvals: [], approvals_total: 0, confirmations: [] })).toBe('Nothing needs your approval')
  })
})

describe('the three suggestions under the box', () => {
  const CAPS = capabilities as CapabilitiesView

  it('with nothing watched are the platform’s first three examples, where the question is an intent and the task is typed words', () => {
    const chips = suggestionsOf(0, CAPS)
    expect(chips.map((chip) => chip.label)).toEqual(CAPS.examples.slice(0, 3).map((example) => example.text))
    expect(chips[1]?.ask).toEqual({ intent: 'abilities' })
    expect(chips[0]?.ask).toEqual({ text: CAPS.examples[0]?.text })
    expect(suggestionsOf(0, undefined)).toEqual([])
  })

  it('with software watched are the sketch’s three: what needs me and what it can do never ask the model, and the question lane reads the middle one', () => {
    const chips = suggestionsOf(3, CAPS)
    expect(chips.map((chip) => chip.label)).toEqual(['What needs me?', 'Which software is behind?', 'What can you do?'])
    expect(chips.map((chip) => chip.ask)).toEqual([{ intent: 'needs_me' }, { text: 'Which software has a newer version?' }, { intent: 'abilities' }])
  })

  it('shows none until the watchlist has loaded, so the set never flips', () => {
    expect(suggestionsOf(undefined, CAPS)).toEqual([])
  })
})

describe('the box’s Examples list', () => {
  const CAPS = capabilities as CapabilitiesView
  const requests = CAPS.examples.filter((example) => example.kind !== 'learn').map((example) => example.text)

  it('gives an Operator every request the platform can do now, sent as typed words, then the questions that never ask the model', () => {
    const list = examplesListOf(true, 0, CAPS)
    expect(list.map((example) => example.label)).toEqual([...requests, 'What needs me?', 'What did I decide?', 'What can you do?'])
    expect(list.slice(0, requests.length).map((example) => example.ask)).toEqual(requests.map((text) => ({ text })))
    expect(list.slice(requests.length).map((example) => example.ask)).toEqual([{ intent: 'needs_me' }, { intent: 'decided' }, { intent: 'abilities' }])
  })

  it('adds which software is behind once something is watched, answered from the watchlist', () => {
    const list = examplesListOf(true, 2, CAPS)
    expect(list.find((example) => example.label === 'Which software is behind?')?.local).toBe('behind')
    expect(examplesListOf(true, undefined, CAPS).some((example) => example.local === 'behind')).toBe(false)
  })

  it('gives someone who isn’t an Operator their own three questions and no requests', () => {
    expect(examplesListOf(false, 3, CAPS)).toBe(APPROVER_SUGGESTIONS)
  })

  it('still offers the questions before the platform’s examples have loaded', () => {
    expect(examplesListOf(true, 0, undefined).map((example) => example.label)).toEqual(['What needs me?', 'What did I decide?', 'What can you do?'])
  })
})

describe('Needs you’s order: what to act on, then what to set up', () => {
  const [jira, github] = ALICE.connections as [ConnectionItem, ConnectionItem]
  const [moved, lost] = ALICE.addresses as [AddressItem, AddressItem]
  const reply = (ALICE.replied as [FollowingUpItem])[0]
  const everything: HomeOut = { ...BOB, connections: [github, jira], addresses: [moved, lost], stopped: [STOP], stopped_total: 1, replied: [reply] }
  const groups = (home: HomeOut) => needsOf(home).shown.map((need) => `${groupOf(need)}:${need.kind}`)

  it('puts stops, approvals and replies in Do now, and confirmations and moved addresses in Set up', () => {
    const home = needsOf(everything).shown
    const of = (kind: Need['kind']) => home.filter((need) => need.kind === kind).map(groupOf)
    expect(of('stopped')).toEqual(['now'])
    expect(of('approval')).toEqual(['now'])
    expect(of('reply')).toEqual(['now'])
    expect(of('address')).toEqual(['set', 'set'])
    expect(of('confirmation')).toEqual(['set', 'set'])
  })

  it('puts a connection that does not work in Do now, because it stops every run, and a key that works but runs out in Set up', () => {
    expect(jira.state).toBe('not_answering')
    expect(github.state).toBe('working')
    const kinds = needsOf(everything).shown.filter((need) => need.kind === 'connection')
    expect(kinds.map((need) => [need.key, groupOf(need)])).toEqual([
      ['connection:jira', 'now'],
      ['connection:github', 'set'],
    ])
  })

  it('lists Do now before Set up, and keeps the order of urgency inside each group', () => {
    expect(groups(everything)).toEqual([
      'now:stopped',
      'now:approval',
      'now:connection',
      'now:reply',
      'set:connection',
      'set:address',
      'set:address',
      'set:confirmation',
      'set:confirmation',
    ])
  })

  it('cuts Home’s five from the grouped list, so a Set up item never takes a place from a Do now item', () => {
    const home: HomeOut = { ...everything, approvals: [ask('run_a', '2026-11-03T01:00:00Z'), ask('run_b', '2026-11-03T02:00:00Z')], approvals_total: 2 }
    expect(keys(needsOf(home, 5).shown)).toEqual(['stopped:run_01JB9', 'approval:apr_run_b', 'approval:apr_run_a', 'connection:jira', 'reply:trq_01JD5RP'])
  })
})

describe('the pinned line', () => {
  it('names the first of the grouped needs, and N more is the rest of the same count', () => {
    const pinned = pinnedOf(ALICE)
    expect(pinned?.need.key).toBe('stopped:run_01JB9')
    expect((pinned?.more ?? 0) + 1).toBe(needsTotal(ALICE))
    expect((pinnedOf(BOB)?.more ?? 0) + 1).toBe(needsTotal(BOB))
  })

  it('counts what the platform left out of the lists, so the number is the rail’s', () => {
    const approvals = Array.from({ length: 10 }, (_, n) => ask(`run_${n}`, `2026-11-03T01:0${n}:00Z`))
    const home: HomeOut = { ...BOB, approvals, approvals_total: 50 }
    expect((pinnedOf(home)?.more ?? 0) + 1).toBe(needsTotal(home))
  })

  it('is absent when nothing needs the person', () => {
    expect(pinnedOf(DAY_ONE)).toBeNull()
  })

  it('opens the item’s own page: the run for a stop or a request, Settings for a key, its own page for software', () => {
    const open = (home: HomeOut, key: string) => openPathOf(needsOf(home).shown.find((need) => need.key === key) as Need)
    expect(open(ALICE, 'stopped:run_01JB9')).toBe('/runs/run_01JB9')
    expect(open(BOB, 'approval:apr_01JB8')).toBe('/runs/run_01JB8')
    expect(open(ALICE, 'connection:jira')).toBe('/settings?tab=systems')
    expect(open(ALICE, `address:${(ALICE.addresses[0] as AddressItem).software_id}`)).toBe(`/software/${(ALICE.addresses[0] as AddressItem).software_id}`)
  })
})

describe('a question an Approver asked on a request this person made', () => {
  const [need] = needsOf(QUESTION_FOR_ALICE).shown as [Need]

  it('is in the requester’s Do now, counted with the rest', () => {
    expect(need.kind).toBe('question')
    expect(groupOf(need)).toBe('now')
    expect(needsTotal(QUESTION_FOR_ALICE)).toBe(1)
    expect(pinnedOf(QUESTION_FOR_ALICE)).toEqual({ need, more: 0 })
  })

  it('says who asked about which workflow, that the request still waits, and the question', () => {
    const words = wordsOf(need, NOW)
    expect(words.tone, 'a message for this person, as a reply is, never the approval shield').toBe('info')
    expect(words.title).toBe('Bob asked you about Software watchlist')
    expect(words.meta).toBe('The request is still waiting for approval')
    expect(words.note).toBe('“Has 1.2.16 been tested with our login service?”')
  })

  it('opens the run to answer it, in the side panel from the chat', () => {
    const run = QUESTION_FOR_ALICE.questions_for_me[0]!.run_id
    expect(actionsOf(need)).toEqual([{ kind: 'open', label: 'Answer Bob', to: `/runs/${run}`, item: { kind: 'run', id: run } }])
    expect(panelItemOf(need)).toEqual({ kind: 'run', id: run })
  })
})

describe('what opens in the side panel', () => {
  const kinds = (home: HomeOut) => needsOf(home).shown.map((need) => [need.kind, panelItemOf(need)?.kind ?? null])

  it('opens a request as an approval, a stop as its run, a missing software as its row, and a connection as its state', () => {
    expect(kinds(BOB)).toContainEqual(['approval', 'approval'])
    expect(kinds(ALICE)).toEqual(expect.arrayContaining([['stopped', 'run'], ['address', 'software'], ['connection', 'connection']]))
  })

  it('leaves a person to be confirmed, a reply, and the missing AI model to their own pages', () => {
    expect(kinds(BOB)).toContainEqual(['confirmation', null])
    expect(kinds(ALICE)).toContainEqual(['reply', null])
    const model: HomeOut = { ...ALICE, connections: [{ ...ALICE.connections[0]!, id: 'model', state: 'not_set_up' }] }
    expect(kinds(model)).toContainEqual(['connection', null])
  })
})

describe('each row of Needs you in a few words', () => {
  const [approval, modelAddress, approver] = needsOf(BOB).shown as [Need, Need, Need]
  const [jira, github] = ALICE.connections as [ConnectionItem, ConnectionItem]
  const [moved, lost] = ALICE.addresses as [AddressItem, AddressItem]
  const need = (home: Partial<HomeOut>): Need => needsOf({ ...DAY_ONE, ...home }).shown[0] as Need
  const SAME_DAY = new Date('2026-11-04T15:00:00+08:00')

  it('leads with what the row is about, then says what happened: a stop with its time, red', () => {
    const stopped = need({ stopped: [STOP], stopped_total: 1 })
    expect(lineOf(stopped, SAME_DAY)).toEqual({ tone: 'err', subject: 'Software watchlist', rest: 'stopped at 10:14', short: 'stopped' })
    expect(lineOf(stopped, NOW).rest).toBe('stopped Wed 4 Nov at 10:14')
  })

  it('says a request needs your yes, amber, as the Approver’s row does in the sketch', () => {
    expect(lineOf(approval, SAME_DAY)).toEqual({ tone: 'wait', subject: 'Software watchlist', rest: 'needs your approval, ends tomorrow at 10:14', short: 'needs your approval' })
  })

  it('says nothing about an end for a request from before requests ended (ADR 0076)', () => {
    const [run] = BOB.approvals
    const old = needsOf({ ...BOB, approvals: [{ ...run!, expires_at: null }] }).shown.find((need) => need.kind === 'approval') as Need
    expect(lineOf(old, SAME_DAY).rest).toBe('needs your approval')
  })

  it('names a connection that doesn’t work in red, and a key that runs out with its day, amber', () => {
    expect(jira.state).toBe('not_answering')
    expect(lineOf(need({ connections: [jira] }), NOW)).toEqual({ tone: 'err', subject: 'Jira', rest: 'isn’t answering', short: 'isn’t answering' })
    expect(lineOf(need({ connections: [github] }), NOW)).toEqual({ tone: 'wait', subject: 'GitHub key', rest: 'expires Wed 18 Nov', short: 'expires Wed 18 Nov' })
    expect(lineOf(need({ connections: [{ ...github, expires_at: '2026-11-03T12:00:00Z' }] }), NOW).rest).toBe('expires today')
    expect(lineOf(need({ connections: [{ ...github, expires_at: '2026-11-01T04:00:00Z' }] }), NOW).rest).toBe('end date was Sun 1 Nov')
    const model = { id: 'model', name: 'AI model', state: 'not_set_up', problem: null, fix: null, checked_at: null, last_ok_at: null, expires_at: null } as const
    expect(lineOf(need({ connections: [model] }), NOW)).toMatchObject({ tone: 'err', subject: 'AI model', rest: 'isn’t set up' })
  })

  it('says software can’t be found on GitHub, or where it moved, amber, under Set up', () => {
    expect(lineOf(need({ addresses: [lost] }), NOW)).toEqual({ tone: 'wait', subject: 'LangServe', rest: 'can’t be found on GitHub', short: 'not found' })
    expect(lineOf(need({ addresses: [moved] }), NOW)).toEqual({ tone: 'wait', subject: 'FastAPI', rest: 'moved to fastapi/fastapi on GitHub', short: 'moved' })
  })

  it('names who waits to be confirmed, and a new AI model address', () => {
    expect(lineOf(approver, NOW)).toEqual({ tone: 'wait', subject: 'Dave', rest: 'waits to be confirmed as an Approver', short: 'waits to be confirmed' })
    expect(lineOf(modelAddress, NOW)).toEqual({ tone: 'wait', subject: 'A new AI model address', rest: 'waits to be confirmed', short: 'waits to be confirmed' })
  })

  it('names who declined a test run, who asked a question and who replied, never claiming a write', () => {
    const [declined] = needsOf(DECLINED_TEST).shown as [Need]
    expect(lineOf(declined, NOW)).toEqual({ tone: 'wait', subject: 'Bob', rest: 'declined your check of Weekly closed-ticket summary', short: 'declined your check' })
    const [question] = needsOf(QUESTION_FOR_ALICE).shown as [Need]
    expect(lineOf(question, NOW)).toEqual({ tone: 'wait', subject: 'Bob', rest: 'asked you about Software watchlist', short: 'asked you a question' })
    const reply = need({ replied: ALICE.replied })
    expect(lineOf(reply, NOW)).toEqual({ tone: 'wait', subject: 'Bob', rest: 'replied to your report', short: 'replied' })
  })
})

describe('a request of this person’s that nobody answered (ADR 0076)', () => {
  const [noAnswer] = (noAnswerForAlice as HomeOut).unanswered as [UnansweredItem]
  const rowOf = (over: Partial<UnansweredItem>) => needsOf({ ...DAY_ONE, unanswered: [{ ...noAnswer, ...over }] }).shown[0] as Need

  it('is one row to act on, counted with the rest', () => {
    const home = { ...DAY_ONE, unanswered: [noAnswer] }
    expect(needsTotal(home)).toBe(1)
    expect(needsOf(home).shown.map((need) => [need.key, groupOf(need)])).toEqual([[`unanswered:${noAnswer.approval_id}`, 'now']])
  })

  it('says nobody answered in time, and for what', () => {
    expect(lineOf(rowOf({}), NOW)).toEqual({ tone: 'wait', subject: 'Nobody answered in time', rest: 'for Software watchlist', short: 'nobody answered in time' })
    expect(lineOf(rowOf({ kind: 'change', name: 'a change to Release check' }), NOW).rest).toBe('for a change to Release check')
  })

  it.each([
    ['run', 'Nothing was written. Run it again to ask again.'],
    ['draft', 'Nothing went live. Press Deploy to live to ask again.'],
    ['again', 'Nothing went live. Press Deploy to live again to ask again.'],
    ['change', 'Nothing went live, and the change was dropped. Make it again to ask again.'],
    ['fix', 'Nothing went live, and the fix was dropped. Ask for a fix again.'],
  ] as const)('says what that means for a %s, and the next step', (kind, next) => {
    expect(wordsOf(rowOf({ kind }), NOW).note).toBe(next)
  })

  it('opens its workflow, where the next step is', () => {
    expect([openPathOf(rowOf({})), panelItemOf(rowOf({}))]).toEqual([`/workflows/${noAnswer.use_case_id}`, null])
  })
})

describe('a deploy approval waiting for this person’s yes', () => {
  const WITH_SETUP = bobHome as HomeOut
  const [row] = WITH_SETUP.deploy_approvals

  it('is one row of Do now, counted with the rest, so the counts agree', () => {
    const needs = needsOf(WITH_SETUP)
    const setup = needs.shown.find((need) => need.kind === 'deploy')
    expect(setup?.key).toBe(`deploy:${row?.approval_id ?? ''}`)
    expect(groupOf(setup as Need)).toBe('now')
    expect(needs.total).toBe(needsTotal(WITH_SETUP))
    expect(needsTotal(WITH_SETUP)).toBe(needsTotal(BOB) + 1)
    expect(needs.shown).toHaveLength(needs.total)
  })

  it('words a fix, a change and Deploy to live again as their approval pages do', () => {
    const setup = needsOf(WITH_SETUP).shown.find((need) => need.kind === 'deploy') as Extract<Need, { kind: 'deploy' }>
    const as = (kind: 'change' | 'fix' | 'again', made: string | null) => wordsOf({ ...setup, item: { ...setup.item, kind, made_by_name: made } }, NOW).meta
    expect(as('fix', 'Alice')).toBe('Deploy to live, a fix from Alice’s request')
    expect(as('change', 'Alice')).toBe('Deploy to live, a change from Alice’s sandbox copy')
    expect(as('again', null)).toBe('Deploy to live again, after a system changed')
  })

  it('says whose draft it is in the approval page’s words, and its one button opens the approval page', () => {
    const setup = needsOf(WITH_SETUP).shown.find((need) => need.kind === 'deploy') as Need
    expect(wordsOf(setup, NOW)).toMatchObject({ tone: 'wait', title: 'Release check', meta: 'Deploy to live, from Carol’s draft' })
    expect(lineOf(setup, new Date('2026-11-18T10:00:00+08:00'))).toEqual({ tone: 'wait', subject: 'Release check', rest: 'needs your approval to go live, ends tomorrow at 9:03', short: 'needs your approval' })
    const change = { ...setup, item: { ...(setup as Extract<Need, { kind: 'deploy' }>).item, name: 'a change to Release check' } } as Need
    expect(lineOf(change, NOW).subject, 'a row starts with a capital, as a change’s name doesn’t (walk 4, minor 16)').toBe('A change to Release check')
    expect(actionsOf(setup)).toEqual([{ kind: 'open', label: 'Review and decide', to: row?.link }])
    expect(openPathOf(setup)).toBe('/deploy-approvals/apr_01JDRAFTRELEASE')
    expect(panelItemOf(setup)).toBeNull()
  })

  it('names the draft’s maker and who sent it, in the approval page’s words, when someone else pressed Deploy to live (walk, 12 Dec 2026)', () => {
    const setup = needsOf(WITH_SETUP).shown.find((need) => need.kind === 'deploy') as Extract<Need, { kind: 'deploy' }>
    const sent = { ...setup, item: { ...setup.item, made_by_name: 'Carol', sent_by_name: 'Alice' } }
    expect(wordsOf(sent, NOW).meta).toBe('Deploy to live, from Carol’s draft, sent by Alice')
  })

  it('counts in the Approver’s line, which then says things instead of changes', () => {
    expect(approverLine(WITH_SETUP)).toBe(`${needsTotal(WITH_SETUP)} things need you.`)
  })
})

describe('a live workflow whose GitHub repository moved (ADR 0065, amended 18 Dec 2026)', () => {
  const moved = {
    use_case_id: 'uc_react',
    use_case_name: 'React release check',
    lines: ['facebook/react moved to react/react.'],
    moves: [{ repository: 'facebook/react', moved_to: 'react/react' }],
    renaming: null,
  }
  const home: HomeOut = { ...ALICE, repositories_moved: [moved] }

  it('is one Set up row of Needs you whose one action, Use react/react, says it makes a new version for Deploy to live', () => {
    const need = needsOf(home).shown.find((n) => n.key === 'moved:uc_react') as Need
    expect(needsTotal(home)).toBe(needsTotal(ALICE) + 1)
    expect(groupOf(need)).toBe('set')
    expect(lineOf(need, NOW)).toEqual({ tone: 'wait', subject: 'React release check', rest: 'reads a repository that moved', short: 'repository moved' })
    expect(wordsOf(need, NOW)).toMatchObject({
      title: 'React release check reads a repository that moved',
      lines: ['facebook/react moved to react/react.'],
      note: 'It still reads the same repository. Use react/react makes a new version for Deploy to live.',
    })
    expect(actionsOf(need)).toEqual([{ kind: 'rename', label: 'Use react/react', useCaseId: 'uc_react' }])
    expect(openPathOf(need), 'its line on Home opens the workflow, where the button is').toBe('/workflows/uc_react')
  })

  it('names no one repository when several moved', () => {
    const two = { ...moved, moves: [...moved.moves, { repository: 'vercel/next.js', moved_to: 'vercel/nextjs' }] }
    const need = needsOf({ ...ALICE, repositories_moved: [two] }).shown.find((n) => n.key === 'moved:uc_react') as Need
    expect(actionsOf(need)).toEqual([{ kind: 'rename', label: 'Use the new names', useCaseId: 'uc_react' }])
    expect(wordsOf(need, NOW).note).toBe('It still reads the same repositories. Use the new names makes a new version for Deploy to live.')
  })

  const change = (over: Partial<RenamingView> = {}): RenamingView => ({ change_id: 'chg_01', renames: [{ repository: 'facebook/react', moved_to: 'react/react' }], stage: 'to_deploy', moved_again: false, ...over })
  const noteOf = (renaming: RenamingView) => wordsOf(needsOf({ ...ALICE, repositories_moved: [{ ...moved, renaming }] }).shown.find((n) => n.key === 'moved:uc_react') as Need, NOW).note

  it('while that version is on its way, says where it stands, in the change’s own names, and opens the workflow in place of the button', () => {
    const need = needsOf({ ...ALICE, repositories_moved: [{ ...moved, renaming: change() }] }).shown.find((n) => n.key === 'moved:uc_react') as Need
    expect(wordsOf(need, NOW).note).toBe('A new version that reads react/react waits for Deploy to live.')
    expect(actionsOf(need)).toEqual([{ kind: 'open', label: 'Open the workflow', to: '/workflows/uc_react' }])
    expect(noteOf(change({ stage: 'waiting' }))).toBe('A new version that reads react/react waits for an Approver.')
    expect(noteOf(change({ stage: 'deploying' }))).toBe('A new version that reads react/react is being deployed to live.')
    expect(noteOf(change({ renames: [{ repository: 'facebook/react', moved_to: 'react/old' }] }))).toBe('A new version that reads react/old waits for Deploy to live.')
  })

  it('says a repository that moved again, so its version can’t go live', () => {
    expect(noteOf(change({ moved_again: true }))).toBe('facebook/react moved again since this change was made, so it can’t go live. Discard it, then use the new name.')
  })
})

describe('a live workflow whose write no longer fits (ADR 0067)', () => {
  const check: LiveCheckItem['live_check'] = { words: 'Jira project SUP now needs Component on new tickets.', fields: ['Component'], fix_by: 'jira_admin', first_seen_at: '2026-12-14T01:00:00Z', confirmed_at: '2026-12-14T01:05:00Z', checked_at: '2026-12-14T01:05:00Z', stopped_run_id: null } as const
  const row = (over: Partial<LiveCheckItem> = {}): LiveCheckItem => ({ use_case_id: 'uc_react', use_case_name: 'React release check', live_check: check, run_stopped: false, ...over })
  const home = (item: LiveCheckItem): HomeOut => ({ ...ALICE, stopped: [], stopped_total: 0, live_checks: [item] })
  const need = (item: LiveCheckItem) => needsOf(home(item)).shown.find((n) => n.key === 'live_check:uc_react') as Need

  it('is one Do now row that says the workflow can’t write its tickets, and counts once', () => {
    expect(needsTotal(home(row()))).toBe(needsTotal({ ...ALICE, stopped: [], stopped_total: 0 }) + 1)
    expect(groupOf(need(row()))).toBe('now')
    expect(lineOf(need(row()), NOW)).toEqual({ tone: 'wait', subject: 'React release check', rest: 'can’t write its tickets', short: 'can’t write' })
    expect(wordsOf(need(row()), NOW).title).toBe('React release check can’t write its tickets')
  })

  it('says it was stopped before anything ran, as the same row, when the check stopped a run', () => {
    const stopped = row({ run_stopped: true })
    expect(wordsOf(need(stopped), NOW)).toMatchObject({ tone: 'bad', title: 'React release check was stopped before anything ran' })
    expect(lineOf(need(stopped), NOW).tone).toBe('err')
  })

  it('names who can fix our block, and gives it no button', () => {
    expect(wordsOf(need(row()), NOW).meta).toBe('Jira project SUP now needs Component on new tickets. A Jira admin can give Component a default or take it off the create screen.')
    expect(actionsOf(need(row()), false, undefined, true)).toEqual([])
    const missing = row({ live_check: { ...check, fields: [], fix_by: 'platform_team' } })
    expect(wordsOf(need(missing), NOW).meta).toBe('Jira project SUP now needs Component on new tickets. The platform team can fix it.')
  })

  it('gives n8n’s block Open in n8n where this person may open the copy, and else no button and who can help', () => {
    const n8n = row({ live_check: { ...check, fix_by: 'n8n_copy' } })
    expect(actionsOf(need(n8n), false, undefined, true)).toEqual([{ kind: 'n8n', label: 'Open in n8n', useCaseId: 'uc_react' }])
    expect(wordsOf(need(n8n), NOW, false, true).meta).toBe('Jira project SUP now needs Component on new tickets.')
    expect(actionsOf(need(n8n))).toEqual([])
    expect(wordsOf(need(n8n), NOW).meta).toBe('Jira project SUP now needs Component on new tickets. Someone with n8n access can change the step.')
  })

  it('says the short line in the sketch’s words when the check stopped a run', () => {
    expect(lineOf(need(row({ run_stopped: true })), NOW).short).toBe('stopped before anything ran')
  })

  it('opens the workflow from its tile', () => {
    expect(openPathOf(need(row()))).toBe('/workflows/uc_react')
    expect(panelItemOf(need(row()))).toBeNull()
  })
})

describe('a run the live check stopped, with no row to say it (ADR 0067)', () => {
  const stop = (what: string, result: StoppedItem['live_check_result'] = 'no_answer', over: Partial<StoppedItem> = {}): Need => ({ kind: 'stopped', key: 'stopped:run_01JB9', at: STOP.stopped_at, item: { ...STOP, reason: 'LiveCheck', retryable: true, what_happened: 'The live check stopped this try before any step ran, so it read and changed nothing.', live_check_words: what, live_check_result: result, ...over } })

  it('says the live check’s lead, as the run page does, and not the AI troubleshooter’s advice', () => {
    expect(wordsOf(stop('Jira refused the key. An Admin checks it on Settings, Systems.', 'key_refused'), NOW).note).toBe('Jira refused the key. An Admin checks it on Settings, Systems.')
    expect(wordsOf(stop('Jira didn’t answer, so nothing ran.'), NOW).note).toBe('Jira didn’t answer, so nothing ran.')
    expect(wordsOf(stop('Jira project MOCK now needs Component on new tickets.', 'doesnt_fit'), NOW).note).toBe('Stopped before anything ran. Jira project MOCK now needs Component on new tickets.')
  })

  it('has Start again as its one button, with See the run beside it, and leaves Retry the run for other stops', () => {
    expect(actionsOf(stop('x'))).toEqual([
      { kind: 'retry', label: 'Start again', runId: 'run_01JB9' },
      { kind: 'open', label: 'See the run', to: '/runs/run_01JB9', item: { kind: 'run', id: 'run_01JB9' } },
    ])
    expect(actionsOf({ ...stop('x'), item: { ...STOP, retryable: true } } as Need)[0]).toMatchObject({ label: 'Retry the run' })
  })
})
