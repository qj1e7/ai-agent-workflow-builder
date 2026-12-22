import { ApiError } from '../../api/client'
import { againMoving } from '../../api/draftedQueries'
import { lowerStart } from '../../api/labels'
import { pressOnce, type Latch, type Outcome } from '../../api/latch'
import type { Day, DeployAgainView, RenamingView, LiveCheckView, Me, PersonOut, RunView, UseCaseView, VersionSchedule, VersionView, WorkflowScheduleSave } from '../../api/types'
import { agentIdentity } from '../../ui/agents'
import { andList, declinedOfSteps, declinedRecord, runPill, scheduleShort, stageWords, type NameOf, type NextRun, type StageFacts } from '../run/words'
import { orList } from '../run/approvalWords'
import { faceId } from '../agents/agents'
import { renewedWords } from '../settings/systems'
import { heldWords, repeatWords, upgradeTicketWords } from '../software/software'
import { againLines, curly, LIVE_UNASKED, movedLine, type DeployLine } from '../drafted/drafted'
import { DELETED_IN_N8N, madeWords, needsFix, needsFixBanner, UNKNOWN_PUBLISHER } from './n8nChange'
import { livePageLine, opensInN8n } from '../liveCheckWords'
import { STATE_LABEL, type WorkflowState } from './stateWords'
import { dateAndClock, lineWhen, nextRunAt, runWhen, scheduleZoneName, teamZone, timesZone, zoneWords } from './times'

export type Tone = 'ok' | 'wait' | 'bad' | 'new'

/**
 * Each key renewed after the version in use was deployed, in the deploy card's words. It is said quietly, never as a warning: a renewal
 * pauses nothing. A Tell's places share one Teams address, so its renewal is said once.
 */
/** A live workflow still reads the repository that was approved, by GitHub's id, after it moved (ADR 0065). */
export const STILL_READS = 'It still reads the same repository.'

type Moves = readonly { readonly repository: string; readonly moved_to: string }[]

/** The one press for a repository that moved: Use react/react, or Use the new names when several moved (ADR 0065, amended 18 Dec 2026). */
export const newNamesLabel = (moves: Moves): string => {
  const [only, ...more] = moves
  return only !== undefined && more.length === 0 ? `Use ${only.moved_to}` : 'Use the new names'
}

/** What that press makes. */
export const newNamesOffer = (moves: Moves): string => `${newNamesLabel(moves)} makes a new version for Deploy to live.`

const RENAMING_STAGE: Record<RenamingView['stage'], string> = { to_deploy: 'waits for Deploy to live', waiting: 'waits for an Approver', deploying: 'is being deployed to live' }

/** Where the version Use react/react made stands, in that change's own names, or that a repository moved again since, so it can't go live. */
export function renamingWords(renaming: RenamingView): string {
  const [first] = renaming.renames
  if (renaming.moved_again) return `${first?.repository ?? 'A repository'} moved again since this change was made, so it can’t go live. Discard it, then use the new name.`
  return `A new version that reads ${andList(renaming.renames.map((move) => move.moved_to))} ${RENAMING_STAGE[renaming.stage]}.`
}

/** Each GitHub repository the version in use reads that moved since it was approved. */
export const repositoriesMoved = (useCase: Pick<UseCaseView, 'repositories_moved'>): readonly string[] => (useCase.repositories_moved ?? []).map((moved) => `${moved} ${STILL_READS}`)

export function keysRenewed(useCase: Pick<UseCaseView, 'keys_renewed'>, now: Date): readonly { readonly system: string; readonly words: string }[] {
  const lines = (useCase.keys_renewed ?? []).map((key) => ({ system: key.system, words: renewedWords(key.by, key.at, now, key.system) }))
  return lines.filter((line, index) => lines.findIndex((other) => other.words === line.words) === index)
}

/** How much of a request its crossed parts hold when they are all of it. The rest is the words that join them, such as "and". */
const MOST_OF_IT = 0.9

/**
 * What a workflow was set up without, in their words (plan 4.6). Text for people to read: nothing runs from it. Null when nothing was
 * left out. A drafted workflow has no agents: the Planner crossed its parts before the drafter read the whole request, so the steps
 * may cover them, as a number on its Ask an Approver step does. While it is a draft, the line asks to check. Once deployed it still names
 * them (principle 4), as a fact, since nobody may have checked: under Ask by risk or Off no Approver saw the steps. Parts that make up
 * the whole request aren't listed, since the page shows the request beside the line.
 */
export function leftOutWords({ left_out: leftOut, agents, instruction, state }: Pick<UseCaseView, 'left_out' | 'agents' | 'instruction' | 'state'>): string | null {
  if (leftOut.length === 0) return null
  const one = leftOut.length === 1
  if (agents.length > 0) return `Left out: ${andList(leftOut.map((words) => `“${words}”`))}. It was set up without ${one ? 'that part' : 'those parts'}.`
  const whole = instruction !== '' && leftOut.join(' ').length >= instruction.length * MOST_OF_IT
  const parts = whole ? 'the request' : andList(leftOut.map((words) => `“${words}”`))
  if (state === 'draft') return `The Planner wasn’t sure about ${parts}. Check that the steps cover ${one || whole ? 'it' : 'them'}.`
  return `The Planner wasn’t sure about ${parts}, so the steps may not cover ${whole ? 'all of it' : one ? 'it' : 'them'}.`
}

export interface Viewer {
  readonly id: string
  readonly operator: boolean
  readonly approver: boolean
}

/** The Planner's sentence words for a workflow's state, Live for a workflow that is on (ADR 0066). Not a state label: the pills read `STATE_LABEL`. */
const LIFE_WORDS: Readonly<Record<UseCaseView['state'], string>> = { on: 'live', paused: 'paused', draft: 'draft', changed_outside: 'turned off' }

/** Starts no run: paused by a person, or turned off because it was changed outside the platform. */
export const isOff = (state: UseCaseView['state']): boolean => state === 'paused' || state === 'changed_outside'

export function lifeWords(state: UseCaseView['state']): string {
  return LIFE_WORDS[state]
}

const IN_PROGRESS: ReadonlySet<RunView['state']> = new Set(['pending', 'working', 'proposed', 'acting'])

type RunState = RunView['state']

/** A workflow's newest run, as `GET /api/v1/use-cases` gives it. */
export type LastRun = NonNullable<UseCaseView['last_run']>

/** The runs a row calls Running. Anything counting running workflows asks this, so a count never outruns the rows. */
export const isRunning = (run: { readonly state: RunState } | null): boolean => run !== null && IN_PROGRESS.has(run.state)

export interface Status {
  readonly state: WorkflowState
  readonly label: string
  readonly tone: 'ok' | 'wait' | 'bad' | 'new' | undefined
}

/**
 * The workflow's one state, in the four words ADR 0066 allows: Draft, Waiting for approval, Live or Paused. A draft whose Deploy to live
 * waits for an Approver is Waiting for approval. A live workflow reads Live whatever its last run did: a stopped run, or a run waiting at an
 * Ask an Approver step, is said on the last-run line. One the platform turned off reads Paused, in the bad tone, and its line says why.
 * `needs_you` is no state: Home's list sorts by it.
 */
