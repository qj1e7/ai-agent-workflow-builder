import { describe, expect, it, vi } from 'vitest'
import { draftedPill } from '../drafted/drafted'
import agentUseCase from '../../../../contracts/fixtures/cards/use-case.json'
import watchlistUseCase from '../../../../contracts/fixtures/builder/use-case.json'
import heldWatchlist from '../../../../contracts/fixtures/builder/use-case.held.json'
import pausedWatchlist from '../../../../contracts/fixtures/builder/use-case.paused.json'
import changedOutside from '../../../../contracts/fixtures/builder/use-case.changed-outside.json'
import againOn from '../../../../contracts/fixtures/builder/deploy-again.on.json'
import againReady from '../../../../contracts/fixtures/builder/deploy-again.ready.json'
import againApprovalOff from '../../../../contracts/fixtures/builder/deploy-again.approval-off.json'
import againWaiting from '../../../../contracts/fixtures/builder/deploy-again.waiting.json'
import againDeploying from '../../../../contracts/fixtures/builder/deploy-again.deploying.json'
import againTestFailed from '../../../../contracts/fixtures/builder/deploy-again.test-failed.json'
import againNothingMoved from '../../../../contracts/fixtures/builder/deploy-again.nothing-moved.json'
import againChangedInN8n from '../../../../contracts/fixtures/builder/deploy-again.changed-in-n8n.json'
import workflowChange from '../../../../contracts/fixtures/builder/workflow-change.json'
import noSandbox from '../../../../contracts/fixtures/builder/workflow-change.unavailable.json'
import failed from '../../../../contracts/fixtures/views/failure.final.json'
import working from '../../../../contracts/fixtures/views/failure.working.json'
import declined from '../../../../contracts/fixtures/views/rejected.final.json'
import scheduled from '../../../../contracts/fixtures/views/scheduled.pending.json'
import waiting from '../../../../contracts/fixtures/views/success.awaiting_approval.json'
import done from '../../../../contracts/fixtures/views/success.final.json'
import threeWaiting from '../../../../contracts/fixtures/views/watchlist.awaiting_approval.json'
import heldSchedule from '../../../../contracts/fixtures/watchlist/schedule.held.json'
import { ApiError } from '../../api/client'
import { errorWords } from '../../api/errors'
import { createLatch } from '../../api/latch'
import type { DeployAgainView, LiveCheckView, RunView, ScheduleHold, ScheduleView, UseCaseView, VersionSchedule, VersionView, WatchlistView, WorkflowChangeOut } from '../../api/types'
import { placeAfterRedraw } from '../../ui/focus'
import { nextCheckWords } from '../software/software'
import {
  bannerOf,
  CHANGED_OUTSIDE,
  movedBanner,
  movedPress,
  movedStep,
  turnedOffWhy,
  putBackWords,
  CHANGED_SINCE_OPENED,
  changedSinceOpened,
  changeProblem,
  controlsOf,
  deleteWords,
  formatterFactory,
  changeWords,
  heldNote,
  lifeWords,
  lastRunLine,
  lastRunParts,
  lastRunWords,
  nextRunOf,
  lineWhen,
  meansOutOfDate,
  moreOf,
  pageOf,
  nextRunAt,
  nextRunLine,
  nextRunWords,
  placeOf,
  PLACES_IN_PAGE_ORDER,
  showsRunNow,
  statusOf,
  pressChange,
  pressRunNow,
  rereadWhenOutOfDate,
  mayChangeSchedule,
  rowAction,
  scheduleSaver,
  scheduleSavedWords,
  rowsOf,
  rowLine,
  sentenceOf,
  stageOfRun,
  runWhen,
  endsWhen,
  firstRunWhen,
  newestLiveRun,
  runsOf,
  timesZone,
  whenWords,
  whoCanApprove,
  workflowPath,
  versionWords,
  undoneWords,
  undoProblem,
  leftOutWords,
  missedRunsShort,
  missedRunsWords,
  type ChangeOutcome,
  type LastRun,
  type RunNowOutcome,
  type Viewer,
  stageOfLast,
  keysRenewed,
  repositoriesMoved,
} from './workflow'
import { needsFix } from './n8nChange'
import { sandboxOf } from './sandboxChange'
import { statusPill } from './Status'
import { STATE_LABEL } from './stateWords'
import { runPill, stageWords } from '../run/words'

const WATCHLIST = watchlistUseCase as UseCaseView
const PAUSED = pausedWatchlist as UseCaseView
const AGENTS = agentUseCase as UseCaseView
const NO_START = "It has no Start from the Portal block, so the Portal can’t start it. Add the block in n8n."
const NO_START_WORDS = "The workflow has no Start from the Portal block, so the Portal couldn’t start it."
const AGENT_STOPPED = 'An agent could not finish its work.'
const HELD = heldWatchlist as UseCaseView
const run = (view: unknown, change: Partial<RunView> = {}) => ({ ...(view as RunView), ...change }) as RunView
const NAMES: Record<string, string> = { alice: 'Alice', bob: 'Bob', carol: 'Carol' }
const nameOf = (id: string) => NAMES[id] ?? id
const words = (error: unknown) => errorWords(error, 'dev')

const ALICE: Viewer = { id: 'alice', operator: true, approver: true }
const BOB: Viewer = { id: 'bob', operator: false, approver: true }
const CAROL: Viewer = { id: 'carol', operator: true, approver: false }

const NOW = new Date('2026-11-04T15:00:00+08:00')

const LAST: LastRun = { run_id: 'run_07', state: 'rejected', at: '2026-10-26T01:41:00Z', test: false, declined_by: 'bob', decline_reason: null, approved_by: [], proposed: 3, written: 0, tickets: true, you_can_decide: false, you_can_open: false, retryable: false, reason: null, outcome: null, stop: null }
const lastOf = (change: Partial<LastRun>): Pick<UseCaseView, 'last_run'> => ({ last_run: { ...LAST, ...change } })

/** Deploy to live again as the platform answers it once a check refuses the version as it is, after an Approver declined an earlier press. */
const REFUSED =
  'It can’t go live again as it is. “Get practice releases” calls mock-github, a practice address that live runs can’t reach. Change it to the real address through a sandbox copy. Then deploy the change to live.'
const againRefused: DeployAgainView = {
  ...(againTestFailed as DeployAgainView),
  can_deploy: false,
  why_not_deploy: REFUSED,
  through_sandbox: true,
  deploy: { ...(againTestFailed as DeployAgainView).deploy!, state: 'declined', words: 'Too risky as it is' },
}

const PUT_BACK_OR_SANDBOX = 'Put back the approved version, or change it through a sandbox copy.'
const PUT_BACK_TO_UNDO = 'Put back the approved version to undo the change.'
const AN_OPERATOR_PUTS_IT_BACK = 'An Operator can put back the approved version.'

describe('the status words', () => {
  it('say whether a workflow is on or paused', () => {
    expect(lifeWords('on')).toBe('live')
    expect(lifeWords('paused')).toBe('paused')
    expect(lifeWords('draft'), 'a workflow set up but not turned on never reads on').toBe('draft')
  })

  it('read a run as the same stage words the row and the banner use', () => {
    expect(stageOfRun(run(waiting))).toMatchObject({ state: 'awaiting_approval', count: 1, tickets: true })
    expect(stageWords(stageOfRun(run(threeWaiting)), nameOf)).toBe('Waiting for approval')
    expect(stageWords(stageOfRun(run(failed)), nameOf)).toBe("GitHub didn’t answer")
  })

  it('say what a finished run wrote and who said yes, and that there was nothing to write', () => {
    expect(stageWords(stageOfRun(run(done)), nameOf)).toBe('1 ticket created, approved by Bob')
    expect(stageWords(stageOfRun(run(done, { outcome: 'nothing_to_write', written: [] })), nameOf)).toBe('Changed nothing')
  })

  it('say a declined run wrote nothing, with who declined', () => {
    expect(stageWords(stageOfRun(run(declined)), nameOf)).toBe('Declined by Bob. Nothing was written.')
  })

  it('say a run skipped while an earlier one waits for a yes, and need nobody', () => {
    const skipped = run(failed, { state: 'skipped', waiting_run_id: 'run_06' })
    expect(stageWords(stageOfRun(skipped), nameOf)).toBe('Skipped. An earlier run is still waiting for approval.')
    expect(rowLine({ schedule: null, ...lastOf({ state: 'skipped' }) }, NOW, nameOf)).toBe('No schedule · last run Mon 26 Oct, skipped. An earlier run is still waiting for approval.')
  })

  it('say a run nobody answered, and a run n8n lost after the yes, wrote nothing', () => {
    expect(stageWords(stageOfRun(run(failed, { state: 'expired' })), nameOf)).toBe('No answer. Nothing was written.')
    expect(stageWords(stageOfRun(run(failed, { state: 'lost' })), nameOf)).toBe('Approved, but the run stopped before it could make the change. Nothing was written.')
    expect(runPill({ state: 'lost', count: 0, tickets: true, approvedBy: [], declinedBy: null, whyStopped: null })).toEqual({ label: 'Lost', tone: 'bad' })
    expect(rowLine({ schedule: null, ...lastOf({ state: 'expired' }) }, NOW, nameOf)).toBe('No schedule · last run Mon 26 Oct, no answer. Nothing was written.')
  })

  it('say a run that is still going is running', () => {
    for (const view of [working, scheduled]) expect(stageWords(stageOfRun(run(view)), nameOf)).toBe('Running')
  })
})

describe('when a workflow runs next', () => {
  const at = '2026-11-16T01:00:00Z'
  const schedule = { ...(WATCHLIST.schedule as NonNullable<UseCaseView['schedule']>), held: null }
  it('is its next run while its schedule will start one, in the schedule’s zone', () => {
    expect(nextRunOf({ state: 'on', next_run_at: at, schedule })).toEqual({ at, zone: schedule.time_zone })
  })

  it('is nothing while it is paused, held or has no next run', () => {
    expect(nextRunOf({ state: 'paused', next_run_at: at, schedule })).toBeNull()
    expect(nextRunOf({ state: 'on', next_run_at: at, schedule: { ...schedule, held: 'owner_removed' } })).toBeNull()
    expect(nextRunOf({ state: 'on', next_run_at: null, schedule: null })).toBeNull()
    expect(nextRunOf(undefined)).toBeNull()
  })
})

