import type { SimulationView } from '../../api/types'
import { andList } from '../home/card'
import { KIND_WORDS } from './simulation'

/**
 * Send for approval (ADR 0066, point 2): a draft's one button. A press tries the version on practice copies first, when it hasn't
 * been tried, then asks the Approvers, or deploys when nobody has to approve it. The line it leaves claims only what practice showed.
 */

export const SEND_FOR_APPROVAL = 'Send for approval'
export const DEPLOY_TO_LIVE_NOW = 'Deploy to live'
/** The one button's word: whether anyone has to approve this version decides it (ADR 0070, section 4). */
export const sendWord = (atOnce: boolean): string => (atOnce ? DEPLOY_TO_LIVE_NOW : SEND_FOR_APPROVAL)
/** Sits in More, so a practice result never blocks a deploy (ADR 0054, decision 1). */
export const anywayWord = (atOnce: boolean): string => (atOnce ? 'Deploy anyway' : 'Send anyway')
export const CHECKING = 'Checking...'
export const FIX_IT = 'Fix it'
export const CHANGE = 'Change'
export const TRY_AGAIN = 'Try again'
export const CHECK_AGAIN = 'Check again'

export const WORKED = 'Worked on practice copies.'
export const NOT_SET_UP = 'Practice copies aren’t set up here, so nothing was tried.'
export const DIDNT_ANSWER = 'The practice copies didn’t answer, so nothing was tried.'
export const STILL_RUNNING = 'The practice copies are still running, so nothing was sent yet.'
export const NO_RESULT = 'The practice result couldn’t be read, so nothing was sent.'

/** unsettled: the press tried practice but has no result to go on, as it is still running or couldn't be read. */
export type CheckKind = 'ok' | 'untried' | 'none' | 'silent' | 'failed' | 'unsettled'

export interface Check {
  readonly kind: CheckKind
  /** What practice showed, in one sentence. */
  readonly line: string
  /** Whether nothing is sent until the person chooses: a case failed, practice never answered, or its result isn't known yet. */
  readonly stops: boolean
}

const made = (kind: CheckKind, line: string): Check => ({ kind, line, stops: kind === 'failed' || kind === 'silent' || kind === 'unsettled' })

/** A press that tried practice and still has no result: never a reason to send. Null once there is one. */
export function unsettledOf(simulation: SimulationView | null | undefined): Check | null {
  if (!simulation) return made('unsettled', NO_RESULT)
  if (simulation.state === 'running' || simulation.state === 'not_started') return made('unsettled', STILL_RUNNING)
  return null
}

/**
 * What practice showed, or null while there is nothing to say yet: the version was never tried, it is being tried, or a setting is
 * missing. A step that never ran leads and earns no tick. Practice that isn't set up is said as that, never as a pass.
 */
export function checkOf(simulation: SimulationView | null | undefined): Check | null {
  if (!simulation) return null
  switch (simulation.state) {
    case 'unavailable':
      return made('none', NOT_SET_UP)
    case 'not_run':
    case 'not_finished':
      return made('silent', DIDNT_ANSWER)
    case 'done': {
      const failed = simulation.cases.find((one) => one.verdict === 'failed')
      if (failed) return made('failed', `Check failed at ${KIND_WORDS[failed.kind]}.`)
      if (simulation.tried === 0 || simulation.cases.length === 0) return made('silent', DIDNT_ANSWER)
      if (simulation.not_tried.length > 0) return made('untried', `Not every step was tried: ${andList(simulation.not_tried.map((one) => `“${one.block}”`))} never ran.`)
      if (simulation.cases.some((one) => one.verdict === 'not_tried')) return made('untried', 'Not every case could be tried.')
      return made('ok', WORKED)
    }
    default:
      return null
  }
}

/** The line once a press sent it: what practice showed, then where it went. */
export function sentLine(check: Check | null, { atOnce, anyway, live = false }: { atOnce: boolean; anyway: boolean; live?: boolean }): string {
  const lead = check === null ? '' : `${check.line} `
  // Live only once the platform says so. Until then the deploy's own check on the real systems still decides.
  if (atOnce) return `${lead}${live ? 'It is live now.' : 'It goes live once its check passes.'}`.trim()
  return `${lead}${anyway ? 'Sent to Approvers anyway.' : 'Sent to Approvers.'}`.trim()
}