export function statusOf(useCase: Pick<UseCaseView, 'state'> & Partial<Pick<UseCaseView, 'deploy_waiting'>>): Status {
  const say = (state: WorkflowState, tone: Status['tone']): Status => ({ state, label: STATE_LABEL[state], tone })
  switch (useCase.state) {
    case 'paused':
      return say('paused', undefined)
    case 'changed_outside':
      return say('paused', 'bad')
    case 'draft':
      return useCase.deploy_waiting ? say('waiting', 'wait') : say('draft', undefined)
    case 'on':
      return say('live', undefined)
  }
}

/** A newest run, as the list gives it, in the facts the stage words read. */
export function stageOfLast(last: LastRun): StageFacts {
  return {
    state: last.state,
    count: last.state === 'succeeded' ? last.written : last.proposed,
    tickets: last.tickets,
    approvedBy: last.approved_by,
    declinedBy: last.declined_by ?? null,
    whyStopped: last.stop?.what_happened ?? null,
    outcome: last.outcome ?? null,
    test: last.test,
    writes: last.proposed > 0 || last.written > 0,
  }
}

/** A full run, in the same facts, so Recent runs and the list say the same words. */
export function stageOfRun(run: RunView): StageFacts {
  const none = { count: 0, tickets: true, approvedBy: [], declinedBy: null, whyStopped: null, test: run.test } as const
  switch (run.state) {
    case 'awaiting_approval':
    case 'acting': {
      const { actions } = run.proposal
      return { ...none, state: run.state, count: actions.length, tickets: actions.every((action) => action.operation === 'create_ticket'), writes: actions.length > 0 }
    }
    case 'succeeded': {
      const tickets = run.written.every((write) => write.operation === 'create_ticket')
      return { ...none, state: run.state, outcome: run.outcome, count: run.outcome === 'written' ? run.written.length : 0, tickets, approvedBy: [...new Set(run.written.flatMap((write) => write.approved_by))] }
    }
    case 'rejected':
      return { ...none, state: run.state, declinedBy: declinedOfSteps(run.approval.steps)?.by ?? run.rejected_by }
    case 'failed':
      return { ...none, state: run.state, whyStopped: run.what_happened ?? null }
    case 'skipped':
      return { ...none, state: run.state }
    case 'expired':
    case 'lost':
      return { ...none, state: run.state }
    case 'pending':
    case 'working':
    case 'proposed':
      return { ...none, state: run.state }
  }
}

/** A row's one line has room for who declined. The side panel's Last run has room for the whole declined record (spec 10.5). */
type Room = 'line' | 'record'

function lastRunWhat(last: LastRun, nameOf: NameOf, room: Room): string {
  if (room === 'record' && last.state === 'rejected' && last.declined_by) {
    return declinedRecord({ by: last.declined_by, approvedBy: last.approved_by, reason: last.decline_reason }, nameOf)
  }
  return stageWords(stageOfLast(last), nameOf)
}

export const NO_RUNS = 'No runs yet'

/**
 * The one rule for a run's time in a list or a line: a stopped run shows when it last stopped, the time Needs you gives, and any other run
 * when it started. The Workflows row, the banner, the side panel and Recent runs all read it. The run page keeps its start in its title.
 */
const lastRunAt = (last: LastRun): string => last.stop?.at ?? last.at
export const runAt = (run: RunView): string => (run.state === 'failed' ? run.updated_at : run.started_at)

/** "today", or the day's date such as "Mon 26 Oct". */
const dayOf = (iso: string, now: Date): string => {
  const when = lineWhen(iso, now)
  return when.startsWith('Today') ? 'today' : when
}

/**
 * A workflow row's second line, as the sketch has it: "Daily 8:00 · last run today, an agent could not finish its work", or "Daily 8:00 · no runs yet".
 * The Workflows page and the chat's check card both read it, so they cannot disagree.
 */
export function rowLine(useCase: Pick<UseCaseView, 'last_run' | 'schedule'> & Partial<Pick<UseCaseView, 'move_refused'>>, now: Date, nameOf: NameOf): string {
  const schedule = useCase.schedule ? scheduleShort(useCase.schedule) : 'No schedule'
  const running = useCase.move_refused ? `${schedule}, not running` : schedule
  return `${running} · ${lastRunLine(useCase, now, nameOf)}`
}

/** The row's words for the newest run, "last run today, done" or "no runs yet", which the chat's sentence about one workflow reads too. */
export function lastRunLine({ last_run: last }: Pick<UseCaseView, 'last_run'>, now: Date, nameOf: NameOf): string {
  return last ? `last run ${dayOf(lastRunAt(last), now)}, ${lowerStart(lastRunWhat(last, nameOf, 'line'))}` : 'no runs yet'
}

/**
 * A table row's Last run in one short line: "Mon 14 Dec · changed nothing", or for a stop "Stopped Sat 12 Dec", with the long reason left
 * to the workflow's page. `stopped` marks the failing fact. Null before the first run.
 */
export function lastRunParts({ last_run: last }: Pick<UseCaseView, 'last_run'>, now: Date, nameOf: NameOf): { readonly line: string; readonly stopped: boolean } | null {
  if (!last) return null
  const when = lineWhen(lastRunAt(last), now)
  const pill = runPill(stageOfLast(last))
  if (pill.tone === 'bad') return { line: `${pill.label} ${when.replace(/^Today /, 'today ')}`, stopped: true }
  return { line: `${when} · ${lastRunWhat(last, nameOf, 'line')}`, stopped: false }
}

/** The line without its label, for the side panel's Last run, where a declined run gives its whole record. Null before the first run. */
export function lastRunWords({ last_run: last }: Pick<UseCaseView, 'last_run'>, now: Date, nameOf: NameOf, room: Room = 'record'): string | null {
  if (!last) return null
  return `${lineWhen(lastRunAt(last), now)}: ${lastRunWhat(last, nameOf, room)}`
}

export { endsWhen, firstRunWhen, formatterFactory, lineWhen, nextRunAt, runWhen, timesZone } from './times'

/** When the workflow runs next, while its schedule will start a run. Null while it is paused, held or has no schedule. */
export function nextRunOf(useCase: Pick<UseCaseView, 'state' | 'next_run_at' | 'schedule'> | undefined): NextRun | null {
  if (!useCase || isOff(useCase.state) || useCase.schedule?.held || !useCase.next_run_at) return null
  return { at: useCase.next_run_at, zone: useCase.schedule?.time_zone }
}

/** How a workflow with no schedule runs, in the words the team lead approved. */
export const RUN_NOW_ONLY = 'Runs only when you press Run now.'
export const NOT_RUNNING = 'Not running'

type ByHandFacts = Pick<UseCaseView, 'schedule'> & Partial<Pick<UseCaseView, 'state' | 'start_refused'>>

/** On with no schedule, while Run now can start it: pressing Run now is the only way it runs. Run now refuses a draft or a paused one. */
export const runsOnlyByHand = ({ state, schedule, start_refused: refused }: ByHandFacts): boolean => state === 'on' && !schedule && !refused