describe('a workflow row’s line', () => {
  const line = (change: Partial<LastRun>, schedule: UseCaseView['schedule'] = { day: 'every_day', at: '08:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null }) =>
    rowLine({ schedule, ...lastOf(change) }, NOW, nameOf)

  it('says no runs yet for a workflow that never ran', () => {
    expect(rowLine({ schedule: null, last_run: null }, NOW, nameOf)).toBe('No schedule · no runs yet')
    expect(rowLine({ schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null }, last_run: null }, NOW, nameOf)).toBe('Mon 9:00 · no runs yet')
  })

  it('gives its schedule, then the day of the last run and where it stands', () => {
    expect(line({ state: 'failed', declined_by: null, reason: 'AgentError', at: '2026-11-04T00:00:00Z', stop: { at: '2026-11-04T00:00:00Z', what_happened: AGENT_STOPPED } })).toBe('Daily 8:00 · last run today, an agent could not finish its work')
    expect(line({ state: 'awaiting_approval', declined_by: null })).toBe('Daily 8:00 · last run Mon 26 Oct, waiting for approval')
  })

  it('says why a run stopped in the troubleshooter’s words from the platform, never a guess from the reason code', () => {
    const noStart = { state: 'failed', declined_by: null, reason: 'DispatchFailed', at: '2026-11-02T06:53:05Z', stop: { at: '2026-11-04T04:06:57Z', what_happened: NO_START_WORDS } } as const
    expect(line(noStart)).toBe("Daily 8:00 · last run today, the workflow has no Start from the Portal block, so the Portal couldn’t start it")
    expect(line(noStart)).not.toMatch(/could not be reached/)
  })

  it('dates a stopped run by when it last stopped, as Needs you does, not by when it started', () => {
    expect(line({ state: 'failed', declined_by: null, reason: 'DispatchFailed', at: '2026-10-26T01:41:00Z', stop: { at: '2026-11-02T04:06:57Z', what_happened: NO_START_WORDS } })).toMatch(/^Daily 8:00 · last run Mon 2 Nov, /)
  })

  it('keeps a name the stop starts with as it is', () => {
    const said = (what_happened: string) => line({ state: 'failed', declined_by: null, reason: 'AgentError', at: '2026-11-04T00:00:00Z', stop: { at: '2026-11-04T00:00:00Z', what_happened } })
    expect(said('GitHub didn’t answer.')).toBe('Daily 8:00 · last run today, GitHub didn’t answer')
    expect(said('Jira is not connected, so an agent couldn’t read it.')).toBe('Daily 8:00 · last run today, Jira is not connected, so an agent couldn’t read it')
  })

  it('names who declined, and never says a ticket was created', () => {
    expect(line({ decline_reason: 'Wrong version' })).toBe('Daily 8:00 · last run Mon 26 Oct, declined by Bob. Nothing was written.')
    expect(line({ declined_by: null })).toBe('Daily 8:00 · last run Mon 26 Oct, declined. Nothing was written.')
  })

  it('counts what a finished run wrote, as tickets or changes, and says when there was nothing to write', () => {
    expect(line({ state: 'succeeded', declined_by: null, proposed: 3, written: 3, approved_by: ['bob'] })).toBe('Daily 8:00 · last run Mon 26 Oct, 3 tickets created, approved by Bob')
    expect(line({ state: 'succeeded', declined_by: null, proposed: 2, written: 2, tickets: false })).toBe('Daily 8:00 · last run Mon 26 Oct, 2 changes written')
    expect(line({ state: 'succeeded', declined_by: null, proposed: 0, tickets: false })).toBe('Daily 8:00 · last run Mon 26 Oct, changed nothing')
  })

  it('says what a run that is writing creates, and that one in progress is running', () => {
    expect(line({ state: 'acting', declined_by: null, proposed: 1 })).toBe('Daily 8:00 · last run Mon 26 Oct, creating the ticket')
    for (const state of ['pending', 'working', 'proposed'] as const) expect(line({ state, declined_by: null })).toBe('Daily 8:00 · last run Mon 26 Oct, running')
  })

  it('gives the side panel the whole declined record, with the reason and any first yes', () => {
    const words = (change: Partial<LastRun>) => lastRunWords(lastOf(change), NOW, nameOf)
    expect(words({})).toBe('Mon 26 Oct: Declined by Bob. Nothing was written.')
    expect(words({ decline_reason: 'Wrong version' })).toBe('Mon 26 Oct: Declined by Bob. Nothing was written. Reason: Wrong version.')
    expect(words({ declined_by: 'alice', approved_by: ['bob'] })).toBe('Mon 26 Oct: Approved by Bob, then declined by Alice. Nothing was written.')
    expect(words({ state: 'failed', declined_by: null, reason: null })).toBe('Mon 26 Oct: Stopped')
    expect(words({ state: 'failed', declined_by: null, at: '2026-10-26T01:41:00Z', reason: 'AgentError', stop: { at: '2026-11-04T00:00:00Z', what_happened: AGENT_STOPPED } })).toBe('Today 8:00: An agent could not finish its work')
  })

  it('shows four states only: Draft, Waiting for approval, Live and Paused, and the run results stay in Recent runs', () => {
    const UC = { state: 'on', last_run: null } as Pick<UseCaseView, 'state' | 'last_run'>
    const say = (state: LastRun['state'], change: Partial<LastRun> = {}) => statusOf({ ...UC, last_run: { ...LAST, state, ...change } } as Pick<UseCaseView, 'state'>)
    const live = { state: 'live', label: 'Live', tone: undefined }
    for (const state of ['failed', 'lost', 'awaiting_approval', 'working', 'rejected', 'succeeded', 'skipped', 'expired'] as const) expect(say(state), `${state} is said on the last-run line, not in the state`).toEqual(live)
    expect(statusOf({ ...UC, state: 'draft' })).toEqual({ state: 'draft', label: 'Draft', tone: undefined })
    expect(statusOf({ ...UC, state: 'paused' })).toEqual({ state: 'paused', label: 'Paused', tone: undefined })
    expect(Object.values(STATE_LABEL)).toEqual(['Draft', 'Waiting for approval', 'Live', 'Paused'])
  })

  it('reads Live for a live workflow whose last run stopped, and the last-run line still says it stopped', () => {
    const useCase = { state: 'on', last_run: { ...LAST, state: 'failed', reason: 'AgentError', stop: { at: '2026-11-04T00:00:00Z', what_happened: AGENT_STOPPED } } } as Pick<UseCaseView, 'state' | 'last_run'>
    expect(statusOf(useCase).label).toBe('Live')
    expect(lastRunLine(useCase, new Date('2026-11-04T01:00:00Z'), nameOf)).toContain('an agent could not finish its work')
    expect(lastRunParts(useCase, new Date('2026-11-04T01:00:00Z'), nameOf)).toMatchObject({ stopped: true })
  })

  it('reads Live while a run waits at an Ask an Approver step, and the last-run line says it waits', () => {
    const useCase = { state: 'on', last_run: { ...LAST, state: 'awaiting_approval' } } as Pick<UseCaseView, 'state' | 'last_run'>
    expect(statusOf(useCase).label).toBe('Live')
    expect(lastRunLine(useCase, new Date('2026-11-04T01:00:00Z'), nameOf)).toContain('waiting for approval')
  })

  it('reads Waiting for approval on a draft whose Deploy to live waits for an Approver, as its drafted card and approval page say it (walk, 12 Dec 2026)', () => {
    const DRAFT = { state: 'draft', last_run: null } as Pick<UseCaseView, 'state' | 'last_run'>
    expect(statusOf({ ...DRAFT, deploy_waiting: true })).toEqual({ state: 'waiting', label: draftedPill('waiting').label, tone: 'wait' })
    expect(draftedPill('waiting').label).toBe('Waiting for approval')
    expect(statusOf({ ...DRAFT, deploy_waiting: false })).toEqual({ state: 'draft', label: 'Draft', tone: undefined })
  })

  it('never reads Needs you: that is a field Home sorts by, not a state', () => {
    const base = { state: 'on', last_run: null } as Pick<UseCaseView, 'state' | 'last_run'>
    for (const state of ['on', 'paused', 'draft', 'changed_outside'] as const) expect(statusOf({ ...base, state, needs_you: 'stopped' } as Pick<UseCaseView, 'state'>).label, state).not.toBe('Needs you')
  })
})

describe('a first run, as the set-up card says it', () => {
  it('says today or tomorrow, then the weekday within the week, then the date', () => {
    expect(firstRunWhen('2026-11-04T09:00:00Z', NOW)).toBe('today, 17:00')
    expect(firstRunWhen('2026-11-05T01:00:00Z', NOW)).toBe('tomorrow, 9:00')
    expect(firstRunWhen('2026-11-09T01:00:00Z', NOW)).toBe('Monday, 9:00')
    expect(firstRunWhen('2026-11-20T01:00:00Z', NOW)).toBe('Fri 20 Nov, 9:00')
  })
})

describe('when a request ends, as every page says it (ADR 0076)', () => {
  it('says Tuesday at 16:00 for a request sent on Friday at 16:00', () => {
    expect(endsWhen('2026-11-10T08:00:00Z', new Date('2026-11-06T08:00:00Z'))).toBe('Tuesday at 16:00')
  })

  it('says today, tomorrow, then the day', () => {
    expect(['2026-11-04T09:00:00Z', '2026-11-05T01:00:00Z', '2026-11-20T01:00:00Z'].map((iso) => endsWhen(iso, NOW))).toEqual(['today at 17:00', 'tomorrow at 9:00', 'Fri 20 Nov at 9:00'])
  })
})

describe('times, in Singapore time', () => {
  it('give a run’s start as today or its date, with the time', () => {
    expect(runWhen('2026-11-04T02:14:00Z', NOW)).toBe('Today, 10:14')
    expect(runWhen('2026-11-03T02:14:00Z', NOW)).toBe('Tue 3 Nov, 10:14')
    expect(runWhen('2027-01-04T01:00:00Z', NOW)).toBe('Mon 4 Jan 2027, 9:00')
  })

  it('give the list’s line a shorter date, with the time only for today', () => {
    expect(lineWhen('2026-11-04T02:14:00Z', NOW)).toBe('Today 10:14')
    expect(lineWhen('2026-11-03T02:14:00Z', NOW)).toBe('Tue 3 Nov')
  })

  it('count the day in Singapore, not in UTC', () => {
    expect(runWhen('2026-11-03T17:30:00Z', NOW)).toBe('Today, 1:30')
  })
})

describe('the next run', () => {
  it('reads Paused while the workflow is paused, the date when it has a schedule, and Not scheduled otherwise', () => {
    expect(nextRunWords(PAUSED, NOW)).toBe('Paused')
    expect(nextRunWords(WATCHLIST, NOW)).toBe('Mon 9 Nov, 9:00')
    expect(nextRunWords({ ...AGENTS, state: 'draft' }, NOW)).toBe('Not scheduled')
  })

  it('says a workflow that is on with no schedule runs only when you press Run now, unless Run now can’t start it', () => {
    expect(nextRunWords(AGENTS, NOW)).toBe('Runs only when you press Run now.')
    expect(nextRunWords({ ...AGENTS, start_refused: NO_START }, NOW)).toBe('Not scheduled')
    expect(nextRunWords({ ...AGENTS, state: 'paused' }, NOW)).toBe('Paused')
  })
})

const CAROL_LEFT = 'Not running: Carol is no longer on the People list. An Operator can take it over by saving the schedule.'
const heldBy = (held: ScheduleHold, held_words: string | null = CAROL_LEFT): UseCaseView => ({
  ...AGENTS,
  next_run_at: null,
  schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Carol', held, held_words },
})

describe('a schedule held because its owner can no longer run it', () => {
  it('says why on the workflow page in the platform’s own words, and the next run reads Not running', () => {
    expect(heldNote(heldBy('owner_removed'))).toBe(CAROL_LEFT)
    const notOperator = 'Not running: Carol can no longer run workflows. An Operator can take it over by saving the schedule.'
    expect(heldNote(heldBy('owner_not_an_operator', notOperator))).toBe(notOperator)
    expect(heldNote(heldBy('owner_removed', null)), 'held with no words still promises no run').toBe('Not running.')
    expect([nextRunWords(heldBy('owner_removed'), NOW), nextRunWords(HELD, NOW)]).toEqual(['Not running', 'Not running'])
  })

  it('says why in the same words as the Software page, which the platform sends on both views', () => {
    const words = (heldSchedule as WatchlistView).schedule?.held_words
    expect(words).toBe('Not running: Alice is no longer on the People list. An Operator can take it over by saving the schedule.')
    expect([heldNote(HELD), nextCheckWords(heldSchedule.schedule as ScheduleView, false)]).toEqual([words, words])
  })

  it('gives way to Paused, and says nothing while the schedule runs', () => {
    const paused: UseCaseView = { ...heldBy('owner_not_an_operator'), state: 'paused' }
    expect([heldNote(paused), nextRunWords(paused, NOW)]).toEqual([null, 'Paused'])
    expect([heldNote(WATCHLIST), heldNote(PAUSED), heldNote(AGENTS)]).toEqual([null, null, null])
  })
})

describe('when it runs', () => {
  it('gives the schedule’s own day and time, in Singapore time', () => {
    expect(whenWords(WATCHLIST)).toEqual({ words: 'Every Monday at 9:00', small: 'Singapore time (SGT).' })
    expect(whenWords({ schedule: { day: 'every_day', at: '17:30', time_zone: 'Asia/Singapore', owner_name: 'Alice' } })).toEqual({ words: 'Every day at 17:30', small: 'Singapore time (SGT).' })
    expect(whenWords({ schedule: { day: 'weekdays', at: '15:00', time_zone: 'Asia/Singapore', owner_name: 'Alice' } })).toEqual({ words: 'Every weekday at 15:00', small: 'Singapore time (SGT).' })
  })

  it('names the schedule’s own time zone when it is not Singapore', () => {
    const at = (time_zone: string) => whenWords({ schedule: { day: 'every_day', at: '17:30', time_zone, owner_name: 'Alice' } }).small
    expect(at('Europe/London')).toBe('London time.')
    expect(at('America/Los_Angeles')).toBe('Los Angeles time.')
    expect(at('UTC')).toBe('UTC.')
    expect(at('Etc/GMT+8'), 'Etc/GMT+8 is eight hours behind UTC').toBe('GMT-8.')
    expect(at('Etc/GMT-8')).toBe('GMT+8.')
    expect(at('Etc/GMT-14')).toBe('GMT+14.')
    expect([at('Etc/GMT+0'), at('Etc/GMT-0')], 'no offset is UTC').toEqual(['UTC.', 'UTC.'])
    expect(at('Etc/UTC')).toBe('UTC.')
    expect(at('Pacific/Port_Moresby')).toBe('Port Moresby time.')
    expect(at('Not/AZone'), 'a name the browser cannot read is named from its id').toBe('AZone time.')
    expect(at('Factory'), 'Factory is a real id the browser rejects').toBe('Factory time.')
    for (const utc of ['GMT', 'Etc/GMT', 'Etc/UCT', 'UCT', 'Universal', 'Zulu', 'Greenwich']) expect(at(utc), utc).toBe('UTC.')
    for (const utc of ['Etc/GMT0', 'GMT0', 'GMT+0', 'GMT-0']) expect(at(utc), utc).toBe('UTC.')
    expect(at('America/Port-au-Prince')).toBe('Port au Prince time.')
    expect(at('Africa/Porto-Novo')).toBe('Porto Novo time.')
    expect(at('America/Blanc-Sablon')).toBe('Blanc Sablon time.')
    expect(at('Asia/Ust-Nera')).toBe('Ust Nera time.')
    expect(at('America/Argentina/Buenos_Aires')).toBe('Buenos Aires time.')
    expect(at('EST5EDT'), 'a zone with no city shows its id, because today’s offset can be wrong on the run’s date').toBe('EST5EDT time.')
    expect(at('')).toBe('Singapore time (SGT).')
  })

  it('builds a formatter once per zone name, readable or not', () => {
    const build = vi.spyOn(formatterFactory, 'build')
    const now = new Date('2026-11-04T07:00:00Z')
    for (let i = 0; i < 5; i++) for (const zone of ['Pacific/Fiji', 'Not/AnotherZone', 'Asia/Singapore']) runWhen('2026-11-04T09:00:00Z', now, zone)
    const zones = build.mock.calls.map(([zone]) => zone)
    build.mockRestore()
    expect(zones.toSorted().filter((zone) => zone !== 'Asia/Singapore')).toEqual(['Not/AnotherZone', 'Pacific/Fiji'])
    expect(new Set(zones).size, 'no name is built twice').toBe(zones.length)
  })

  it('shows the next run in the schedule’s own time zone, and names the zone when it is not Singapore', () => {
    const london = { day: 'every_day' as const, at: '09:00', time_zone: 'Europe/London', owner_name: 'Alice' }
    const next = { name: 'Watchlist', state: 'on' as const, next_run_at: '2026-11-04T09:00:00Z', schedule: london }
    expect(nextRunWords(next, NOW)).toBe('Today, 9:00 London time')
    expect(nextRunAt(next.next_run_at, NOW, 'Europe/London')).toBe('Today, 9:00 London time')
    expect(nextRunWords({ ...next, schedule: { ...london, time_zone: 'Asia/Singapore' } }, NOW)).toBe('Today, 17:00')
    expect(nextRunAt(next.next_run_at, NOW, 'UTC')).toBe('Today, 9:00 UTC')
    expect(changeWords('resume', next, NOW)).toBe('Resumed. Next run Today, 9:00 London time.')
    expect(scheduleSavedWords(next, NOW)).toBe('Saved. Next run Today, 9:00 London time.')
  })

  it('says nothing more next to a Singapore time, or one with no zone, as every other time in the Portal is Singapore’s', () => {
    expect(nextRunAt('2026-11-04T09:00:00Z', NOW, 'Asia/Singapore')).toBe('Today, 17:00')
    expect(nextRunAt('2026-11-04T09:00:00Z', NOW)).toBe('Today, 17:00')
    expect(nextRunAt('2026-11-04T09:00:00Z', NOW, '')).toBe('Today, 17:00')
    expect([timesZone('Asia/Singapore'), timesZone(undefined), timesZone('Europe/London')]).toEqual(['Singapore time', 'Singapore time', 'London time'])
  })

  it('names a zone the browser cannot read from its id, and gives its times in Singapore with Singapore time next to them', () => {
    const build = formatterFactory.build
    const spy = vi.spyOn(formatterFactory, 'build').mockImplementation((zone) => {
      if (zone === 'Europe/Kyiv') throw new RangeError(`Invalid time zone specified: ${zone}`)
      return build(zone)
    })
    const kyiv = { day: 'every_day' as const, at: '09:00', time_zone: 'Europe/Kyiv', owner_name: 'Alice' }
    const next = { state: 'on' as const, next_run_at: '2026-11-04T09:00:00Z', schedule: kyiv }
    const factory = { ...next, schedule: { ...kyiv, time_zone: 'Factory' } }
    try {
      expect(whenWords(next).small).toBe('Kyiv time.')
      expect(nextRunWords(next, NOW), 'Kyiv would be 11:00, so the time is Singapore’s and says so').toBe('Today, 17:00 Singapore time')
      expect(timesZone('Europe/Kyiv')).toBe('Singapore time')
      expect(whenWords(factory).small).toBe('Factory time.')
      expect(nextRunWords(factory, NOW)).toBe('Today, 17:00 Singapore time')
      expect(scheduleSavedWords(factory, NOW)).toBe('Saved. Next run Today, 17:00 Singapore time.')
    } finally {
      spy.mockRestore()
    }
  })

  it('keeps the schedule while the workflow is paused, because Paused shows in the next run', () => {
    expect(whenWords(PAUSED)).toEqual({ words: 'Every Monday at 9:00', small: 'Singapore time (SGT).' })
    expect(nextRunWords(PAUSED, NOW)).toBe('Paused')
  })

  it('says only Run now starts a workflow with no schedule while it is on, and no more while Run now refuses it', () => {
    expect(whenWords(AGENTS)).toEqual({ words: 'Runs only when you press Run now.', small: '' })
    const paused: UseCaseView = { ...AGENTS, state: 'paused' }
    expect(whenWords(paused)).toEqual({ words: 'No schedule', small: '' })
    expect(whenWords({ ...AGENTS, state: 'draft' })).toEqual({ words: 'No schedule', small: '' })
  })
})

describe('the runs of a workflow', () => {
  const runs = [run(scheduled), run(done), run(declined), run(failed)]

  it('keep only that workflow’s runs, newest first', () => {
    expect(newestLiveRun([run(runs[0], { test: true, run_id: 'run_t' }), run(runs[0], { test: false, run_id: 'run_l' })])?.run_id).toBe('run_l')
    expect(newestLiveRun([run(runs[0], { test: true })])).toBeUndefined()
  })

  it('F08: draw only a run of the version the page shows, never an older version’s run under the same step names', () => {
    const older = run(runs[0], { test: false, run_id: 'run_v1', use_case_version: 1 })
    expect(newestLiveRun([older], 2)).toBeUndefined()
    expect(newestLiveRun([older], 1)?.run_id).toBe('run_v1')
    expect(newestLiveRun([run(runs[0], { test: false, run_id: 'run_v2', use_case_version: 2 }), older], 2)?.run_id).toBe('run_v2')
    expect(runsOf(runs, 'uc_01JB7').map((r) => r.run_id)).toEqual(['run_01JBA', 'run_01JB9', 'run_01JB8'])
  })
})

describe('the button at the end of a row', () => {
  const last = (change: Partial<LastRun>): LastRun => ({ ...LAST, declined_by: null, ...change })
  const yes = (youCanDecide: boolean) => last({ state: 'awaiting_approval', you_can_decide: youCanDecide })
  const stopped = last({ state: 'failed', retryable: true, reason: 'AgentError' })

  it('offers to decide exactly when the platform says the person can decide', () => {
    expect(rowAction(yes(true))).toEqual({ kind: 'decide', runId: 'run_07' })
    expect(rowAction(yes(false))).toBeNull()
  })

  it('offers nothing on a run the person may not decide, whoever they are', () => {
    expect(rowAction(yes(false))).toBeNull()
    expect(rowAction(yes(true))).toEqual({ kind: 'decide', runId: 'run_07' })
  })

  it('shows why a run stopped only to the person whose Needs you holds it', () => {
    expect(rowAction({ ...stopped, you_can_open: true })).toEqual({ kind: 'why', runId: 'run_07' })
    expect(rowAction({ ...stopped, you_can_open: false })).toBeNull()
  })

  it('is empty when the last run needs nobody', () => {
    expect(rowAction(last({ state: 'succeeded' }))).toBeNull()
    expect(rowAction(last({}))).toBeNull()
    expect(rowAction(null)).toBeNull()
  })
})

describe('where a row opens', () => {
  it('opens the workflow page for the Software watchlist, like any other workflow', () => {
    expect(workflowPath(WATCHLIST)).toBe('/workflows/uc_01JB7')
    expect(workflowPath(PAUSED)).toBe(`/workflows/${PAUSED.use_case_id}`)
  })

  it('opens the workflow page for any other workflow', () => {
    expect(workflowPath(AGENTS)).toBe('/workflows/uc_01JD0')
  })
})

describe('a draft’s test run, in the same words everywhere', () => {
  const passed: LastRun = { ...LAST, state: 'succeeded', test: true, declined_by: null, proposed: 1, outcome: 'test_passed' }

  it('says a test run that stopped at the yes passed and wrote nothing, on the row and in Recent runs, never Done', () => {
    expect(stageWords(stageOfLast(passed), (id) => id)).toBe('Check passed. Changed nothing.')
    expect(runPill(stageOfLast(passed)).label).toBe('Check passed')
  })

  it('says a test run that stopped at one of our blocks in our platform’s words, with the block, keeping its capitals (W16c)', () => {
    const stopped: LastRun = { ...passed, state: 'failed', outcome: null, stop: { at: '2026-12-05T09:20:00Z', what_happened: 'In “Read stale open tickets”, Jira refused to read OPS (400).' } }
    expect(stageWords(stageOfLast(stopped), (id) => id)).toBe('Check stopped: in “Read stale open tickets”, Jira refused to read OPS (400)')
  })

  it('gives a draft only Delete in its menu: no Run now, no Pause, and no Test run there, since its Test run sits beside Deploy to live', () => {
    const draft = { ...AGENTS, state: 'draft' as const }
    expect(controlsOf(draft, ALICE)).toEqual(['delete'])
    expect(controlsOf(draft, BOB)).toEqual([])
  })

  it('offers no Run now and no test run while nothing in n8n can start it, and says why under When', () => {
    const noStart = { ...AGENTS, start_refused: NO_START }
    expect(controlsOf(noStart, ALICE)).toEqual(['pause', 'delete'])
    expect(controlsOf({ ...noStart, state: 'draft' as const }, ALICE)).toEqual(['delete'])
    expect(whenWords(noStart)).toEqual({ words: 'No schedule', small: NO_START })
    const daily = { day: 'every_day', at: '03:00', time_zone: 'Asia/Singapore', owner_name: null } as const
    expect(whenWords({ ...noStart, schedule: daily }).small).toBe(`Singapore time (SGT). ${NO_START}`)
  })
})

describe('the manage controls of a workflow page', () => {
  it('give an Operator Run now, Pause and Delete while it is on, and Resume and Delete while it is paused', () => {
    for (const operator of [ALICE, CAROL]) {
      expect(controlsOf(AGENTS, operator)).toEqual(['run', 'pause', 'delete'])
      expect(controlsOf({ ...AGENTS, state: 'paused' }, operator)).toEqual(['resume', 'delete'])
    }
  })

  it('give an Approver who is not an Operator none', () => {
    expect(controlsOf(AGENTS, BOB)).toEqual([])
    expect(controlsOf({ ...AGENTS, state: 'paused' }, BOB)).toEqual([])
  })

  it('keep Resume in the title row, and Run now, Pause and Delete in the menu, so a press that finds the workflow changed hands focus to a control still on the page', () => {
    const shown = (useCase: UseCaseView) => controlsOf(useCase, ALICE).map(placeOf)
    expect(shown({ ...AGENTS, state: 'paused' })).toEqual(['switch', 'more'])
    expect(placeAfterRedraw(PLACES_IN_PAGE_ORDER, placeOf('run'), shown({ ...AGENTS, state: 'paused' }))).toBe('more')
    expect(placeAfterRedraw(PLACES_IN_PAGE_ORDER, placeOf('pause'), shown({ ...AGENTS, state: 'paused' }))).toBe('more')
    expect(placeAfterRedraw(PLACES_IN_PAGE_ORDER, placeOf('resume'), shown({ ...AGENTS, state: 'paused' }))).toBe('switch')
  })

  it('give the Software watchlist the same Pause and Resume as any workflow, and no Delete, and Run now like any workflow', () => {
    expect(controlsOf(WATCHLIST, ALICE)).toEqual(['run', 'pause'])
    expect(controlsOf(PAUSED, ALICE)).toEqual(['resume'])
    expect(controlsOf({ ...WATCHLIST, state: 'paused' }, ALICE)).toEqual(['resume'])
    expect(controlsOf(WATCHLIST, BOB)).toEqual([])
  })
})

describe('the rows of the list', () => {
  const last = (change: Partial<LastRun>): LastRun => ({ ...LAST, declined_by: null, ...change })
  const nudge: UseCaseView = { ...AGENTS, use_case_id: 'uc_nudge', name: 'Stale ticket nudge', instruction: 'Ask owners about old tickets.', state: 'paused', last_run: null }
  const bugs: UseCaseView = { ...AGENTS, use_case_id: 'uc_bugs', name: 'Morning bug report check', instruction: 'Raise a ticket for each new bug report.', last_run: last({ run_id: 'run_bugs', state: 'failed', retryable: true, reason: 'AgentError' }) }
  const watchlist = (viewer: Viewer): UseCaseView => ({ ...WATCHLIST, needs_you: viewer === BOB ? ('approval' as const) : null, last_run: last({ run_id: 'run_01JB8', state: 'awaiting_approval', you_can_decide: viewer === BOB }) })
  /** Only Alice started the stopped run, so only she has it in Needs you. Carol is an Operator, but it is not her work. */
  const useCasesFor = (viewer: Viewer) => [nudge, watchlist(viewer), { ...bugs, needs_you: viewer.id === 'alice' ? ('stopped' as const) : null, last_run: last({ ...bugs.last_run, you_can_open: viewer.id === 'alice' }) }]
  const ids = (rows: { useCase: UseCaseView }[]) => rows.map((row) => row.useCase.use_case_id)

  it('put the rows that need you first and keep the platform’s order for the rest', () => {
    expect(ids(rowsOf(useCasesFor(BOB), BOB, 'all', ''))).toEqual(['uc_01JB7', 'uc_nudge', 'uc_bugs'])
    expect(ids(rowsOf(useCasesFor(CAROL), CAROL, 'all', '')), 'Carol has no action on the stopped run').toEqual(['uc_nudge', 'uc_01JB7', 'uc_bugs'])
  })

  it('take each row’s action from its last run, and none when Needs you already offers that run', () => {
    expect(rowsOf(useCasesFor(ALICE), ALICE, 'all', '').map((row) => row.action?.runId ?? null)).toEqual(['run_bugs', null, null])
    expect(rowsOf(useCasesFor(ALICE), ALICE, 'all', '', new Set(['run_bugs'])).map((row) => row.action)).toEqual([null, null, null])
  })

  it('filter by the state, whoever asks', () => {
    expect(ids(rowsOf(useCasesFor(ALICE), ALICE, 'live', ''))).toContain('uc_bugs')
    expect(ids(rowsOf(useCasesFor(BOB), BOB, 'live', ''))).toContain('uc_bugs')
    expect(ids(rowsOf(useCasesFor(CAROL), CAROL, 'live', ''))).toContain('uc_bugs')
    expect(ids(rowsOf(useCasesFor(BOB), BOB, 'paused', ''))).toEqual(['uc_nudge'])
    expect(ids(rowsOf(useCasesFor(BOB), BOB, 'draft', ''))).toEqual([])
    expect(ids(rowsOf(useCasesFor(BOB), BOB, 'waiting', ''))).toEqual([])
  })

  it('find a workflow by words in its name or what it does, in any case', () => {
    expect(ids(rowsOf(useCasesFor(BOB), BOB, 'all', '  BUG '))).toEqual(['uc_bugs'])
    expect(ids(rowsOf(useCasesFor(BOB), BOB, 'all', 'old tickets'))).toEqual(['uc_nudge'])
    expect(ids(rowsOf(useCasesFor(BOB), BOB, 'paused', 'bug'))).toEqual([])
  })
})

describe('Run now', () => {
  function harness() {
    const started: { useCaseId: string; idempotencyKey: string }[] = []
    const outcomes: RunNowOutcome[] = []
    const opened: string[] = []
    const refused: unknown[] = []
    const latch = createLatch()
    let key = 'key-1'
    const press = () =>
      pressRunNow(
        latch,
        (input, outcome) => {
          started.push(input)
          outcomes.push(outcome)
        },
        { useCaseId: 'uc_01JB7', idempotencyKey: key },
        { open: (runId) => opened.push(runId), refused: (error) => refused.push(error) },
      )
    return { started, outcomes, opened, refused, press, rekey: (next: string) => (key = next) }
  }

  it('starts one run for two presses in one tick', () => {
    const h = harness()
    h.press()
    h.press()
    expect(h.started).toEqual([{ useCaseId: 'uc_01JB7', idempotencyKey: 'key-1' }])
  })

  it('opens the new run’s page when the platform answers', () => {
    const h = harness()
    h.press()
    h.outcomes[0]?.onSuccess?.({ run_id: 'run_new' })
    h.outcomes[0]?.onSettled?.()
    expect(h.opened).toEqual(['run_new'])
  })

  it('hands a refusal to the page, so it can read the workflow again', () => {
    const h = harness()
    const paused = new ApiError(409, { detail: 'This workflow is paused. Resume it to start a run.' })
    h.press()
    h.outcomes[0]?.onError?.(paused)
    expect(h.refused).toEqual([paused])
    expect(h.opened).toEqual([])
  })

  it('lets the next press through once the platform answered, with the key it is given', () => {
    const h = harness()
    h.press()
    h.outcomes[0]?.onSettled?.()
    h.press()
    expect(h.started.map((s) => s.idempotencyKey)).toEqual(['key-1', 'key-1'])
    expect(h.opened).toEqual([])
  })
})

describe('pausing, resuming, deleting and putting back', () => {
  it('sends one change for two presses in one tick, and the next once the platform answered', () => {
    const sent: string[] = []
    const outcomes: ChangeOutcome<unknown>[] = []
    const settled: string[] = []
    const latch = createLatch()
    const press = (change: 'pause' | 'resume' | 'delete' | 'restore') =>
      pressChange(
        latch,
        (outcome) => {
          sent.push(change)
          outcomes.push(outcome)
        },
        { onSettled: () => settled.push(change) },
      )
    press('pause')
    press('delete')
    expect(sent).toEqual(['pause'])
    outcomes[0]?.onSettled?.()
    expect(settled).toEqual(['pause'])
    press('resume')
    expect(sent).toEqual(['pause', 'resume'])
  })

  it('say what happened in plain words', () => {
    expect(changeWords('pause', PAUSED, NOW)).toBe('Paused. Software watchlist won’t run until you resume it.')
    expect(changeWords('resume', WATCHLIST, NOW)).toBe('Resumed. Next run Mon 9 Nov, 9:00.')
    expect(changeWords('resume', AGENTS, NOW)).toBe('Resumed. LangGraph release check can run again.')
    expect(changeWords('delete', AGENTS, NOW)).toBe('Deleted LangGraph release check.')
    expect(changeWords('restore', AGENTS, NOW)).toBe('Put back.')
  })

  it('say why a change did not go through', () => {
    const name = 'LangGraph release check'
    expect(changeProblem('pause', name, new ApiError(404, { detail: 'No such workflow' }), words)).toBe('Could not pause LangGraph release check. It was deleted.')
    expect(changeProblem('restore', name, new ApiError(410, { detail: 'gone' }), words)).toBe('Could not put LangGraph release check back. It was deleted more than a day ago.')
    expect(changeProblem('restore', name, new ApiError(404, { detail: 'No such workflow' }), words)).toBe('Could not put LangGraph release check back. The platform has no record of it.')
    expect(changeProblem('delete', name, new ApiError(403, { detail: 'Only an Operator can change workflows.' }), words)).toBe('Could not delete LangGraph release check. Only an Operator can change workflows.')
    expect(changeProblem('resume', name, new ApiError(503, null), words)).toBe('Could not resume LangGraph release check. The platform had a problem. Try again in a moment.')
  })
})

describe('a refusal that means the page shows an old state', () => {
  it('is a 409, such as Run now on a workflow someone else paused', () => {
    expect(meansOutOfDate(new ApiError(409, { detail: 'This workflow is paused. Resume it to start a run.' }))).toBe(true)
  })

  it('is a 404, such as any press on a workflow someone else deleted', () => {
    expect(meansOutOfDate(new ApiError(404, { detail: 'No such workflow' }))).toBe(true)
  })

  it('is not any other answer', () => {
    for (const status of [403, 410, 503]) expect(meansOutOfDate(new ApiError(status, null)), String(status)).toBe(false)
    expect(meansOutOfDate(new TypeError('Failed to fetch'))).toBe(false)
  })
})

describe('rereading a workflow that changed under the Operator', () => {
  const run = (error: unknown) => {
    const said: string[] = []
    rereadWhenOutOfDate('uc_1', (pressed: string) => said.push(`focus ${pressed}`), (id) => said.push(`reread ${id}`))('switch')(error)
    return said
  }

  it('moves focus and rereads on a 409 or a 404', () => {
    expect(run(new ApiError(409, null))).toEqual(['focus switch', 'reread uc_1'])
    expect(run(new ApiError(404, null))).toEqual(['focus switch', 'reread uc_1'])
  })

  it('does nothing for any other answer', () => {
    expect(run(new ApiError(503, null))).toEqual([])
    expect(run(new Error('offline'))).toEqual([])
  })
})

describe('changing a workflow’s schedule', () => {
  it('is for Operators, and not for the Software watchlist, whose schedule is saved on the Software page', () => {
    expect([ALICE, BOB, CAROL].map((viewer) => mayChangeSchedule(AGENTS, viewer))).toEqual([true, false, true])
    expect([ALICE, CAROL].map((viewer) => mayChangeSchedule(WATCHLIST, viewer))).toEqual([false, false])
  })

  it('is not offered for a workflow made in n8n, whose schedule is changed in n8n', () => {
    expect([ALICE, CAROL].map((viewer) => mayChangeSchedule({ ...AGENTS, made_in_n8n_by: 'carol' }, viewer))).toEqual([false, false])
  })

  it('says when it runs next, in the schedule’s own time', () => {
    const saved = { ...AGENTS, state: 'on' as const, next_run_at: '2026-11-09T01:00:00Z', schedule: { day: 'monday' as const, at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null } }
    expect(scheduleSavedWords(saved, NOW)).toBe('Saved. Next run Mon 9 Nov, 9:00.')
  })

  it('says a paused workflow runs on it once resumed, since a paused one names no next run', () => {
    expect(scheduleSavedWords({ ...AGENTS, state: 'paused', next_run_at: null }, NOW)).toBe('Saved. It runs on this schedule once you resume it.')
  })

  it('reads the workflow again, off the pressed control, when the platform says it changed or is gone', () => {
    const seen: string[] = []
    const again = rereadWhenOutOfDate('uc_1', () => seen.push('focus'), (id) => seen.push(`reread ${id}`))('schedule')
    again(new ApiError(409, { detail: 'The Software watchlist’s schedule is saved on the Software page.' }))
    again(new ApiError(403, { detail: 'Only an Operator can change workflows.' }))
    expect(seen).toEqual(['focus', 'reread uc_1'])
  })
})

describe('what happens when a schedule is saved', () => {
  const saved = { ...AGENTS, next_run_at: '2026-11-09T01:00:00Z' } as UseCaseView
  type Answers = { onSuccess: (view: UseCaseView) => void; onError: (failure: unknown) => void }
  const setup = (answer: (answers: Answers) => void) => {
    const seen: string[] = []
    const form = { onSuccess: () => seen.push('closed'), onError: (failure: unknown) => seen.push(`shown ${(failure as ApiError).status}`) }
    const mutate = (_body: unknown, answers: Answers) => answer(answers)
    const save = scheduleSaver(mutate, {
      useCaseId: 'uc_1',
      now: NOW,
      say: (text) => seen.push(`said ${text}`),
      refocus: () => seen.push('focus'),
      reread: (id) => seen.push(`reread ${id}`),
      stale: () => seen.push('closed, the workflow read again shows in its place'),
    })
    save({ day: 'monday', at: '09:00', expected_version: 1, expected_schedule: null }, form)
    return seen
  }

  it('closes the form and says the schedule is saved, with the next run', () => {
    expect(setup((answers) => answers.onSuccess(saved))).toEqual(['closed', 'said Saved. Next run Mon 9 Nov, 9:00.'])
  })

  it('shows the refusal and reads the workflow again when it changed or is gone', () => {
    expect(setup((answers) => answers.onError(new ApiError(409, { detail: 'x' })))).toEqual(['shown 409', 'focus', 'reread uc_1'])
    expect(setup((answers) => answers.onError(new ApiError(404, { detail: 'x' })))).toEqual(['shown 404', 'focus', 'reread uc_1'])
  })

  it('only shows any other refusal', () => {
    expect(setup((answers) => answers.onError(new ApiError(403, { detail: 'x' })))).toEqual(['shown 403'])
  })

  it('gives way to the workflow read again when a teammate changed it since the form opened, so the new schedule shows', () => {
    const changed = new ApiError(409, { detail: CHANGED_SINCE_OPENED })
    expect(setup((answers) => answers.onError(changed))).toEqual(['closed, the workflow read again shows in its place', 'focus', 'reread uc_1'])
    expect(CHANGED_SINCE_OPENED).toBe('Changed since you opened it. Nothing was saved.')
    expect(changedSinceOpened(changed)).toBe(true)
    expect(changedSinceOpened(new ApiError(409, { detail: 'Changed again since, in n8n. Nothing was saved.' })), 'a change made in n8n keeps the form open').toBe(false)
  })
})

describe('the More actions menu', () => {
  const SCHEDULED = { ...AGENTS, schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null } } as UseCaseView

  it('shows Run now as its own button next to Pause for every live workflow an Operator can start, scheduled or not', () => {
    expect(showsRunNow(AGENTS, ALICE)).toBe(true)
    expect(showsRunNow(SCHEDULED, ALICE), 'I7: the schedule runs by itself, but Run now is still the press a person can make now').toBe(true)
    expect(showsRunNow(SCHEDULED, CAROL)).toBe(true)
  })

  it('never shows Run now as its own button when nothing can start, for an Approver, or while paused', () => {
    expect(showsRunNow({ ...SCHEDULED, state: 'paused' }, ALICE)).toBe(false)
    expect(showsRunNow(SCHEDULED, BOB)).toBe(false)
    expect(showsRunNow({ ...AGENTS, grade: 'cant_run' }, ALICE)).toBe(false)
    expect(showsRunNow({ ...SCHEDULED, deleted_in_n8n_at: '2026-11-09T01:00:00Z' }, ALICE)).toBe(false)
    expect(showsRunNow({ ...AGENTS, start_refused: 'Not running. The owner left the team.' }, ALICE)).toBe(false)
  })

  it.each([
    ['can’t run, so every run stops at its first block', { grade: 'cant_run' }],
    ['was deleted in n8n, so it won’t run again', { deleted_in_n8n_at: '2026-11-09T01:00:00Z' }],
    ['could not move to its own n8n workflow, so the platform refuses the start', { move_refused: 'Not running. n8n did not take it yet.' }],
  ] as const)('never leads with Run now on a workflow that %s, and keeps it in the menu where its refusal can be read', (_, state) => {
    const useCase = { ...AGENTS, ...state } as UseCaseView
    expect(showsRunNow(useCase, ALICE)).toBe(false)
  })

})

