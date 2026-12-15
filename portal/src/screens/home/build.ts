import type { BuildLineView, DeployView, N8nBlockView, PlannerDeployView, UseCaseState } from '../../api/types'
import type { Station } from '../run/runModel'
import { draftedPill, LIVE, type DeployLine, type PillWords } from '../drafted/drafted'
import { edgeKey, type CanvasState, type EdgeState, type NodeState } from '../../ui/canvasLayout'

/** The sketch's step between two blocks of the build, which the replay keeps between two lines of the log at the least. */
export const LINE_STEP_MS = 320

/**
 * When each line of the build log shows, counted from when the platform's answer came. The lines keep their order and their real
 * gaps, and a gap shorter than `step` is drawn out to it so each line can be read. With no motion, `step` is 0 and all show at once.
 */
export function lineTimes(log: readonly BuildLineView[], from: number, step: number): number[] {
  const times: number[] = []
  log.forEach((line, index) => {
    const before = log[index - 1]
    const gap = before === undefined ? 0 : Math.max(Date.parse(line.at) - Date.parse(before.at), 0)
    const last = times[index - 1]
    times.push(last === undefined ? from : last + (step === 0 ? 0 : Math.max(gap, step)))
  })
  return times
}

export interface Replay {
  readonly lines: readonly BuildLineView[]
  readonly done: boolean
  /** When the next line is due, or null once all have shown. */
  readonly next: number | null
}

export function replayAt(log: readonly BuildLineView[], from: number, step: number, now: number): Replay {
  const times = lineTimes(log, from, step)
  const shown = times.filter((time) => time <= now).length
  return { lines: log.slice(0, shown), done: shown === log.length, next: times[shown] ?? null }
}

/**
 * Where a set-up stands, one stage at a time: its log replays, it is ready to deploy to live, it waits for an Approver or is being
 * deployed, it ended with words and may be pressed again, or it is on. The platform's deploy decides every stage after the log.
 */
export type BuildStage = { readonly kind: 'laying_out' | 'ready' | 'waiting' | 'deploying' | 'stopped' | 'declined' | 'on' }

/** Each stage of a deploy is one stage of the card, so a new stage of the deploy fails to compile here. */
const BY_DEPLOY_STATE: Readonly<Record<DeployView['state'], BuildStage['kind']>> = {
  pressed: 'deploying',
  waiting: 'waiting',
  approved: 'deploying',
  approval_off: 'deploying',
  approval_not_needed: 'deploying',
  moved: 'deploying',
  tested: 'deploying',
  on: 'on',
  test_failed: 'stopped',
  failed: 'stopped',
  declined: 'declined',
  withdrawn: 'stopped',
  expired: 'stopped',
}

/**
 * `replayed` is true once the build log has shown every line. `planner` is the platform's answer for where Deploy to live stands,
 * undefined before it is read. `life` is the workflow as the platform holds it. A deploy n8n didn't take stands still, so it is stopped.
 */
export function buildStage(replayed: boolean, planner: Pick<PlannerDeployView, 'deploy'> | undefined, life: UseCaseState | undefined): BuildStage {
  if (life === 'on') return { kind: 'on' }
  if (!replayed || planner === undefined) return { kind: 'laying_out' }
  const { deploy } = planner
  if (deploy == null) return { kind: 'ready' }
  return { kind: deploy.stuck ? 'stopped' : BY_DEPLOY_STATE[deploy.state] }
}

const BUILDING: PillWords = { label: 'Building', tone: 'new' }

/** The pill is the one the drafted card shows for the same state, so the same words mean the same state everywhere. */
const PILLS: Readonly<Record<BuildStage['kind'], PillWords>> = {
  laying_out: BUILDING,
  ready: draftedPill('draft'),
  waiting: draftedPill('waiting'),
  deploying: draftedPill('deploying'),
  stopped: draftedPill('draft'),
  declined: draftedPill('declined'),
  on: LIVE,
}

export const draftPill = (stage: BuildStage): PillWords => PILLS[stage.kind]

export interface Laid {
  readonly version: number
}

const lastStatus = (lines: readonly BuildLineView[]): string | null => lines.findLast((line) => line.kind === 'status')?.text ?? null