export function nextRunWords(useCase: Pick<UseCaseView, 'state' | 'next_run_at' | 'schedule'> & Partial<Pick<UseCaseView, 'move_refused' | 'start_refused' | 'not_deployed'>>, now: Date): string {
  if (useCase.state === 'paused') return 'Paused'
  if (useCase.state === 'changed_outside' || useCase.schedule?.held || useCase.move_refused || useCase.not_deployed) return NOT_RUNNING
  if (runsOnlyByHand(useCase)) return RUN_NOW_ONLY
  return useCase.next_run_at ? nextRunAt(useCase.next_run_at, now, useCase.schedule?.time_zone) : 'Not scheduled'
}

/** Why the schedule starts no run while its owner can no longer run it, as the Software page says it. Paused wins, so null while paused. */
export function heldNote({ state, schedule }: Pick<UseCaseView, 'state' | 'schedule'>): string | null {
  return state === 'on' && schedule ? heldWords(schedule) : null
}

export interface When {
  readonly words: string
  readonly small: string
}

export function whenWords(useCase: ByHandFacts): When {
  const { schedule, start_refused: refused } = useCase
  if (!schedule) return runsOnlyByHand(useCase) ? { words: RUN_NOW_ONLY, small: '' } : { words: 'No schedule', small: refused ?? '' }
  const words = repeatWords(schedule)
  return { words: words.charAt(0).toUpperCase() + words.slice(1), small: refused ? `${zoneWords(schedule.time_zone)} ${refused}` : zoneWords(schedule.time_zone) }
}

const newestFirst = (a: RunView, b: RunView) => b.started_at.localeCompare(a.started_at) || b.run_id.localeCompare(a.run_id)

export function runsOf(runs: readonly RunView[], useCaseId: string): RunView[] {
  return runs.filter((run) => run.use_case_id === useCaseId).sort(newestFirst)
}

/**
 * The run the Steps card draws: the newest live run of the version the page shows. A test run is of a copy that may never go live, so it
 * never colours the live version's steps, and a run of another version may have run other steps under the same names. With no version
 * given, the newest live run of any version.
 */
export function newestLiveRun(runs: readonly RunView[], version?: number): RunView | undefined {
  return runs.find((run) => !run.test && (version === undefined || run.use_case_version === version))
}

const VERSION_CHECKER_CARD = 'crd_version_checker'
const WATCHLIST_TEMPLATE = 'software_watchlist'

/** The Software watchlist is one workflow that checks a list on one schedule. Its page is the workflow page, and its schedule is saved there with the list. */
export const isWatchlist = (useCase: Pick<UseCaseView, 'template'>): boolean => useCase.template === WATCHLIST_TEMPLATE

export function workflowPath(useCase: Pick<UseCaseView, 'use_case_id'>): string {
  return `/workflows/${useCase.use_case_id}`
}

export type Control = 'run' | 'pause' | 'resume' | 'delete'

/** Resume is the page's one button where it leads. Run now, Pause and Delete sit in the More menu. */
export type Place = 'switch' | 'more'
export const PLACES_IN_PAGE_ORDER: readonly Place[] = ['switch', 'more']
const PLACE_OF: Record<Control, Place> = { run: 'more', pause: 'more', resume: 'switch', delete: 'more' }
export const placeOf = (control: Control): Place => PLACE_OF[control]

/** Only an Operator changes a schedule. The Software watchlist's is changed on the Software page, and one made in n8n is changed in n8n (ENGINE-PLAN section 12). */
export function mayChangeSchedule(useCase: Pick<UseCaseView, 'template'> & Partial<Pick<UseCaseView, 'made_in_n8n_by'>>, viewer: Viewer): boolean {
  return viewer.operator && !isWatchlist(useCase) && !useCase.made_in_n8n_by
}

export const SAVED_WHILE_OFF = 'Saved. It runs on this schedule once a change through a sandbox copy goes live.'

/** The toast after a save: when it runs next. The owner is named under When, so the toast does not repeat it. */
export function scheduleSavedWords(useCase: Pick<UseCaseView, 'state' | 'next_run_at' | 'schedule'>, now: Date): string {
  if (useCase.state === 'paused') return 'Saved. It runs on this schedule once you resume it.'
  if (useCase.state === 'changed_outside') return SAVED_WHILE_OFF
  return useCase.next_run_at ? `Saved. Next run ${nextRunAt(useCase.next_run_at, now, useCase.schedule?.time_zone)}.` : 'Saved.'
}

interface SavedAnswers {
  readonly onSuccess: (view: UseCaseView) => void
  readonly onError: (failure: unknown) => void
}

interface FormAnswers {
  readonly onSuccess: () => void
  readonly onError: (failure: unknown) => void
}

interface SaverTies {
  readonly useCaseId: string
  readonly now: Date
  readonly say: (words: string) => void
  readonly refocus: () => void
  readonly reread: (useCaseId: string) => void
  /** A teammate changed the workflow since the form was opened, so the form gives way to the workflow as it is now. */
  readonly stale: () => void
}

/**
 * What a save does with the platform's answer: close the form and say so, or show the refusal and, if the workflow changed or is gone,
 * read it again. A change since the form was opened closes it, so the workflow read again shows the new schedule in its place.
 */
export function scheduleSaver(mutate: (body: WorkflowScheduleSave, answers: SavedAnswers) => void, { useCaseId, now, say, refocus, reread, stale }: SaverTies) {
  const rereadIfOutOfDate = rereadWhenOutOfDate(useCaseId, refocus, reread)('schedule')
  return (body: WorkflowScheduleSave, form: FormAnswers): void =>
    mutate(body, {
      onSuccess: (view) => {
        form.onSuccess()
        say(scheduleSavedWords(view, now))
      },
      onError: (failure) => {
        if (changedSinceOpened(failure)) stale()
        else form.onError(failure)
        rereadIfOutOfDate(failure)
      },
    })
}

/** "every Monday at 8:00", with the zone after it when it is not the team's. */
function runsAt(schedule: VersionSchedule): string {
  const zone = scheduleZoneName(schedule.time_zone)
  return `${repeatWords(schedule)}${zone ? ` ${zone}` : ''}`
}

const RELEASE_CHECK_CARD = 'crd_version_checker'

/**
 * The workflow in one sentence, built from its schedule, the repository its Version checker reads and its write step, as the sketch says it.
 * It is built only from what the platform stored. The Software watchlist has its own sentence. Any other workflow that isn't a release check, or
 * lacks its repository, keeps the Operator's own words, labelled as what was first asked: they may name a time or a place it has changed since.
 * One a person built in the sandbox editor says who made it, in the platform's words, the ones its note in n8n says it with.
 */
