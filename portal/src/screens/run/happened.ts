import type { ApprovalActionView, ApprovalStepView, Refusal } from '../../api/types'
import { releasedOn, sinceWhen } from '../workflows/times'
import { approvalTitle } from './approvalWords'
import type { ReadItem, Release, RunModel, Station } from './runModel'
import { andList, CHECK_TEAMS, CHANGED_NOTHING, lockWords, runPill, type NameOf, type Party, type RunState, type StageFacts, type StageTone } from './words'

/**
 * What the run page says first, each line built by code from the run's own facts. Nothing here is the agents' words: those wait
 * under "Show agent messages", and the approval is decided on the ticket, never on a summary.
 */

const SOFTWARE = /^(.+?)\s+(?:release|version)\s+check$/i

/** The software a workflow checks, from its name: "FastAPI" from "FastAPI release check". Null when the name does not say. */
function softwareIn(useCaseName: string): string | null {
  return SOFTWARE.exec(useCaseName.trim())?.[1] ?? null
}

/**
 * "FastAPI 0.165.0 is out (18 Nov).", from the release the run read. The day shows only when the read carried one, and it is never
 * guessed. A workflow that watches many pieces of software has no one release to name, so it has no line.
 */
export function foundLine(release: Release | null, useCaseName: string, template: string | undefined, now: Date): string | null {
  if (release === null || template === 'software_watchlist') return null
  const name = softwareIn(useCaseName)
  const day = release.at !== null && !Number.isNaN(Date.parse(release.at)) ? ` (${releasedOn(release.at, now)})` : ''
  return `${name ?? 'Version'} ${release.version} is out${day}.`
}

/** The states of a run that holds a request, so an expired or lost run keeps its card, its ticket and its questions. */
const HOLDS_A_REQUEST: ReadonlySet<RunState> = new Set(['awaiting_approval', 'acting', 'succeeded', 'rejected', 'expired', 'lost'])

export const holdsARequest = (state: RunState): boolean => HOLDS_A_REQUEST.has(state)

const stepAt = (steps: readonly ApprovalStepView[]) => steps.find((step) => step.status === 'open' || step.status === 'waiting')

const GIST_MAX = 100

/** A write as a small preview: its title, then the first line of its text, cut at a word so it fits on one line. */
export function previewOf(action: ApprovalActionView): { readonly title: string; readonly gist: string | null } {
  const given = action.fields['title']
  const title = typeof given === 'string' && given.trim() !== '' ? given.trim() : approvalTitle([action])
  const body = action.fields['body']
  const first = (typeof body === 'string' ? body : '')
    .split('\n')
    .map((line) => line.trim())
    .find((line) => line !== '')
  if (first === undefined) return { title, gist: null }
  if (first.length <= GIST_MAX) return { title, gist: first }
  const cut = first.slice(0, GIST_MAX - 1)
  const word = cut.lastIndexOf(' ')
  return { title, gist: `${(word > 0 ? cut.slice(0, word) : cut).trimEnd()}…` }
}

const WHY_NOT: Partial<Record<Refusal, string>> = {
  own_work: 'You can’t approve your own run.',
  decided_earlier_step: 'You approved the step before, so another Approver decides this one.',
  not_an_approver: 'Only an Approver can decide.',
  not_eligible: 'You aren’t one of the people who can decide this step.',
}

/**
 * Why this reader can't decide, where the buttons would be. Only the person who started the run reads "You can’t approve your own
 * run." An owner or someone who retried it gets their own reason.
 */
export function whyNotYou(whyNot: Refusal | null, party: Party | null): string | null {
  if (whyNot === 'own_work' && !party?.startedIt) return lockWords(whyNot, party)
  return (whyNot && WHY_NOT[whyNot]) ?? null
}

/** Whether the request's notice reached Teams, and when. Null before it is tried. */
export function noticeLine(steps: readonly ApprovalStepView[], now: Date): string | null {
  const open = stepAt(steps)
  if (open?.post === 'unconfirmed') return CHECK_TEAMS
  if (open?.post === 'failed') return 'Teams could not be reached, so no notice went there.'
  return open?.post === 'sent' && open.sent_at ? `Notice in Teams ${sinceWhen(open.sent_at, now)}.` : null
}

/** Who ran it, after the workflow's name on the top line: "run by Carol", or "run on its schedule". */
export function runByWords(trigger: 'person' | 'schedule', startedBy: string | null, nameOf: NameOf, test = false): string {
  const run = test ? 'check run' : 'run'
  if (trigger === 'schedule') return `${run} on its schedule`
  return startedBy ? `${run} by ${nameOf(startedBy)}` : run
}

/**
 * The status on the right of the top line, in approval words. Writing after an approval names who approved. Everywhere else it is
 * the run's own pill, so the card, the panel and the page say the same.
 */
export function statusOf(facts: StageFacts, nameOf: NameOf): { readonly label: string; readonly tone: StageTone } {
  if (facts.state === 'acting' && facts.approvedBy.length > 0) return { label: `Approved by ${andList(facts.approvedBy.map(nameOf))}`, tone: 'new' }
  return runPill(facts)
}

/** What a run that has no approval says while it goes: the agents are working, or the run is trying again. */
export function workingLine(facts: { readonly retried?: boolean }): string {
  return facts.retried ? 'Retrying. This page updates as the agents go.' : 'The agents are working. This page updates as they go.'
}

/** Whether the Planner took part in the run: it brought agents in or spoke. A run started with Run now on a workflow of n8n blocks has no agents, so the Planner had no part. */
export function plannerTookPart(model: Pick<RunModel, 'agents' | 'chat'>): boolean {
  return model.agents.length > 0 || model.chat.some((item) => item.kind === 'joined' || (item.kind === 'said' && item.speaker.id === 'planner'))
}

/** What a finished run that read says it did, from its own events, so nobody has to trust a green Done. */
export interface RanWords {
  /** What the Read found, or what followed from finding nothing. Null when the run read nothing. */
  readonly lead: string | null
  readonly items: readonly ReadItem[]
  /** Where the notice went, in plain words. Null when no Tell step spoke. */
  readonly where: string | null
  /** That nothing was changed, in plain words. Null when the run's own words say it better. */
  readonly changed: string | null
}

const NOT_CONNECTED = 'Teams isn’t connected, so nothing was posted.'

/**
 * The run page's lead for a run that read: the Read's own line, the tickets it found, and where the notice went. A Read that found
 * nothing says that nothing was posted when the workflow has a Tell step, which then says why it did not run. "Changed nothing." comes
 * last, in place of "Nothing to write", which hid the result.
 */
export function ranWords(model: Pick<RunModel, 'chat' | 'phase'>, stations: readonly Pick<Station, 'tell'>[]): RanWords {
  const read = model.chat.findLast((item) => item.kind === 'read')
  const told = model.chat.findLast((item) => item.kind === 'told')
  const changed = model.phase.state === 'succeeded' && model.phase.outcome === 'nothing_to_write' ? CHANGED_NOTHING : null
  if (read?.kind !== 'read') return { lead: null, items: [], where: null, changed }
  const hasTell = stations.some((station) => station.tell === true)
  const lead = read.found === 0 && told === undefined && hasTell ? `${read.line.replace(/\.$/, '')}, so nothing was posted.` : read.line
  const where = told?.kind !== 'told' ? null : told.status === 'not_set_up' ? NOT_CONNECTED : told.line
  return { lead, items: read.items, where, changed }
}