/**
 * The build panel's line under its title: what the builder is doing from its own log while it lays out, then where Deploy to live
 * stands in the words the card uses, then what the platform says once it is on.
 */
export function statusOf(stage: BuildStage, shown: readonly BuildLineView[], laid: Laid, lines: readonly DeployLine[] = []): string {
  switch (stage.kind) {
    case 'laying_out':
      return lastStatus(shown) ?? 'Starting…'
    case 'on':
      return `Live. Version ${String(laid.version)}, published in n8n.`
    case 'ready':
    case 'waiting':
    case 'deploying':
    case 'stopped':
    case 'declined':
      return lines[0]?.words ?? lastStatus(shown) ?? 'Ready to deploy to live.'
  }
}

/** The build panel's title. It says Setting it up only while the builder lays out, so it never sits beside Ready to deploy to live. */
export function titleOf(stage: BuildStage, laid: Laid): string {
  switch (stage.kind) {
    case 'laying_out':
      return 'Setting it up…'
    case 'on':
      return `Set up. Version ${String(laid.version)}.`
    default:
      return `Set up as a draft. Version ${String(laid.version)}.`
  }
}

export interface Check {
  readonly ok: boolean
  readonly text: string
}

/** The checks the builder passed, from its log. The test run is Deploy to live's, and its words come from the deploy. */
export const checksOf = (shown: readonly BuildLineView[]): Check[] => shown.filter((line) => line.kind === 'check').map((line) => ({ ok: true, text: line.text }))

/** What the safety checker changed, which the card shows beside its face. */
export const notesOf = (shown: readonly BuildLineView[]): string[] => shown.filter((line) => line.kind === 'note').map((line) => line.text)

/** What the replay has shown: the blocks once the builder was adding them, and the yes once the safety checker's note says it added one. */
export interface Shown {
  readonly laid: boolean
  readonly yes: boolean
}

export function shownOf(log: readonly BuildLineView[], lines: readonly BuildLineView[], done: boolean): Shown {
  const laid = lines.length > 0 || done
  const noted = log.some((line) => line.kind === 'note')
  return { laid, yes: laid && (!noted || lines.some((line) => line.kind === 'note')) }
}

/**
 * The canvas while it is built. A block shows once the log says it was added, the yes once the safety checker's note says it added
 * one, ringed until the workflow is on.
 */
export function canvasOf(blocks: readonly N8nBlockView[], log: readonly BuildLineView[], shown: Shown, on: boolean): CanvasState {
  const noted = log.some((line) => line.kind === 'note')
  const nodes: Record<string, NodeState> = {}
  for (const block of blocks) {
    const added = block.kind === 'ask' && noted
    if (!shown.laid || (added && !shown.yes)) nodes[block.name] = 'off'
    else nodes[block.name] = added && !on ? 'added' : 'idle'
  }
  const edges: Record<string, EdgeState> = {}
  for (const block of blocks) {
    for (const exit of block.next) {
      const from = nodes[block.name] ?? 'off'
      const to = nodes[exit.to] ?? 'off'
      edges[edgeKey(block.name, exit.to)] = from === 'off' || to === 'off' ? 'off' : 'idle'
    }
  }
  return { nodes, edges }
}

export interface BuildLine {
  readonly stations: readonly Station[]
  /** The steps not shown yet. */
  readonly hidden: ReadonlySet<string>
  /** The step the safety checker added, ringed until the workflow is on. */
  readonly added: string | null
}

/**
 * The card's line while it builds: the workflow's steps from the schedule, hidden until the log adds them, the yes until the
 * safety checker's note. Nothing is ticked: the real test run is Deploy to live's, and its words come from the deploy.
 */
export function buildLine(stations: readonly Station[], log: readonly BuildLineView[], shown: Shown, on: boolean): BuildLine {
  const drawn = stations.map((station, index): Station => {
    const first = index === 0 ? { icon: 'schedule' as const } : {}
    return { ...station, ...first, state: 'todo', face: 'idle', under: null }
  })
  const gate = stations.find((station) => station.spot.at === 'gate')?.key ?? null
  const hidden = new Set(!shown.laid ? stations.map((station) => station.key) : !shown.yes && gate !== null ? [gate] : [])
  const noted = log.some((line) => line.kind === 'note')
  return { stations: drawn, hidden, added: on || !noted ? null : gate }
}