export function sentenceOf(
  useCase: Pick<UseCaseView, 'schedule' | 'agents' | 'plan' | 'instruction' | 'template' | 'params'> & Partial<Pick<UseCaseView, 'made_words' | 'in_short'>>,
): string {
  if (isWatchlist(useCase)) return watchlistSentence(useCase, useCase.plan.some((block) => block.kind === 'approval'))
  const checker = useCase.agents.find((agent) => agent.card_id === RELEASE_CHECK_CARD)
  const repo = checker?.values['GitHub repository']
  if (!checker || typeof repo !== 'string' || repo.trim() === '') return useCase.made_words ?? inShortText(useCase.in_short) ?? `First asked: “${useCase.instruction}”`
  const when = useCase.schedule ? runsAt(useCase.schedule) : null
  const start = when ? `${when.charAt(0).toUpperCase()}${when.slice(1)}, check` : 'Check'
  const project = checker.values['Jira project']
  const writeAt = useCase.plan.findIndex((block) => block.kind === 'write_action')
  const asksFirst = useCase.plan.slice(0, Math.max(writeAt, 0)).some((block) => block.kind === 'approval')
  const then = writeAt < 0 ? 'tell me here' : `create ${upgradeTicketWords(project, asksFirst)}`
  return `${start} ${repo} on GitHub for a new release${when ? '' : ' when an Operator presses Run now'}. If there is one, ${then}.`
}

/** The version in use in code's own words, as its drafted card says it, with what came from the workflow in quotes. Null when the platform gave none. */
function inShortText(inShort: UseCaseView['in_short']): string | null {
  if (!inShort?.length) return null
  return inShort.map((segment) => (segment.quoted ? `“${segment.text}”` : segment.text)).join('')
}

/** The Software watchlist in one sentence, as the sketch says it, with the Jira project its upgrade tickets go to (principle 4). */
function watchlistSentence(useCase: Pick<UseCaseView, 'schedule' | 'params'>, asks: boolean): string {
  const when = useCase.schedule ? runsAt(useCase.schedule) : null
  const start = when ? `${when.charAt(0).toUpperCase()}${when.slice(1)}, check` : 'Check'
  return `${start} each software on the list for a new release${when ? '' : ' when an Operator presses Run now'}. If there is one, create ${upgradeTicketWords(useCase.params['ticket_project'], asks)}.`
}

/** What a version changed and who changed it, as the prototype's Versions list says it. */
export function versionWords(version: VersionView, nameOf: NameOf): string {
  const made = madeWords(version)
  // n8n names nobody for a save of the settings, so the line names nobody either.
  if (made !== null && version.made === 'settings_changed_in_n8n') return made
  if (made !== null) {
    const who = version.by && !version.publisher_unknown ? nameOf(version.by) : UNKNOWN_PUBLISHER
    return `${made}${/[.!?]$/.test(made) ? '' : '.'} ${who.charAt(0).toUpperCase()}${who.slice(1)}.`
  }
  const change = version.change?.schedule
  if (!change || !version.by) return version.version === 1 ? FIRST_VERSION : 'A change to what it checks.'
  const who = nameOf(version.by)
  if (version.undid !== null) return `${who} undid version ${version.undid}, so ${change.after ? `it runs ${runsAt(change.after)}` : 'it has no schedule'} again.`
  if (!change.before) return `${who} set it to run ${change.after ? runsAt(change.after) : 'with no schedule'}.`
  return `${who} changed when it runs from ${runsAt(change.before)} to ${change.after ? runsAt(change.after) : 'no schedule'}.`
}

/** The first version, a draft's or a live workflow's. A draft may go live from a later version, so it never says the first was turned on (12 Dec walk). */
const FIRST_VERSION = 'The version it was set up with.'

/** "Today, 9:10. Alice changed when it runs from ... to ...". The first version has no time, as in the sketch. */
export function versionLine(version: VersionView, now: Date, nameOf: NameOf): string {
  const when = version.version > 1 ? `${runWhen(version.at, now)}. ` : ''
  return `${when}${versionWords(version, nameOf)}`
}

/** What an Undo published, for the chat's edit card. "Undone, as version 3. Morning new-ticket check runs every weekday at 8:00 now.", or, while it is paused, that it won't run until resumed, as in the prototype. */
export function undoneWords(view: Pick<UseCaseView, 'name' | 'version' | 'state' | 'schedule'>): string {
  const then =
    view.state === 'paused'
      ? `${view.name} is paused, so it won’t run until you resume it.`
      : view.state === 'changed_outside'
        ? `${view.name} is off, as it was changed outside the platform.`
      : view.schedule
        ? `${view.name} runs ${runsAt(view.schedule)} now.`
        : `${view.name} has no schedule now.`
  return `Undone, as version ${view.version}. ${then}`
}

/** The undo route's own refusal for a version that changed no schedule. Its other 409 means a later version exists. */
const NOT_A_SCHEDULE_CHANGE = 'Only a change of when the workflow runs can be undone.'

export function undoProblem(version: number, name: string, error: unknown, words: (error: unknown) => string): string {
  const start = `Could not undo version ${version}.`
  if (answered(error, 409) && error instanceof ApiError && error.message === NOT_A_SCHEDULE_CHANGE) return `${start} Only a change of when ${name} runs can be undone.`
  if (answered(error, 409)) return `${start} ${name} changed again since, so Undo would throw that change away.`
  if (answered(error, 404)) return `${start} It was deleted.`
  return `${start} ${words(error)}`
}

type ActionFacts = Pick<UseCaseView, 'template' | 'state' | 'schedule'> &
  Partial<Pick<UseCaseView, 'start_refused' | 'not_deployed' | 'made_in_n8n_by' | 'grade' | 'deleted_in_n8n_at' | 'move_refused'>>

/**
 * Whether Run now stands on the page as its own button (I7): on every live workflow an Operator may start now, scheduled or not, beside Pause.
 * Where a start is refused it stays inside More actions instead, so the press reads back the reason rather than a button that can't run.
 */
export function showsRunNow(useCase: ActionFacts, viewer: Viewer): boolean {
  return !needsFix(useCase) && !useCase.deleted_in_n8n_at && controlsOf(useCase, viewer).includes('run')
}

/**
 * What an Operator can do to a workflow. A draft never runs on its schedule or by Run now, and only Deploy to live runs its test run
 * (ADR 0061), so it has Delete alone here: its Deploy to live is its draft's own (`useDraft`). Pausing a draft would change nothing.
 */
export function controlsOf(useCase: Pick<UseCaseView, 'template' | 'state'> & Partial<Pick<UseCaseView, 'start_refused' | 'not_deployed'>>, viewer: Viewer): readonly Control[] {
  if (!viewer.operator) return []
  const offered: readonly Control[] =
    useCase.state === 'draft'
      ? ['delete']
      : useCase.state === 'paused'
        ? ['resume', 'delete']
        : useCase.state === 'changed_outside'
          ? ['delete']
          : ['run', 'pause', 'delete']
  const allowed = useCase.start_refused || useCase.not_deployed ? offered.filter((control) => control !== 'run') : offered
  // Deleting the workflow would delete the list it checks, so the watchlist keeps no Delete.
  return isWatchlist(useCase) ? allowed.filter((control) => control !== 'delete') : allowed
}

/** The agent cards a workflow runs. The Software watchlist's is the Version checker. */
export function cardsOf(useCase: Pick<UseCaseView, 'template' | 'agents'>): readonly { readonly card_id: string; readonly name: string }[] {
  return useCase.template === WATCHLIST_TEMPLATE
    ? [{ card_id: VERSION_CHECKER_CARD, name: agentIdentity(faceId({ card_id: VERSION_CHECKER_CARD })).name }]
    : useCase.agents
}

export type RowAction = { readonly kind: 'decide' | 'why'; readonly runId: string }