describe('the status banner', () => {
  const NOW = new Date('2026-11-04T15:00:00+08:00')
  const on = { ...AGENTS, next_run_at: '2026-11-09T01:00:00Z', schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null } } as UseCaseView
  const last = (change: Partial<LastRun>): LastRun => ({ ...LAST, declined_by: null, ...change })
  const facts = (change: object) => ({ useCase: on, viewer: ALICE, now: NOW, nameOf, ...change })
  const withLast = (change: Partial<LastRun>) => ({ ...on, last_run: last(change) }) as UseCaseView
  const stoppedAt = (change: Partial<LastRun> = {}) => withLast({ run_id: 'run_stop', state: 'failed', at: '2026-11-04T00:00:00Z', reason: 'AgentError', stop: { at: '2026-11-04T00:00:00Z', what_happened: AGENT_STOPPED }, ...change })

  it('says a workflow that is on has its next run, and offers no button', () => {
    expect(bannerOf(facts({}))).toEqual({ tone: 'ok', text: 'Live. Next run Mon 9 Nov, 9:00.', action: null, calm: true })
  })

  it('calls only the banner that says it is live and when it runs calm, and gives the page its quiet line instead', () => {
    expect(bannerOf(facts({})).calm).toBe(true)
    expect(nextRunLine(on, NOW)).toBe('Next run Mon 9 Nov, 9:00')
    expect(bannerOf(facts({ useCase: { ...on, schedule: null, next_run_at: null } }))).toMatchObject({ text: 'Live. Runs only when you press Run now.', calm: true })
    expect(nextRunLine({ ...on, schedule: null, next_run_at: null }, NOW)).toBe('Runs only when you press Run now.')
    expect(nextRunLine({ ...on, next_run_at: null }, NOW)).toBeNull()
    for (const useCase of [stoppedAt(), { ...on, state: 'paused' as const }, { ...on, state: 'changed_outside' as const }, { ...on, move_refused: 'Not running.' }, { ...on, not_deployed: 'Not deployed.' }, { ...on, grade: 'cant_run' as const }]) {
      expect(bannerOf(facts({ useCase })).calm, useCase.state).toBeUndefined()
    }
  })

  it('says why a workflow that could not move to n8n starts no run, and never that it runs', () => {
    const refused = 'Not running. It could not move to its own n8n workflow: "Compare" writes to a place the platform does not allow. Fix that step, or ask for help.'
    const stuck = { ...on, next_run_at: null, move_refused: refused } as UseCaseView
    expect(bannerOf(facts({ useCase: stuck }))).toEqual({ tone: 'bad', text: refused, action: null })
    expect(nextRunWords(stuck, NOW)).toBe('Not running')
    expect(rowLine(stuck, NOW, nameOf)).toBe('Mon 9:00, not running · no runs yet')
    expect(needsFix(stuck)).toBe(true)
  })

  it('says why a workflow no deploy record counts for starts no run, with the way back, and offers no Run now', () => {
    const words = 'Its version in use was never deployed to live, so every run is refused. An Operator can change it through a sandbox copy and deploy the change to live.'
    const unrecorded = { ...on, not_deployed: words } as UseCaseView
    expect(bannerOf(facts({ useCase: unrecorded }))).toEqual({ tone: 'bad', text: words, action: null })
    expect(bannerOf(facts({ useCase: { ...unrecorded, state: 'paused' } })).text, 'Resume won’t make it run').toBe(words)
    expect(nextRunWords(unrecorded, NOW)).toBe('Not running')
    expect(controlsOf(unrecorded, ALICE)).toEqual(['pause', 'delete'])
  })

  it('says a workflow with no schedule runs only when you press Run now, and never while Run now can’t start it', () => {
    expect(bannerOf(facts({ useCase: AGENTS })).text).toBe('Live. Runs only when you press Run now.')
    expect(bannerOf(facts({ useCase: { ...AGENTS, start_refused: NO_START } })).text).toBe('Live.')
  })

  it('holds Resume for an Operator while paused, and tells an Approver an Operator resumes it, with no action', () => {
    const paused = { ...on, state: 'paused' } as UseCaseView
    expect(bannerOf(facts({ useCase: paused }))).toEqual({ tone: 'off', text: 'Paused. It won’t run until you resume it.', action: { kind: 'resume' } })
    expect(bannerOf(facts({ useCase: paused, viewer: BOB }))).toEqual({ tone: 'off', text: 'Paused. It won’t run until an Operator resumes it.', action: null })
  })

  it('lets a paused workflow say Paused even when its last run stopped', () => {
    expect(bannerOf(facts({ useCase: { ...stoppedAt(), state: 'paused' } })).tone).toBe('off')
  })

  it('for a stopped run, says when it stopped and why, as one sentence, and opens the run, as the sketch does', () => {
    expect(bannerOf(facts({ useCase: stoppedAt() }))).toEqual({ tone: 'bad', text: 'Stopped today at 8:00. An agent could not finish its work.', action: { kind: 'open', runId: 'run_stop' } })
    expect(bannerOf(facts({ useCase: stoppedAt({ retryable: true }) })).action, 'Retry is on the run, never in the banner').toEqual({ kind: 'open', runId: 'run_stop' })
    expect(bannerOf(facts({ useCase: stoppedAt({ reason: null, stop: null }) })).text).toBe('Stopped today at 8:00.')
  })

  it('says when it last stopped, the time Needs you gives, not when it started', () => {
    const retried = stoppedAt({ at: '2026-11-02T06:53:05Z', stop: { at: '2026-11-04T00:00:00Z', what_happened: NO_START_WORDS } })
    expect(bannerOf(facts({ useCase: retried })).text).toBe(`Stopped today at 8:00. ${NO_START_WORDS}`)
  })

  it('names the stop in the platform’s words, as the Workflows list does, and an Approver reads it and opens the run too', () => {
    const useCase = stoppedAt({ reason: 'DispatchFailed', stop: { at: '2026-11-04T00:00:00Z', what_happened: NO_START_WORDS } })
    expect(bannerOf(facts({ useCase })).text).toBe(`Stopped today at 8:00. ${NO_START_WORDS}`)
    expect(bannerOf(facts({ useCase })).text).not.toMatch(/could not be reached/)
    expect(bannerOf(facts({ useCase, viewer: BOB }))).toEqual(bannerOf(facts({ useCase })))
  })

  it('for a run waiting for approval, offers Review and decide only when the platform says the person may decide', () => {
    const mayDecide = withLast({ state: 'awaiting_approval', you_can_decide: true })
    const mayNot = withLast({ state: 'awaiting_approval', you_can_decide: false })
    expect(bannerOf(facts({ useCase: mayDecide })).action).toEqual({ kind: 'decide', runId: 'run_07' })
    expect(bannerOf(facts({ useCase: mayNot })).action, 'someone who may not decide can still open the run, as in the sketch').toEqual({ kind: 'open', runId: 'run_07' })
    expect(bannerOf(facts({ useCase: mayNot }))).toMatchObject({ tone: 'wait', text: 'Waiting for approval.' })
  })

  it('says a held schedule is not running, and why', () => {
    const held = { ...on, next_run_at: null, schedule: { ...on.schedule, held: 'owner_removed' } } as UseCaseView
    expect(bannerOf(facts({ useCase: held })).text).toContain('Not running')
  })

  /** Every state a run can end its stage in, with the workflow's pill and banner the page draws for it. They must say the same state. */
  const EVERY_STATE: Record<LastRun['state'], { readonly pill: string; readonly banner: string; readonly tone: string; readonly opens: boolean }> = {
    awaiting_approval: { pill: 'Live', banner: 'Waiting for approval.', tone: 'wait', opens: true },
    failed: { pill: 'Live', banner: 'Stopped today at 8:00. An agent could not finish its work.', tone: 'bad', opens: true },
    lost: { pill: 'Live', banner: 'Lost today at 8:00. Approved, but the run stopped before it could make the change. Nothing was written.', tone: 'bad', opens: true },
    expired: { pill: 'Live', banner: 'Live. Next run Mon 9 Nov, 9:00.', tone: 'ok', opens: false },
    skipped: { pill: 'Live', banner: 'Live. Next run Mon 9 Nov, 9:00.', tone: 'ok', opens: false },
    rejected: { pill: 'Live', banner: 'Live. Next run Mon 9 Nov, 9:00.', tone: 'ok', opens: false },
    succeeded: { pill: 'Live', banner: 'Live. Next run Mon 9 Nov, 9:00.', tone: 'ok', opens: false },
    pending: { pill: 'Live', banner: 'Running now.', tone: 'new', opens: true },
    working: { pill: 'Live', banner: 'Running now.', tone: 'new', opens: true },
    proposed: { pill: 'Live', banner: 'Running now.', tone: 'new', opens: true },
    acting: { pill: 'Live', banner: 'Creating the tickets now.', tone: 'new', opens: true },
  }

  it.each(Object.entries(EVERY_STATE))('gives a %s run the pill and the banner that say the same state', (state, want) => {
    const stopped = state === 'failed'
    const useCase = withLast({ state: state as LastRun['state'], you_can_open: stopped, at: '2026-11-04T00:00:00Z', reason: stopped ? 'AgentError' : null, stop: stopped ? { at: '2026-11-04T00:00:00Z', what_happened: AGENT_STOPPED } : null })
    const pill = statusOf(useCase).label
    const banner = bannerOf(facts({ useCase }))
    expect({ pill, banner: banner.text, tone: banner.tone, opens: banner.action?.kind === 'open' }).toEqual(want)
    expect(Object.values(STATE_LABEL), 'the pill is one of the four').toContain(pill)
  })
})