/** The one button when nothing was sent. Fix it where a fix is offered, Try again when nothing was tried, else Change. */
export function stopButton(check: Check, { fixOffered, canTryAgain }: { fixOffered: boolean; canTryAgain: boolean }): 'fix' | 'again' | 'change' {
  // A result not known yet is read again by Try again, which starts nothing new.
  if (check.kind === 'unsettled') return 'again'
  if (check.kind === 'silent' && canTryAgain) return 'again'
  return fixOffered ? 'fix' : 'change'
}

/** Whether the press must try the version on practice copies first: it was never tried, its last try gave no answer, or it is being tried. */
export function needsPractice(simulation: SimulationView | null | undefined): boolean {
  if (!simulation) return false
  if (simulation.state === 'running') return true
  if (!simulation.can_try_again) return false
  return simulation.state === 'not_started' || simulation.state === 'not_run' || simulation.state === 'not_finished' || (simulation.state === 'done' && simulation.tried === 0)
}

export interface SendDeps {
  readonly simulation: SimulationView | null | undefined
  /** Starts the practice again. Null where the platform doesn't offer it. */
  readonly start: (() => Promise<unknown>) | null
  /** Reads the newest practice result from the platform. */
  readonly read: () => Promise<SimulationView | null | undefined>
  /** Asks for the deploy approval, or deploys at once when nobody has to approve it. */
  readonly deploy: () => Promise<unknown>
  readonly wait?: (ms: number) => Promise<void>
  /** A press of Send anyway: it deploys whatever practice showed. */
  readonly anyway?: boolean
  /** The last press had no practice result to go on, so this one reads it again before sending anything. */
  readonly settleFirst?: boolean
  readonly onChecking?: () => void
}

export interface Sent {
  readonly check: Check | null
  readonly sent: boolean
  /** The platform's answer to the deploy says it is live. */
  readonly live: boolean
  /** The platform's answer says nobody was asked. It works that out again at the press, so it can differ from what the page showed. Null when the answer doesn't say. */
  readonly atOnce: boolean | null
}

const deployOf = (answer: unknown) => (answer as { deploy?: { state?: string; approval?: string } | null } | null | undefined)?.deploy

/** Whether a deploy's answer, a drafted workflow's or a Planner layout's, says the workflow is on. */
const isLive = (answer: unknown): boolean => deployOf(answer)?.state === 'on'

/** Whether a deploy's answer says nobody was asked, which the platform decides at the press. */
function wentAtOnce(answer: unknown): boolean | null {
  const approval = deployOf(answer)?.approval
  return approval === undefined ? null : approval === 'off' || approval === 'not_needed'
}

const POLL_MS = 2000
/** A case may take up to 2 minutes, so a try of six cases is long past by then. */
const POLLS = 200

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

async function settle(deps: SendDeps, first: SimulationView | null | undefined): Promise<SimulationView | null | undefined> {
  const wait = deps.wait ?? sleep
  let read = first
  for (let polls = 0; read?.state === 'running' && polls < POLLS; polls += 1) {
    await wait(POLL_MS)
    read = await deps.read()
  }
  return read
}

/**
 * One press. Tries the version on practice copies when it needs it, and stops there when a case failed or nothing was tried. Otherwise
 * it deploys, which asks the Approvers, or goes live when nobody has to approve it, and the test run of the deploy itself is the platform's.
 */
export async function trySend(deps: SendDeps): Promise<Sent> {
  let simulation = deps.simulation
  const needed = needsPractice(simulation)
  if (deps.anyway !== true && (needed || deps.settleFirst === true)) {
    deps.onChecking?.()
    if (needed && simulation?.state !== 'running' && deps.start) await deps.start()
    simulation = await settle(deps, await deps.read())
    // Practice that is still running, or a result that can't be read, is never taken as a pass: Try again or Send anyway decides.
    const unsettled = unsettledOf(simulation)
    if (unsettled) return { check: unsettled, sent: false, live: false, atOnce: null }
  }
  const check = checkOf(simulation)
  if (deps.anyway !== true && check?.stops) return { check, sent: false, live: false, atOnce: null }
  const answer = await deps.deploy()
  return { check, sent: true, live: isLive(answer), atOnce: wentAtOnce(answer) }
}

/** What a failed check says when nothing here can fix it: a Planner layout of our blocks is the platform team's to fix (ADR 0054), and a draft this person can't open in n8n is for someone who can. */
export const PLATFORM_TEAM_FIXES = 'The platform team needs to fix it.'
export const ASK_N8N_ACCESS = 'Someone with n8n access can fix it.'