/** The platform says whether the person can decide a waiting run. Only it knows who retried a run or is named on a step. */
export function rowAction(last: LastRun | null): RowAction | null {
  if (!last) return null
  if (last.state === 'awaiting_approval') {
    return last.you_can_decide ? { kind: 'decide', runId: last.run_id } : null
  }
  if (last.state === 'failed' && last.you_can_open) return { kind: 'why', runId: last.run_id }
  return null
}

export type Filter = 'all' | WorkflowState

export const FILTERS: readonly (readonly [Filter, string])[] = [
  ['all', 'All'],
  ['live', STATE_LABEL.live],
  ['paused', STATE_LABEL.paused],
  ['waiting', STATE_LABEL.waiting],
  ['draft', STATE_LABEL.draft],
]

/** The address's names for Workflows' search and filter, so Back from a workflow finds the list as it was left (desktop review F24). */
export const QUERY_PARAM = 'q'
export const FILTER_PARAM = 'show'

/** The filter an address names, or All when it names none or one the list doesn't have. */
export const filterFrom = (value: string | null): Filter => FILTERS.find(([filter]) => filter === value)?.[0] ?? 'all'

export interface Row {
  readonly useCase: UseCaseView
  readonly action: RowAction | null
}

function kept(row: Row, filter: Filter, words: string): boolean {
  if (words && !`${row.useCase.name} ${row.useCase.instruction}`.toLowerCase().includes(words)) return false
  switch (filter) {
    case 'all':
      return true
    default:
      return statusOf(row.useCase).state === filter
  }
}

const NOTHING: ReadonlySet<string> = new Set()

/** A row's pill, line and action all read its workflow's last run. When Needs you already offers that run, the row keeps only its status, so no run is offered twice. */
export function rowsOf(
  useCases: readonly UseCaseView[],
  _viewer: Viewer,
  filter: Filter,
  query: string,
  runsInNeeds: ReadonlySet<string> = NOTHING,
): Row[] {
  const words = query.trim().toLowerCase()
  const rows = useCases.map((useCase) => {
    const action = rowAction(useCase.last_run)
    return { useCase, action: action && runsInNeeds.has(action.runId) ? null : action }
  })
  const needsYou = (row: Row) => (row.action ? 0 : 1)
  return rows.filter((row) => kept(row, filter, words)).sort((a, b) => needsYou(a) - needsYou(b))
}

export type RunNowOutcome = Outcome<{ readonly run_id: string }>

type Start = (input: { useCaseId: string; idempotencyKey: string }, outcome: RunNowOutcome) => void

interface RunNowAnswers {
  readonly open: (runId: string) => void
  readonly refused: (error: unknown) => void
}

/** The caller keeps one key until a run starts, so a press after a lost answer cannot start a second run. */
export function pressRunNow(latch: Latch, start: Start, input: { useCaseId: string; idempotencyKey: string }, { open, refused }: RunNowAnswers): void {
  pressOnce<{ readonly run_id: string }>(latch, (outcome) => start(input, outcome), { onSuccess: (started) => open(started.run_id), onError: refused })
}

export type Change = 'pause' | 'resume' | 'delete' | 'restore'

export type ChangeOutcome<T> = Outcome<T>

export const pressChange = pressOnce

export function changeWords(change: Change, useCase: Pick<UseCaseView, 'name' | 'state' | 'next_run_at'> & Partial<Pick<UseCaseView, 'schedule'>>, now: Date): string {
  switch (change) {
    case 'pause':
      return `Paused. ${useCase.name} won’t run until you resume it.`
    case 'resume':
      return useCase.next_run_at ? `Resumed. Next run ${nextRunAt(useCase.next_run_at, now, useCase.schedule?.time_zone)}.` : `Resumed. ${useCase.name} can run again.`
    case 'delete':
      return `Deleted ${useCase.name}.`
    case 'restore':
      return 'Put back.'
  }
}

const answered = (error: unknown, status: number) => error instanceof ApiError && error.status === status

export const meansOutOfDate = (error: unknown) => answered(error, 409) || answered(error, 404)

/** The platform's words when a save was made from a version no longer in use. Nothing was saved. */
export const CHANGED_SINCE_OPENED = 'Changed since you opened it. Nothing was saved.'

export const changedSinceOpened = (error: unknown): boolean => answered(error, 409) && error instanceof ApiError && error.message === CHANGED_SINCE_OPENED

/** When the platform says the workflow changed or is gone, move focus off the pressed control and read it again. */
export const rereadWhenOutOfDate =
  <P>(useCaseId: string, refocus: (pressed: P) => void, reread: (useCaseId: string) => void) =>
  (pressed: P) =>
  (error: unknown): void => {
    if (!meansOutOfDate(error)) return
    refocus(pressed)
    reread(useCaseId)
  }

export const REFRESH_MS = 15_000

export function viewerOf(me: Me): Viewer {
  return { id: me.id, operator: me.roles.includes('operator'), approver: me.roles.includes('approver') }
}

export function changeProblem(change: Change, name: string, error: unknown, words: (error: unknown) => string): string {
  const start = change === 'restore' ? `Could not put ${name} back.` : `Could not ${change} ${name}.`
  if (change === 'restore' && answered(error, 410)) return `${start} It was deleted more than a day ago.`
  if (answered(error, 404)) return change === 'restore' ? `${start} The platform has no record of it.` : `${start} It was deleted.`
  return `${start} ${words(error)}`
}

export type BannerTone = 'ok' | 'wait' | 'bad' | 'off' | 'new'

export type BannerAction =
  | { readonly kind: 'decide' | 'open'; readonly runId: string }
  | { readonly kind: 'resume' }
  /** Undo a version published in n8n: rolls back to `to`, naming the version the person saw in use. */
  | { readonly kind: 'undo'; readonly to: number; readonly inUse: number }
  /** Save the same schedule again: the platform lays the workflow out on the team time zone, which every earlier version misses. */
  | { readonly kind: 'resave'; readonly day: Day; readonly at: string }
  /** Put back the version in use, for a workflow changed outside the platform (ADR 0058). Where a sandbox is, the sandbox copy comes second. `of` says how that version went live. */
  | { readonly kind: 'putback'; readonly of: PutBackOf }
  /** Deploy to live again, for a workflow turned off because a system it uses moved. Put back is refused for it. */
  | { readonly kind: 'deployagain' }

export interface Banner {
  readonly tone: BannerTone
  readonly text: string
  readonly action: BannerAction | null
  /** For a workflow turned off because a system moved: one line for each system, under the words. */
  readonly moved?: readonly string[]
  /** Where Deploy to live again stands, in the button's place. */
  readonly notes?: readonly DeployLine[]
  /** The deploy approval's page, while it waits for an Approver. */
  readonly link?: string | null
  /** The banner says only that the workflow is live and when it runs, which the page's title line says quietly instead. */
  readonly calm?: true
}