describe('who can approve at an Ask an Approver step', () => {
  const person = (id: string, approver = true) => ({ id, display: id.charAt(0).toUpperCase() + id.slice(1), approver })
  const PEOPLE = [person('alice', false), person('bob'), person('erin'), person('carol', false)]
  const own = (extra: Partial<Parameters<typeof whoCanApprove>[0]> = {}) => ({ owner: 'alice', schedule: null, ...extra })

  it('names the Approvers, the reader first as You', () => {
    expect(whoCanApprove(own(), PEOPLE, 'alice', 1)).toBe('Bob or Erin')
    expect(whoCanApprove(own(), PEOPLE, 'erin', 1)).toBe('You or Bob')
  })

  it('leaves out everyone whose work a run is: the owner, whoever a scheduled run starts as and whoever set the time', () => {
    const all = ['alice', 'bob', 'carol', 'dave', 'erin'].map((id) => person(id))
    expect(whoCanApprove(own({ schedule: { starts_as: 'carol', owner_name: 'Dave' } }), all, 'alice', 1)).toBe('Bob or Erin')
  })

  it('says two Approvers decide in turn', () => {
    expect(whoCanApprove(own(), PEOPLE, 'alice', 2)).toBe('Bob and Erin, in turn')
    expect(whoCanApprove(own(), [...PEOPLE, person('dan')], 'alice', 2)).toBe('2 of Bob, Erin or Dan, in turn')
  })

  it('gives a count where the names would not fit', () => {
    const many = ['bob', 'dan', 'erin', 'farah', 'gita'].map((id) => person(id))
    expect(whoCanApprove(own(), many, 'alice', 1)).toBe('Any of 5 Approvers')
    expect(whoCanApprove(own(), many, 'alice', 2)).toBe('2 of 5 Approvers, in turn')
  })

  it('says when too few can approve, and guesses nothing before the People list is in', () => {
    expect(whoCanApprove(own({ owner: 'bob' }), [person('bob')], 'bob', 1)).toBe('Needs another Approver')
    expect(whoCanApprove(own(), undefined, 'alice', 1)).toBe('')
  })
})