interface BannerFacts {
  readonly useCase: Pick<UseCaseView, 'use_case_id' | 'template' | 'state' | 'next_run_at' | 'schedule' | 'last_run'> &
    Partial<Pick<UseCaseView, 'grade' | 'findings' | 'blocks' | 'deleted_in_n8n_at' | 'version' | 'move_refused' | 'made_in_n8n_by' | 'start_refused' | 'not_deployed' | 'changed_outside' | 'deployed_without_approver'>>
  readonly viewer: Viewer
  readonly now: Date
  readonly nameOf: NameOf
  /** Whether a sandbox n8n is linked, so a change can be made through it. */
  readonly sandbox?: boolean
}

export const CHANGED_OUTSIDE = 'It was changed outside the platform, so it was turned off.'
/** How the version Put back writes went live: an Approver approved it, or it was deployed while approval was off (ADR 0061, answer 7). */
export type PutBackOf = 'approved' | 'deployed'

interface PutBackWords {
  readonly button: string
  readonly orSandbox: string
  readonly toUndo: string
  readonly operator: string
  /** After Put back, up to the words that say whether it runs. */
  readonly back: (version: number) => string
}

const PUT_BACK_WORDS: Readonly<Record<PutBackOf, PutBackWords>> = {
  approved: {
    button: 'Put back the approved version',
    orSandbox: 'Put back the approved version, or change it through a sandbox copy.',
    toUndo: 'Put back the approved version to undo the change.',
    operator: 'An Operator can put back the approved version.',
    back: (version) => `Version ${String(version)} is back as approved.`,
  },
  deployed: {
    button: 'Put back the deployed version',
    orSandbox: 'Put back the deployed version, or change it through a sandbox copy.',
    toUndo: 'Put back the deployed version to undo the change.',
    operator: 'An Operator can put back the deployed version.',
    back: (version) => `Version ${String(version)} is back as deployed.`,
  },
}

export const putBackOf = (useCase: { readonly deployed_without_approver?: boolean | undefined }): PutBackOf => (useCase.deployed_without_approver === true ? 'deployed' : 'approved')
export const putBackButton = (of: PutBackOf): string => PUT_BACK_WORDS[of].button

/** The drift mark's banner, as the sketch says it: what happened, what n8n runs now that differs, and the next step for this person. */
export function changedOutsideBanner(changes: readonly string[], sandbox: boolean, operator: boolean, of: PutBackOf = 'approved'): string {
  return `${CHANGED_OUTSIDE} ${changedOutsideNext(changes, sandbox, operator, of)}`
}

function changedOutsideNext(changes: readonly string[], sandbox: boolean, operator: boolean, of: PutBackOf): string {
  const what = changes.length > 0 ? `In n8n: ${changes.join(' ')} ` : ''
  const words = PUT_BACK_WORDS[of]
  return `${what}${!operator ? words.operator : sandbox ? words.orSandbox : words.toUndo}`
}

const TURN_BACK_ON = 'Deploy to live again to turn it back on.'

type AgainFacts = Pick<DeployAgainView, 'can_deploy' | 'why_not_deploy' | 'deploy'>

/**
 * The one next step for a workflow turned off because a system it uses moved, as the platform's Deploy to live again answer decides it:
 * Deploy to live again while it may be pressed or one is on its way, else the platform's reason it can't be, which names what works
 * instead, such as a change through a sandbox copy deployed to live. Null until the platform has answered. The page's banner, its side
 * panel, Home's Needs you and the chat's answer all say this step, so none offers one the others refuse.
 */
export function movedStep(again: AgainFacts | null | undefined): string | null {
  if (again == null) return null
  if (again.can_deploy || againMoving(again)) return TURN_BACK_ON
  return again.why_not_deploy === null ? null : curly(again.why_not_deploy)
}

export const TURN_IT_BACK_ON = 'Turn it back on'
export const CHANGE_IT_THROUGH_A_SANDBOX_COPY = 'Change it through a sandbox copy'

/**
 * The button that leads to `movedStep`'s step from a list, as Home's Needs you does: Change it through a sandbox copy once the platform
 * says that is the one way back, else Turn it back on. It opens the workflow's page, whose banner says the step in full.
 */
export function movedPress(again: (AgainFacts & Pick<DeployAgainView, 'through_sandbox'>) | null | undefined): string {
  return again != null && again.through_sandbox && movedStep(again) !== TURN_BACK_ON ? CHANGE_IT_THROUGH_A_SANDBOX_COPY : TURN_IT_BACK_ON
}

/** What moved, in the platform's words from when it turned the workflow off. They name no step, which `movedStep` gives. */
const whatMoved = (changes: readonly string[]): string => curly(changes.join(' '))

/**
 * Why the platform turned a workflow off, and the step its page banner offers, in the banner's words: what moved and `step`, from
 * `movedStep`, or what changed in n8n and Put back. The chat's answer about it says these, so the two never offer different steps.
 * The sandbox the page may also offer for a change made in n8n is left out, as the answer can't tell whether one is linked.
 */
export function turnedOffWhy(useCase: Pick<UseCaseView, 'turned_off' | 'changed_outside'> & Partial<Pick<UseCaseView, 'deployed_without_approver'>>, operator: boolean, step: string | null): string {
  const changes = useCase.changed_outside ?? []
  if (useCase.turned_off !== 'system_moved') return `It was changed outside the platform. ${changedOutsideNext(changes, false, operator, putBackOf(useCase))}`
  return [whatMoved(changes) || 'A system it uses changed.', step].filter((part) => part !== null).join(' ')
}

/**
 * The banner of a workflow the sweep turned off because a system it uses moved (DG9): what moved, the lines of each system that moved,
 * and the one next step (`movedStep`). While that is Deploy to live again, an Operator gets its button, or its progress stands in the
 * button's place, so no button is dead. Once the platform refuses it, as for a version n8n holds otherwise or one a check refuses as it
 * is, the platform's reason names the way back instead, with no button and no ending of an earlier press, which no longer matters.
 * Put back would be refused, so it is not offered. Where no system moved (a change made in n8n) the banner stays as it was. Until
 * the platform has answered it offers no button.
 */
export function movedBanner(banner: Banner, again: DeployAgainView | null, changes: readonly string[], viewer: Viewer): Banner {
  if (again === null) return { ...banner, action: null }
  if (again.moved.length === 0) return banner
  const said = whatMoved(changes) || 'A system it uses changed, so it was turned off.'
  const step = movedStep(again)
  const moved = again.moved.map(movedLine)
  if (step !== TURN_BACK_ON) return { tone: 'bad', text: [said, step].filter((part) => part !== null).join(' '), action: null, moved, notes: [], link: null }
  return {
    tone: 'bad',
    text: `${said} ${TURN_BACK_ON}`,
    action: viewer.operator && again.can_deploy ? { kind: 'deployagain' } : null,
    moved,
    notes: againLines(again, viewer.operator),
    link: again.approval_link,
  }
}

/** The message after Put back: the version, as it was approved or deployed, and whether it runs. A pause an Operator made stays. `of` is how it went live before the press, since the answer no longer says. */
export const putBackWords = (view: Pick<UseCaseView, 'version' | 'state'>, of: PutBackOf = 'approved'): string =>
  `${PUT_BACK_WORDS[of].back(view.version)} ${view.state === 'paused' ? 'It stays paused.' : 'It’s on again.'}`

const atWords = (when: string) => when.replace(/^Today, /, 'today at ').replace(/^(.+), (\d+:\d+)$/, '$1 at $2')

const sentence = (words: string): string => (/[.!?]$/.test(words) ? words : `${words}.`)

export const OWNER_WARNING = 'Saving makes you the owner of this schedule. Its runs then count as your work, so you won’t be able to approve them.'

/** Who can clear a version that needs a fix when the page offers no fix of its own. Nobody edits in the platform’s n8n (ADR 0058), so a change goes through a sandbox copy and is graded again as a new version. */
export const WHO_FIXES = 'An Operator can change it through a sandbox copy.'

/**
 * A version that needs a fix, with what to fix in the safety checker's words, so both roles read it on the page. A schedule on another
 * zone than the team's is saved again (ADR 0046), and saving makes the presser its owner, so the banner says so, as the schedule editor
 * does. Else Undo goes back to the version before. While neither can be pressed, the banner says who can clear it.
 */
function needsFixOf(useCase: BannerFacts['useCase'], viewer: Viewer, version: number): Banner {
  const schedule = useCase.schedule
  const text = needsFixBanner(useCase.findings ?? [])
  if (viewer.operator && mayChangeSchedule(useCase, viewer) && schedule && schedule.time_zone !== teamZone()) return { tone: 'bad', text: `${text} ${OWNER_WARNING}`, action: { kind: 'resave', day: schedule.day, at: schedule.at } }
  if (viewer.operator && version > 1) return { tone: 'bad', text, action: { kind: 'undo', to: version - 1, inUse: version } }
  return { tone: 'bad', text: `${text} ${WHO_FIXES}`, action: null }
}

/**
 * One sentence on the state, and the one action that moves it on. Pause wins over the last run, because a paused workflow starts nothing.
 * Otherwise the newest run's pill decides, and its stage words say the rest, so the banner, the pill, the row and Recent runs never disagree:
 * "Stopped today at 8:00. An agent could not finish its work.", "Lost today at 8:00. Approved, but the run stopped before it could make the change. Nothing was written.",
 * "Waiting for approval.", "Running now.". A run that settled, declined, got no answer or was skipped leaves the workflow On.
 */
export function bannerOf({ useCase, viewer, now, nameOf, sandbox = false }: BannerFacts): Banner {
  const last = useCase.last_run
  if (useCase.deleted_in_n8n_at) return { tone: 'off', text: DELETED_IN_N8N, action: null }
  // Still on the shared run workflow, it starts no scheduled run, so why leads, before any run or pause.
  if (useCase.move_refused) return { tone: 'bad', text: useCase.move_refused, action: null }
  const version = useCase.version ?? 1
  // A version the safety checker says can't run leads: it matters more than a pause or the last run.
  // Every run is refused at its first call, so it leads as a stop does, while on or paused, with the platform's next step.
  if (useCase.not_deployed) return { tone: 'bad', text: useCase.not_deployed, action: null }
  if (useCase.grade === 'cant_run') return needsFixOf(useCase, viewer, version)
  if (useCase.state === 'changed_outside') {
    return { tone: 'bad', text: changedOutsideBanner(useCase.changed_outside ?? [], sandbox, viewer.operator, putBackOf(useCase)), action: viewer.operator ? { kind: 'putback', of: putBackOf(useCase) } : null }
  }
  if (useCase.state === 'paused') {
    return viewer.operator
      ? { tone: 'off', text: 'Paused. It won’t run until you resume it.', action: { kind: 'resume' } }
      : { tone: 'off', text: 'Paused. It won’t run until an Operator resumes it.', action: null }
  }
  if (last) {
    const stage = stageOfLast(last)
    const pill = runPill(stage)
    const words = stageWords(stage, nameOf)
    const open: BannerAction = { kind: 'open', runId: last.run_id }
    switch (pill.tone) {
      case 'bad':
        return { tone: 'bad', text: `${pill.label} ${atWords(runWhen(lastRunAt(last), now))}.${words === pill.label ? '' : ` ${sentence(words)}`}`, action: open }
      case 'wait':
        return { tone: 'wait', text: sentence(words), action: last.you_can_decide ? { kind: 'decide', runId: last.run_id } : open }
      case 'new':
        return { tone: 'new', text: `${words} now.`, action: open }
      case 'ok':
      case 'quiet':
        break
    }
  }
  const held = heldNote(useCase)
  if (held) return { tone: 'ok', text: held, action: null }
  // With no Start from the Portal block, Run now can't start it either, so the banner claims no way it runs.
  if (!useCase.schedule) return { tone: 'ok', text: runsOnlyByHand(useCase) ? `Live. ${RUN_NOW_ONLY}` : 'Live.', action: null, calm: true }
  return { tone: 'ok', text: `Live. Next run ${nextRunWords(useCase, now)}.`, action: null, calm: true }
}

/** The quiet line under a live workflow's title, for the banner that only says it is live: when it runs next, or that it runs by hand. */
export function nextRunLine(useCase: Pick<UseCaseView, 'state' | 'next_run_at' | 'schedule'> & Partial<Pick<UseCaseView, 'move_refused' | 'start_refused' | 'not_deployed'>>, now: Date): string | null {
  if (runsOnlyByHand(useCase)) return RUN_NOW_ONLY
  return useCase.schedule && useCase.next_run_at ? `Next run ${nextRunWords(useCase, now)}` : null
}

/** What may have stopped a scheduled run from starting. The platform can't tell, so it says no more than this. */
const MISSED_WHY = 'n8n may have been down.'

/**
 * The times its schedule should have started a run since it was last turned on, in the last week, when none started: "Didn’t run Thu 17 Dec,
 * 9:00 or Fri 18 Dec, 9:00. n8n may have been down." On the schedule's clock, as its next run is. Null when it missed none.
 */
export function missedRunsWords({ missed_runs: missed, schedule }: Pick<UseCaseView, 'schedule'> & Partial<Pick<UseCaseView, 'missed_runs'>>): string | null {
  if (!missed) return null
  const zone = schedule?.time_zone
  const named = zone && zone !== teamZone() ? ` ${timesZone(zone)}` : ''
  const first = dateAndClock(missed.first_at, zone)
  const last = `${dateAndClock(missed.last_at, zone)}${named}`
  if (missed.count === 1) return `Didn’t run ${last}. ${MISSED_WHY}`
  if (missed.count === 2) return `Didn’t run ${first} or ${last}. ${MISSED_WHY}`
  return `Didn’t run ${missed.count} times, from ${first} to ${last}. ${MISSED_WHY}`
}

/** The list's short form of `missedRunsWords`: "Missed 2 runs". */
export function missedRunsShort({ missed_runs: missed }: Partial<Pick<UseCaseView, 'missed_runs'>>): string | null {
  if (!missed) return null
  return `Missed ${missed.count} ${missed.count === 1 ? 'run' : 'runs'}`
}

/** The More menu's items, in the sketch's order. Delete is last. */
export type MoreKey = 'run' | 'pause' | 'change' | 'roll' | 'withdraw' | 'n8n' | 'delete'