describe('what Delete says is lost', () => {
  it('names the workflow, its schedule, the runs that stay and the Undo', () => {
    expect(deleteWords('LangGraph release check', 3)).toBe(
      'LangGraph release check leaves Workflows, and its schedule stops, so no more runs start. Its 3 past runs stay in the record, with who approved what. Undo stays in the message that follows.',
    )
  })

  it('says so when it has no runs', () => {
    expect(deleteWords('Nudge', 0)).toContain('It has no runs yet.')
  })

  it('says one past run stays, in the singular', () => {
    expect(deleteWords('Nudge', 1)).toContain('Its 1 past run stays in the record')
  })

  it('says nothing about runs until they have loaded', () => {
    const words = deleteWords('Nudge', null)
    expect(words).not.toMatch(/runs yet|past run/)
    expect(words).toBe('Nudge leaves Workflows, and its schedule stops, so no more runs start. Undo stays in the message that follows.')
  })
})

describe('the Versions words', () => {
  const nameOf = (id: string) => ({ alice: 'Alice', carol: 'Carol' })[id] ?? id
  const at = (day: VersionSchedule['day'], clock: string, zone = 'Asia/Singapore'): VersionSchedule => ({ day, at: clock, time_zone: zone })
  const version = (change: Partial<VersionView> & Pick<VersionView, 'version'>): VersionView => ({
    at: '2026-11-04T01:10:00Z',
    by: 'carol',
    via: 'page',
    change: null,
    undid: null,
    running: false,
    publisher_unknown: false,
    ...change,
  })
  const moved = (before: VersionSchedule | null, after: VersionSchedule | null) => ({ schedule: { before, after } })

  it('says a first schedule was set, and an Undo of it leaves none', () => {
    expect(versionWords(version({ version: 2, change: moved(null, at('monday', '09:00')) }), nameOf)).toBe('Carol set it to run every Monday at 9:00.')
    expect(versionWords(version({ version: 3, undid: 2, change: moved(at('monday', '09:00'), null) }), nameOf)).toBe('Carol undid version 2, so it has no schedule again.')
  })

  it('names a zone that is not Singapore', () => {
    const words = versionWords(version({ version: 2, change: moved(at('monday', '09:00', 'Europe/London'), at('friday', '17:30')) }), nameOf)
    expect(words).toBe('Carol changed when it runs from every Monday at 9:00 London time to every Friday at 17:30.')
  })

  it('says what an Undo published, and that a paused workflow won’t run until it is resumed, as the prototype’s edit card does', () => {
    const schedule = { day: 'weekdays' as const, at: '08:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null }
    const undone = { name: 'Morning new-ticket check', version: 3, state: 'on' as const, schedule }
    expect(undoneWords(undone)).toBe('Undone, as version 3. Morning new-ticket check runs every weekday at 8:00 now.')
    expect(undoneWords({ ...undone, state: 'paused' })).toBe('Undone, as version 3. Morning new-ticket check is paused, so it won’t run until you resume it.')
    expect(undoneWords({ ...undone, schedule: null })).toBe('Undone, as version 3. Morning new-ticket check has no schedule now.')
  })

  it('tells the undo route’s two refusals apart', () => {
    const later = new ApiError(409, { detail: 'The workflow changed again since this version, so Undo would throw that change away.' })
    const notAChange = new ApiError(409, { detail: 'Only a change of when the workflow runs can be undone.' })
    expect(undoProblem(4, 'Nudge', later, words)).toBe('Could not undo version 4. Nudge changed again since, so Undo would throw that change away.')
    expect(undoProblem(1, 'Nudge', notAChange, words)).toBe('Could not undo version 1. Only a change of when Nudge runs can be undone.')
    expect(undoProblem(2, 'Nudge', new ApiError(404, { detail: 'No such workflow' }), words)).toBe('Could not undo version 2. It was deleted.')
  })
})

describe('leftOutWords', () => {
  it('quotes each part in their words, and says nothing when nothing was left out', () => {
    expect(leftOutWords({ ...AGENTS, left_out: [] })).toBeNull()
    expect(leftOutWords({ ...AGENTS, left_out: ['Friday'] })).toBe('Left out: “Friday”. It was set up without that part.')
    expect(leftOutWords({ ...AGENTS, left_out: ['from GitLab', 'colour them by team'] })).toBe('Left out: “from GitLab” and “colour them by team”. It was set up without those parts.')
  })

  it('never says a drafted workflow lacks a part, since the drafter may have built it', () => {
    const instruction = 'Every Friday at 5pm, find old bugs in MOCK, post each one in Slack by team, and asks an Approver only above 22 records'
    expect(leftOutWords({ state: 'draft', agents: [], left_out: [], instruction })).toBeNull()
    expect(leftOutWords({ state: 'draft', agents: [], left_out: ['asks an Approver only above 22 records'], instruction })).toBe('The Planner wasn’t sure about “asks an Approver only above 22 records”. Check that the steps cover it.')
    expect(leftOutWords({ state: 'draft', agents: [], left_out: ['in Slack', 'by team'], instruction })).toBe('The Planner wasn’t sure about “in Slack” and “by team”. Check that the steps cover them.')
  })

  it('still names the part once deployed, as a fact rather than a check, since nobody may have seen the steps, and keeps what a card was set up without', () => {
    const drafted = { agents: [], left_out: ['Z1 check'], instruction: 'Z1 check: every Monday at 9:00, tell me when langchain-ai/langgraph has a new release' }
    for (const state of ['on', 'paused', 'changed_outside'] as const) expect(leftOutWords({ ...drafted, state }), state).toBe('The Planner wasn’t sure about “Z1 check”, so the steps may not cover it.')
    expect(leftOutWords({ ...drafted, state: 'on', left_out: ['in Slack', 'by team'] })).toBe('The Planner wasn’t sure about “in Slack” and “by team”, so the steps may not cover them.')
    expect(leftOutWords({ ...drafted, state: 'on', left_out: [drafted.instruction] })).toBe('The Planner wasn’t sure about the request, so the steps may not cover all of it.')
    expect(leftOutWords({ ...drafted, state: 'draft' })).toBe('The Planner wasn’t sure about “Z1 check”. Check that the steps cover it.')
    expect(leftOutWords({ ...AGENTS, state: 'on', left_out: ['Friday'] })).toBe('Left out: “Friday”. It was set up without that part.')
  })

  it('names the request once when the Planner crossed every part of it', () => {
    const parts = ['Every Monday check langchain-ai/langgraph for a new release', 'post each release in Slack', 'ask an Approver only above 22 records']
    const instruction = `${parts[0] ?? ''}, ${parts[1] ?? ''}, and ${parts[2] ?? ''}.`
    const whole = 'The Planner wasn’t sure about the request. Check that the steps cover it.'
    expect(leftOutWords({ state: 'draft', agents: [], left_out: parts, instruction })).toBe(whole)
    expect(leftOutWords({ state: 'draft', agents: [], left_out: [instruction], instruction })).toBe(whole)
    expect(leftOutWords({ state: 'draft', agents: [], left_out: parts.slice(1), instruction })).toContain('“post each release in Slack” and “ask an Approver only above 22 records”')
  })
})

describe('the sentence on the workflow page', () => {
  const every = { day: 'every_day', at: '08:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null } as const
  const scheduledAt = (schedule: UseCaseView['schedule']) => ({ ...AGENTS, schedule })

  it('says when it runs, what it checks, and that a ticket is made only after a yes', () => {
    expect(sentenceOf(scheduledAt(every))).toBe('Every day at 8:00, check langchain-ai/langgraph on GitHub for a new release. If there is one, create an upgrade ticket in Jira project MOCK, after approval.')
  })

  it('names a zone that is not Singapore, and a weekday', () => {
    expect(sentenceOf(scheduledAt({ ...every, day: 'monday', time_zone: 'Europe/London' })).startsWith('Every Monday at 8:00 London time, check')).toBe(true)
  })

  it('says it runs when an Operator presses Run now while it has no schedule, and never guesses a time', () => {
    expect(sentenceOf(AGENTS)).toBe('Check langchain-ai/langgraph on GitHub for a new release when an Operator presses Run now. If there is one, create an upgrade ticket in Jira project MOCK, after approval.')
  })

  it('leaves after approval out when no Ask an Approver step stands before its ticket', () => {
    const noGate = { ...scheduledAt(every), plan: AGENTS.plan.filter((block) => block.kind !== 'approval') }
    expect(sentenceOf(noGate)).toBe('Every day at 8:00, check langchain-ai/langgraph on GitHub for a new release. If there is one, create an upgrade ticket in Jira project MOCK.')
  })

  it('says it tells you here when the workflow writes nothing', () => {
    const readOnly = { ...scheduledAt(every), plan: AGENTS.plan.filter((block) => block.kind !== 'write_action') }
    expect(sentenceOf(readOnly)).toBe('Every day at 8:00, check langchain-ai/langgraph on GitHub for a new release. If there is one, tell me here.')
  })

  it('says the Software watchlist as the sketch does, with the Jira project its tickets go to', () => {
    expect(sentenceOf(WATCHLIST)).toBe('Every Monday at 9:00, check each software on the list for a new release. If there is one, create an upgrade ticket in Jira project MOCK, after approval.')
    expect(sentenceOf({ ...WATCHLIST, schedule: null })).toBe('Check each software on the list for a new release when an Operator presses Run now. If there is one, create an upgrade ticket in Jira project MOCK, after approval.')
  })

  it('falls back to what the Operator wrote when the workflow is not a release check, labelled as what they first asked', () => {
    const other = { ...AGENTS, agents: [{ card_id: 'crd_other', card_version: 1, name: 'Other', values: {} }] }
    const asked = `First asked: “${AGENTS.instruction}”`
    expect(sentenceOf(other)).toBe(asked)
    expect(sentenceOf({ ...AGENTS, agents: [{ ...AGENTS.agents[0]!, values: {} }] })).toBe(asked)
  })

  it('says a workflow built in the sandbox editor was built there by a person, never that anyone first asked (walk 7, S3-11)', () => {
    const built = { ...AGENTS, agents: [], instruction: 'Built in the sandbox.', made_words: 'Built in the sandbox editor by a person.' }
    expect(sentenceOf(built)).toBe('Built in the sandbox editor by a person.')
  })

  it('says who made it in the platform’s words, the ones its note in n8n says it with (walk 10, minor 5)', () => {
    const built = { ...AGENTS, agents: [], instruction: 'Built in the sandbox.', made_words: 'Made by the note’s own words.' }
    expect(sentenceOf(built)).toBe('Made by the note’s own words.')
  })

  it('leads with what its version in use does, in the words its drafted card said it with, quoting what came from the workflow', () => {
    const inShort = [
      { text: 'Every Monday at 9:00, it reads GitHub ', quoted: false },
      { text: 'langchain-ai/langgraph', quoted: true },
      { text: '. It posts in the team’s Teams channel. It changes nothing.', quoted: false },
    ]
    const drafted = { ...AGENTS, agents: [], instruction: 'Z1 check: every Monday at 9:00, tell me', in_short: inShort }
    expect(sentenceOf(drafted)).toBe('Every Monday at 9:00, it reads GitHub “langchain-ai/langgraph”. It posts in the team’s Teams channel. It changes nothing.')
    expect(sentenceOf({ ...drafted, in_short: [] })).toBe('First asked: “Z1 check: every Monday at 9:00, tell me”')
    expect(sentenceOf({ ...AGENTS, in_short: inShort }), 'a release check keeps its own sentence').toMatch(/^Check langchain-ai\/langgraph on GitHub/)
  })

  it('never says a time the workflow no longer runs at as if it were now (walkthrough 2, E-09)', () => {
    const drafted = { ...AGENTS, agents: [], instruction: 'Every Monday at 9am, read the latest releases of langchain-ai/langgraph and post them in Teams' }
    expect(sentenceOf(drafted)).toBe('First asked: “Every Monday at 9am, read the latest releases of langchain-ai/langgraph and post them in Teams”')
  })
})

describe('a workflow changed outside the platform (ADR 0058, decision 5)', () => {
  const DRIFTED = { ...AGENTS, ...(changedOutside as UseCaseView), template: AGENTS.template, agents: AGENTS.agents }
  const OPERATOR: Viewer = { id: 'alice', operator: true, approver: true }
  const APPROVER: Viewer = { id: 'bob', operator: false, approver: true }
  const facts = { now: new Date('2026-12-03T09:00:00+08:00'), nameOf: (id: string) => id }

  it('reads Paused in the bad tone, since the platform turned it off, and its list row and page say why', () => {
    expect(statusOf(DRIFTED)).toEqual({ state: 'paused', label: 'Paused', tone: 'bad' })
    expect(statusPill(DRIFTED)).toEqual({ label: 'Paused', tone: 'bad' })
    expect(statusPill({ ...DRIFTED, state: 'paused' })).toEqual({ label: 'Paused', tone: 'off' })
    expect(lifeWords('changed_outside')).toBe('turned off')
    expect(nextRunOf(DRIFTED)).toBeNull()
    expect(nextRunWords(DRIFTED, facts.now)).toBe('Not running')
  })

  it('offers no Run now, Pause or Resume, only Delete', () => {
    expect(controlsOf(DRIFTED, OPERATOR)).toEqual(['delete'])
  })

  it('says what changed, with Put back the approved version as the Operator’s way back and the sandbox as the other', () => {
    const banner = bannerOf({ useCase: DRIFTED, viewer: OPERATOR, ...facts, sandbox: true })
    expect(banner).toEqual({
      tone: 'bad',
      text: `${CHANGED_OUTSIDE} In n8n: Now runs every day at 7:30. Deleted “Ask an Approver”. ${PUT_BACK_OR_SANDBOX}`,
      action: { kind: 'putback', of: 'approved' },
    })
  })

  it('says the deployed version, in each of its words, for a version deployed while approval was off', () => {
    const off = { ...DRIFTED, deployed_without_approver: true }
    const outside = `${CHANGED_OUTSIDE} In n8n: Now runs every day at 7:30. Deleted “Ask an Approver”.`
    expect(bannerOf({ useCase: off, viewer: OPERATOR, ...facts, sandbox: true })).toEqual({
      tone: 'bad',
      text: `${outside} Put back the deployed version, or change it through a sandbox copy.`,
      action: { kind: 'putback', of: 'deployed' },
    })
    expect(bannerOf({ useCase: off, viewer: OPERATOR, ...facts, sandbox: false }).text.endsWith('Put back the deployed version to undo the change.')).toBe(true)
    expect(bannerOf({ useCase: off, viewer: APPROVER, ...facts, sandbox: true }).text.endsWith('An Operator can put back the deployed version.')).toBe(true)
    expect(bannerOf({ useCase: { ...DRIFTED, deployed_without_approver: false }, viewer: OPERATOR, ...facts, sandbox: true }).action).toEqual({ kind: 'putback', of: 'approved' })
  })

  it('offers Put back where there is no sandbox, and never claims one', () => {
    const banner = bannerOf({ useCase: DRIFTED, viewer: OPERATOR, ...facts, sandbox: false })
    expect(banner.text.endsWith(PUT_BACK_TO_UNDO)).toBe(true)
    expect(banner.text).not.toContain('sandbox')
    expect(banner.action).toEqual({ kind: 'putback', of: 'approved' })
  })

  it('tells an Approver who can put it back, with no button they couldn’t press', () => {
    for (const sandbox of [true, false]) {
      const banner = bannerOf({ useCase: DRIFTED, viewer: APPROVER, ...facts, sandbox })
      expect(banner.text.endsWith(AN_OPERATOR_PUTS_IT_BACK)).toBe(true)
      expect(banner.action).toBeNull()
    }
  })

  it('says after Put back which version runs, and that a pause an Operator made stays', () => {
    expect(putBackWords({ version: 4, state: 'on' })).toBe('Version 4 is back as approved. It’s on again.')
    expect(putBackWords({ version: 4, state: 'paused' })).toBe('Version 4 is back as approved. It stays paused.')
    expect(putBackWords({ version: 4, state: 'on' }, 'deployed')).toBe('Version 4 is back as deployed. It’s on again.')
    expect(putBackWords({ version: 4, state: 'paused' }, 'deployed')).toBe('Version 4 is back as deployed. It stays paused.')
  })
})

describe('whether a sandbox n8n is linked, as the platform says it', () => {
  it('is the platform’s own answer, not a guess from what this person may do', () => {
    const cantChange: WorkflowChangeOut = { ...(workflowChange as WorkflowChangeOut), can_change: false, why_not: 'Only an Operator changes a workflow.', change: null }
    expect(sandboxOf({ data: cantChange, isError: false })).toEqual({ kind: 'offered', offer: cantChange })
    const none = noSandbox as WorkflowChangeOut
    expect(sandboxOf({ data: { ...none, change: null }, isError: false })).toEqual({ kind: 'none' })
    expect(sandboxOf({ data: undefined, isError: false })).toEqual({ kind: 'loading' })
  })
})

describe('a workflow the sweep turned off because a system it uses moved (DG15b)', () => {
  const MOVED = { ...AGENTS, state: 'changed_outside', changed_outside: ['Jira’s address or account changed.'] } as UseCaseView
  const OPERATOR: Viewer = { id: 'alice', operator: true, approver: true }
  const APPROVER: Viewer = { id: 'bob', operator: false, approver: true }
  const base = (viewer: Viewer) => bannerOf({ useCase: MOVED, viewer, now: new Date('2026-12-04T09:00:00+08:00'), nameOf: (id) => id })
  const of = (fixture: unknown, viewer: Viewer) => movedBanner(base(viewer), fixture as DeployAgainView, MOVED.changed_outside ?? [], viewer)
  const LINE = 'Jira: https://acme.atlassian.net as ops@acme.test, now https://acme-new.atlassian.net as ops@acme.test'
  const SAY = 'Jira’s address or account changed. Deploy to live again to turn it back on.'

  it('says what moved on one line for each system, and leads an Operator with Deploy to live again, never Put back', () => {
    expect(of(againReady, OPERATOR)).toEqual({ tone: 'bad', text: SAY, action: { kind: 'deployagain' }, moved: [LINE], notes: [], link: null })
  })

  it('says a sign-in can do less, for a system that is still where it was', () => {
    const less = { ...(againReady as DeployAgainView), moved: againReady.moved.map((one) => ({ ...one, system: 'Confluence', less_access: true })) }
    expect(of(less, OPERATOR)).toMatchObject({ moved: ['Confluence: its sign-in can do less now than this workflow needs'] })
  })

  it('says a system’s key was removed, and where it is now once it has one again', () => {
    const removed = (address: string | null, account: string | null) => ({ ...(againReady as DeployAgainView), moved: againReady.moved.map((one) => ({ ...one, key_removed: true, address, account })) })
    expect(of(removed(null, null), OPERATOR)).toMatchObject({ moved: ['Jira: its key was removed'] })
    expect(of(removed('https://acme.atlassian.net', 'ops@acme.test'), OPERATOR)).toMatchObject({ moved: ['Jira: its key was removed. It is https://acme.atlassian.net as ops@acme.test now'] })
  })

  it('draws no button for an Approver who is not an Operator, and still lists what moved', () => {
    expect(of(againReady, APPROVER)).toEqual({ tone: 'bad', text: SAY, action: null, moved: [LINE], notes: [], link: null })
  })

  it('says why, in the button’s place, while it waits for an Approver, and links to the approval', () => {
    const banner = of(againWaiting, OPERATOR)
    expect(banner.action).toBeNull()
    expect(banner.notes).toEqual([{ tone: 'said', words: 'Waiting for an Approver. You can’t approve your own deploy.' }])
    expect(banner.link).toBe('/deploy-approvals/apr_01JPLANNERRELEASE')
  })

  it('tells an Approver who is not an Operator that it waits for their approval', () => {
    expect(of(againWaiting, APPROVER).notes).toEqual([{ tone: 'said', words: 'Alice asked to deploy it to live again. It waits for your approval.' }])
  })

  it('never says the earlier deploy’s “so it’s on” while the workflow is turned off', () => {
    const earlier = { ...(againReady as DeployAgainView), deploy: { ...(againOn as DeployAgainView).deploy } }
    const banner = of(earlier, OPERATOR)
    expect(banner.tone).toBe('bad')
    expect(banner.text).toBe(SAY)
    expect(banner.moved).toEqual([LINE])
    expect(banner.action).toEqual({ kind: 'deployagain' })
    expect(JSON.stringify(banner)).not.toMatch(/so it’s on|deployed to live\./)
    expect(banner.notes).toEqual([])
  })

  it('says it is being deployed, with no button', () => {
    const banner = of(againDeploying, OPERATOR)
    expect(banner.action).toBeNull()
    expect(banner.notes).toEqual([{ tone: 'said', words: 'It’s being deployed to live now.' }])
  })

  it('says why a test run that failed left it off, and offers the button again', () => {
    const banner = of(againTestFailed, OPERATOR)
    expect(banner.action).toEqual({ kind: 'deployagain' })
    expect(banner.notes).toEqual([{ tone: 'said', words: 'The check stopped, so it never went live. The workflow stays as it was.' }])
  })

  it('says the press goes live with no Approver while approval is off, to an Operator only', () => {
    expect(of(againApprovalOff, OPERATOR).notes).toEqual([{ tone: 'note', words: 'Approval is off, so it goes live as soon as you deploy it.' }])
    expect(of(againApprovalOff, APPROVER).notes).toEqual([])
  })

  it('gives one next step, a change through a sandbox copy, when n8n holds another version too, and no button', () => {
    const SANDBOX = 'Jira’s address or account changed. n8n holds another version of it now, so it can’t go live again as it was. Change it with Open in n8n, then deploy the change to live.'
    expect(of(againChangedInN8n, OPERATOR)).toEqual({ tone: 'bad', text: SANDBOX, action: null, moved: [LINE], notes: [], link: null })
    expect(of(againChangedInN8n, APPROVER).text).toBe(SANDBOX)
  })

  it('names the way back that works, with no earlier press’s ending, once a check refuses Deploy to live again (walk 7, minor 2)', () => {
    const banner = of(againRefused, OPERATOR)
    expect(banner).toEqual({ tone: 'bad', text: `Jira’s address or account changed. ${REFUSED}`, action: null, moved: [LINE], notes: [], link: null })
    expect(JSON.stringify(banner)).not.toMatch(/Deploy to live again|Declined/)
    expect(of(againRefused, APPROVER).text).toBe(banner.text)
  })

  it('leaves a change made in n8n as it is, with Put back, when no system moved', () => {
    expect(of(againNothingMoved, OPERATOR)).toEqual(base(OPERATOR))
  })

  it('is on hold, with no button at all, until the platform has answered', () => {
    expect(movedBanner(base(OPERATOR), null, MOVED.changed_outside ?? [], OPERATOR).action).toBeNull()
  })
})

describe('Home’s button for a workflow turned off because a system it uses moved', () => {
  it('names a change through a sandbox copy once the platform says that is the one way back (W9a’s M2 follow-up)', () => {
    expect(movedPress(againRefused)).toBe('Change it through a sandbox copy')
    expect(movedPress(againChangedInN8n as DeployAgainView)).toBe('Change it through a sandbox copy')
  })

  it('is Turn it back on while Deploy to live again may be pressed or goes, for a reason a change doesn’t clear, and until the platform has answered', () => {
    for (const view of [againReady, againTestFailed, againWaiting, againDeploying]) expect(movedPress(view as DeployAgainView)).toBe('Turn it back on')
    const broken = { ...(againReady as DeployAgainView), can_deploy: false, why_not_deploy: 'Jira isn’t working, so the workflow can’t reach it.' }
    expect(movedPress(broken)).toBe('Turn it back on')
    expect(movedPress(null)).toBe('Turn it back on')
    expect(movedPress(undefined)).toBe('Turn it back on')
  })
})

describe('the one next step for a workflow turned off because a system it uses moved', () => {
  it('is Deploy to live again while it may be pressed, or while one is on its way', () => {
    for (const view of [againReady, againTestFailed, againWaiting, againDeploying]) expect(movedStep(view as DeployAgainView)).toBe('Deploy to live again to turn it back on.')
  })

  it('is the platform’s reason it can’t be pressed, which names what works instead', () => {
    expect(movedStep(againRefused)).toBe(REFUSED)
    expect(movedStep(againChangedInN8n as DeployAgainView)).toBe('n8n holds another version of it now, so it can’t go live again as it was. Change it with Open in n8n, then deploy the change to live.')
  })

  it('is none until the platform has answered', () => {
    expect(movedStep(null)).toBeNull()
    expect(movedStep(undefined)).toBeNull()
  })

  it('follows what moved in the chat’s answer with the step the platform’s answer gives', () => {
    const moved: Pick<UseCaseView, 'turned_off' | 'changed_outside'> = { turned_off: 'system_moved', changed_outside: ['Jira’s address or account changed.'] }
    expect(turnedOffWhy(moved, true, REFUSED)).toBe(`Jira’s address or account changed. ${REFUSED}`)
    expect(turnedOffWhy(moved, true, movedStep(againReady as DeployAgainView))).toBe('Jira’s address or account changed. Deploy to live again to turn it back on.')
    expect(turnedOffWhy(moved, true, null)).toBe('Jira’s address or account changed.')
  })
})

describe('keys renewed after the version in use was deployed', () => {
  it('says a Tell’s renewal once, as the Teams address’s (ADR 0063, section 5)', () => {
    const at = '2026-12-06T02:02:00Z'
    const lines = keysRenewed(
      {
        keys_renewed: [
          { system: 'Teams', by: 'Carol', at },
          { system: 'Teams and email', by: 'Carol', at },
          { system: 'Jira', by: 'Alice', at },
        ],
      },
      new Date('2026-12-06T03:00:00Z'),
    )
    expect(lines.map((line) => line.words)).toEqual(['Teams address renewed by Carol, today 10:02.', 'Key renewed by Alice, today 10:02.'])
  })
})

describe('a repository that moved since the workflow was approved (ADR 0065)', () => {
  it('says where it went and that the workflow still reads it', () => {
    expect(repositoriesMoved({ repositories_moved: ['facebook/react moved to react/react.'] })).toEqual(['facebook/react moved to react/react. It still reads the same repository.'])
    expect(repositoriesMoved({ repositories_moved: [] })).toEqual([])
  })
})

describe('the one button of a workflow page (ADR 0066, point 4)', () => {
  const live = { tone: 'ok', text: 'Live. Next run Mon 9 Nov, 9:00.', action: null } as const
  const stopped = { tone: 'bad', text: 'Stopped today at 8:00.', action: { kind: 'open', runId: 'run_1' } } as const
  const page = (banner: Parameters<typeof pageOf>[0]['banner'], over: Partial<Parameters<typeof pageOf>[0]> = {}) => pageOf({ banner, viewer: ALICE, state: 'on', mayChange: true, changeWaits: null, ...over })

  it('gives Live with a fine last run Change, and Live with a stopped one Open the run', () => {
    expect(page(live).button).toEqual({ kind: 'change' })
    expect(page(stopped).button).toEqual({ kind: 'open', runId: 'run_1' })
  })

  it('gives Paused by an Operator Resume, and Paused by the platform Put back or Deploy to live again', () => {
    expect(page({ tone: 'off', text: 'Paused.', action: { kind: 'resume' } }, { state: 'paused' }).button).toEqual({ kind: 'resume' })
    expect(page({ tone: 'bad', text: 'Changed outside.', action: { kind: 'putback', of: 'approved' } }, { state: 'changed_outside' }).button).toEqual({ kind: 'putback', of: 'approved' })
    expect(page({ tone: 'bad', text: 'A system moved.', action: { kind: 'deployagain' } }, { state: 'changed_outside' }).button).toEqual({ kind: 'deployagain' })
  })

  it('gives no button to an Approver who is not an Operator on a calm page, and none where the platform deleted the workflow in n8n', () => {
    expect(page(live, { viewer: BOB, mayChange: false }).button).toBeNull()
    expect(page({ tone: 'off', text: 'Deleted in n8n.', action: null }).button).toBeNull()
  })

  it('leaves the box out only for a calm banner that nothing overrides', () => {
    const calm = { tone: 'ok', text: 'Live. Next run Mon 9 Nov, 9:00.', action: null, calm: true } as const
    expect(page(calm).calm).toBe(true)
    expect(page(live).calm, 'a banner not made calm keeps its box').toBe(false)
    expect(page(calm, { changeWaits: '/deploy-approvals/apr_1' }).calm).toBe(false)
    expect(page({ tone: 'bad', text: 'Stopped Mon.', action: { kind: 'open', runId: 'run_1' } }).calm).toBe(false)
  })

  it('keeps a live workflow with a change waiting Live, says so, and gives Review to an Approver and nothing to its author', () => {
    const waits = { changeWaits: '/deploy-approvals/apr_1' }
    expect(page(live, waits)).toEqual({ line: 'A change waits for approval.', tone: 'wait', button: null, calm: false })
    expect(page(live, { ...waits, viewer: BOB, mayChange: false }).button).toEqual({ kind: 'review', to: '/deploy-approvals/apr_1' })
    expect(page(stopped, { ...waits, viewer: BOB }).line, 'a stopped run still waits for an Approver’s Review').toBe('A change waits for approval.')
  })

  it('leaves a paused or platform-paused workflow’s own sentence when a change waits', () => {
    expect(page({ tone: 'off', text: 'Paused.', action: { kind: 'resume' } }, { state: 'paused', changeWaits: '/deploy-approvals/apr_1' }).line).toBe('Paused.')
  })
})

describe('the More menu of a workflow page', () => {
  const facts = { controls: ['run', 'pause', 'delete'] as const, nothingToRun: false, changeIsButton: false, mayChange: true, mayRollBack: true, canWithdraw: true, canOpenN8n: true }

  it('holds each item the platform does for this person, in the sketch’s order with Delete last', () => {
    expect(moreOf(facts)).toEqual(['run', 'pause', 'change', 'roll', 'withdraw', 'n8n', 'delete'])
  })

  it('leaves Change out where it is the button, and everything the person may not do', () => {
    expect(moreOf({ ...facts, changeIsButton: true, mayRollBack: false, canWithdraw: false, canOpenN8n: false })).toEqual(['run', 'pause', 'delete'])
    expect(moreOf({ ...facts, controls: [], mayChange: false, mayRollBack: false, canWithdraw: false, canOpenN8n: false })).toEqual([])
  })

  it('leaves Run now out for a watchlist with nothing to check, and Pause out for a paused workflow', () => {
    expect(moreOf({ ...facts, nothingToRun: true })).not.toContain('run')
    expect(moreOf({ ...facts, controls: ['resume', 'delete'] })).toEqual(['change', 'roll', 'withdraw', 'n8n', 'delete'])
  })
})

describe('the page of a live workflow whose write no longer fits (ADR 0067)', () => {
  const live = { tone: 'ok', text: 'Live. Next run Mon 9 Nov, 9:00.', action: null } as const
  const check: LiveCheckView = { words: 'Jira project SUP now needs Component on new tickets.', fields: ['Component'], fix_by: 'jira_admin', first_seen_at: '2026-12-14T01:00:00Z', confirmed_at: '2026-12-14T01:05:00Z', checked_at: '2026-12-14T01:05:00Z', stopped_run_id: null }
  const page = (liveCheck: LiveCheckView, mayOpenN8n = false, state: 'on' | 'paused' = 'on') =>
    pageOf({ banner: live, viewer: ALICE, state, mayChange: true, changeWaits: null, liveCheck, mayOpenN8n })

  it('says what no longer fits and who can fix our block, with no button', () => {
    expect(page(check)).toEqual({ line: 'Jira project SUP now needs Component on new tickets. A Jira admin can give Component a default or take it off the create screen.', tone: 'wait', button: null, calm: false })
    expect(page({ ...check, fields: [], fix_by: 'platform_team' }).line).toBe('Jira project SUP now needs Component on new tickets. The platform team can fix it.')
  })

  it('gives n8n’s block Open in n8n where the copy opens, and else no button and who can help', () => {
    const n8n: LiveCheckView = { ...check, fix_by: 'n8n_copy' }
    expect(page(n8n, true)).toEqual({ line: 'Jira project SUP now needs Component on new tickets.', tone: 'wait', button: { kind: 'n8n' }, calm: false })
    expect(page(n8n)).toEqual({ line: 'Jira project SUP now needs Component on new tickets. Someone with n8n access can change the step.', tone: 'wait', button: null, calm: false })
  })

  it('starts with the stop when the check stopped a run, then what no longer fits and who can fix it', () => {
    const stopped = page({ ...check, stopped_run_id: 'run_1' })
    expect(stopped.line).toBe('Last run stopped before anything ran. Jira project SUP now needs Component on new tickets. A Jira admin can give Component a default or take it off the create screen.')
    expect(page({ ...check, fix_by: 'n8n_copy', stopped_run_id: 'run_1' }, true).line).toBe('Last run stopped before anything ran. Jira project SUP now needs Component on new tickets.')
  })

  it('is red when the check stopped a run, and says nothing while the workflow is paused', () => {
    expect(page({ ...check, stopped_run_id: 'run_1' }).tone).toBe('bad')
    expect(page(check, false, 'paused').line).toBe(live.text)
  })
})

describe('missedRunsWords', () => {
  const missed = (count: number, first: string, last: string) => ({ ...AGENTS, schedule: { day: 'every_day', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null }, missed_runs: { count, first_at: first, last_at: last } }) as UseCaseView

  it('names each time its schedule started no run, and what may have caused it, with no guess past that', () => {
    expect(missedRunsWords(missed(1, '2026-12-17T01:00:41Z', '2026-12-17T01:00:41Z'))).toBe('Didn’t run Thu 17 Dec, 9:00. n8n may have been down.')
    expect(missedRunsWords(missed(2, '2026-12-17T01:00:41Z', '2026-12-18T01:00:41Z'))).toBe('Didn’t run Thu 17 Dec, 9:00 or Fri 18 Dec, 9:00. n8n may have been down.')
    expect(missedRunsWords(missed(5, '2026-12-14T01:00:41Z', '2026-12-18T01:00:41Z'))).toBe('Didn’t run 5 times, from Mon 14 Dec, 9:00 to Fri 18 Dec, 9:00. n8n may have been down.')
  })

  it('says nothing when it missed nothing, and the list says it in short', () => {
    expect(missedRunsWords({ ...AGENTS, missed_runs: null })).toBeNull()
    expect(missedRunsWords(AGENTS)).toBeNull()
    expect(missedRunsShort(missed(1, '2026-12-17T01:00:41Z', '2026-12-17T01:00:41Z'))).toBe('Missed 1 run')
    expect(missedRunsShort(missed(2, '2026-12-17T01:00:41Z', '2026-12-18T01:00:41Z'))).toBe('Missed 2 runs')
    expect(missedRunsShort(AGENTS)).toBeNull()
  })

  it('says the times on the schedule’s own clock, naming a zone that is not the team’s', () => {
    const london = { ...missed(1, '2026-12-17T09:00:41Z', '2026-12-17T09:00:41Z'), schedule: { day: 'every_day', at: '09:00', time_zone: 'Europe/London', owner_name: 'Alice', held: null } } as UseCaseView
    expect(missedRunsWords(london)).toBe('Didn’t run Thu 17 Dec, 9:00 London time. n8n may have been down.')
  })
})