export interface MoreFacts {
  readonly controls: readonly Control[]
  /** The watchlist has nothing to check, so Run now would start nothing. */
  readonly nothingToRun: boolean
  /** Change is the page's button, so it is not in the menu too. */
  readonly changeIsButton: boolean
  readonly mayChange: boolean
  readonly mayRollBack: boolean
  /** A change waits for approval and the platform's discard call can withdraw it. */
  readonly canWithdraw: boolean
  /** The person has n8n access and the platform offers them a sandbox copy. */
  readonly canOpenN8n: boolean
}

/** What More holds, each item only where the platform already does it for this person (principle 5). */
export function moreOf({ controls, nothingToRun, changeIsButton, mayChange, mayRollBack, canWithdraw, canOpenN8n }: MoreFacts): readonly MoreKey[] {
  const keys: MoreKey[] = []
  if (controls.includes('run') && !nothingToRun) keys.push('run')
  if (controls.includes('pause')) keys.push('pause')
  if (mayChange && !changeIsButton) keys.push('change')
  if (mayRollBack) keys.push('roll')
  if (canWithdraw) keys.push('withdraw')
  if (canOpenN8n) keys.push('n8n')
  if (controls.includes('delete')) keys.push('delete')
  return keys
}

export const CHANGE_WAITS = 'A change waits for approval.'

export const OPEN_IN_N8N = 'Open in n8n'

/** The one button of a workflow's page (ADR 0066, point 4): a banner action, Change, or Review of the change that waits. */
export type PageButton = NonNullable<Banner['action']> | { readonly kind: 'change' } | { readonly kind: 'review'; readonly to: string } | { readonly kind: 'n8n' }

export interface PageFacts {
  readonly banner: Banner
  readonly viewer: Viewer
  readonly state: UseCaseView['state']
  /** Whether Change may open the Planner for this workflow. */
  readonly mayChange: boolean
  /** The approval of a change that waits for an Approver, once one was sent. */
  readonly changeWaits: string | null
  /** What a live workflow's write no longer fits, once the platform confirmed it (ADR 0067). */
  readonly liveCheck?: LiveCheckView | null
  /** Whether this person may open the workflow's copy in n8n, which is the one button for a block of n8n's. */
  readonly mayOpenN8n?: boolean
}

/**
 * A live workflow's sentence and its one button. A change that waits for approval leaves it Live, says so, and gives an Approver who may
 * decide Review and its author none (the sketch's wfStatus). Else the banner's own sentence leads and its action is the button, and a
 * live workflow with nothing to open or fix has Change.
 */
export function pageOf({ banner, viewer, state, mayChange, changeWaits, liveCheck = null, mayOpenN8n = false }: PageFacts): { readonly line: string; readonly tone: BannerTone; readonly button: PageButton | null; readonly calm: boolean } {
  // A write that no longer fits leads, since each run stops at its first call (ADR 0067). Its one button is Open in n8n for n8n's block, and none for our block.
  if (liveCheck && state === 'on') {
    return { line: livePageLine(liveCheck, mayOpenN8n), tone: liveCheck.stopped_run_id ? 'bad' : 'wait', button: opensInN8n(liveCheck, mayOpenN8n) ? { kind: 'n8n' } : null, calm: false }
  }
  const calm = banner.action === null ? banner.tone === 'ok' : banner.action.kind === 'open' || banner.action.kind === 'decide'
  if (changeWaits !== null && state === 'on' && calm) {
    return { line: CHANGE_WAITS, tone: 'wait', button: viewer.approver && !viewer.operator ? { kind: 'review', to: changeWaits } : null, calm: false }
  }
  if (banner.action !== null) return { line: banner.text, tone: banner.tone, button: banner.action, calm: false }
  return { line: banner.text, tone: banner.tone, button: mayChange && state === 'on' && banner.tone !== 'off' ? { kind: 'change' } : null, calm: banner.calm === true }
}

/**
 * How the version in use went live, from its deploy record, in the sketch's deploy line: "Approved by Bob, and deployed to live.", or
 * "Deployed to live with approval off." with who turned approval off and when, as the banner says it, or that it only reads and reports with
 * who deployed it (ADR 0070, section 6). Null when no record says.
 */
export function wentLiveWords(useCase: Pick<UseCaseView, 'went_live'>, now: Date, nameOf: NameOf): string | null {
  const live = useCase.went_live
  if (!live) return null
  if (live.approval === 'approved') return `Approved by ${andList((live.approvers?.length ? live.approvers : [live.by]).map(nameOf))}, and deployed to live.`
  if (live.approval === 'not_needed') return `${LIVE_UNASKED} ${nameOf(live.by)} deployed it.`
  const when = live.off_since ? ` ${runWhen(live.off_since, now).replace(/^Today/, 'today')}` : ''
  return `Deployed to live with approval off. ${nameOf(live.by)} turned it off${when}.`
}

/** How the version in use went live, in a few words for the History fold's summary. That nobody approved it shows without opening the fold. Null when no record says. */
export function wentLiveShort(useCase: Pick<UseCaseView, 'went_live'>, nameOf: NameOf): string | null {
  const live = useCase.went_live
  if (!live) return null
  if (live.approval === 'not_needed') return 'deployed without an Approver'
  return live.approval === 'approved' ? `approved by ${nameOf(live.by)}` : 'deployed with approval off'
}

/** More names than this don't fit under a step, so the step says how many can approve instead. */
const NAMES_UNDER_A_STEP = 3

/**
 * Who can approve at a workflow's Ask an Approver step, by name: "Bob or Erin". Nobody approves their own work, so it leaves out whoever
 * the platform says a run is the work of: the owner, whoever a scheduled run starts as and whoever set the time. Someone who starts or
 * retries one run can't approve that run, which its own page says. Nothing while the People list is unknown.
 */
export function whoCanApprove(
  useCase: { readonly owner: string; readonly schedule: Pick<NonNullable<UseCaseView['schedule']>, 'owner_name' | 'starts_as'> | null },
  people: readonly Pick<PersonOut, 'id' | 'display' | 'approver'>[] | undefined,
  me: string,
  approvers: number,
): string {
  if (!people) return ''
  const { owner, schedule } = useCase
  const can = people.filter((person) => person.approver && person.id !== owner && person.id !== schedule?.starts_as && person.display !== schedule?.owner_name)
  if (can.length < approvers) return 'Needs another Approver'
  const names = [...can.filter((person) => person.id === me).map(() => 'You'), ...can.filter((person) => person.id !== me).map((person) => person.display)]
  if (approvers === 1) return names.length > NAMES_UNDER_A_STEP ? `Any of ${names.length} Approvers` : orList(names)
  if (names.length > NAMES_UNDER_A_STEP) return `${approvers} of ${names.length} Approvers, in turn`
  return names.length === approvers ? `${andList(names)}, in turn` : `${approvers} of ${orList(names)}, in turn`
}

/** What Delete takes away, said before the person confirms. */
export function deleteWords(name: string, pastRuns: number | null): string {
  const kept = pastRuns === null ? '' : pastRuns === 0 ? ' It has no runs yet.' : ` ${pastRuns === 1 ? 'Its 1 past run stays' : `Its ${pastRuns} past runs stay`} in the record, with who approved what.`
  return `${name} leaves Workflows, and its schedule stops, so no more runs start.${kept} Undo stays in the message that follows.`
}
