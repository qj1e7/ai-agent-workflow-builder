import type { StepIcon, StepState } from '../../ui/StepLine'
import type { AgentRef, FaceState, Phase, Station, Under } from './runModel'

/** The stage is drawn for one line of up to this many steps. A longer line falls back to the plain step line (ADR 0052). */
export const MAX_STAGE_STEPS = 6

/** A link takes the state of the step it leads into: solid once done, dashes into the step at work or the gate that waits, red into a stop. */
export type Link = 'solid' | 'flow' | 'wait' | 'stop' | 'dead' | 'todo'

export const LINK_INTO: Readonly<Record<StepState, Link>> = {
  todo: 'todo',
  now: 'flow',
  wait: 'wait',
  done: 'solid',
  err: 'stop',
  no: 'solid',
  skip: 'dead',
  notrun: 'todo',
}

/** The link into a step: a step nobody was asked at is joined solid, since the run did go that way (ADR 0070). */
export const linkInto = (step: { readonly state: StepState; readonly notAsked?: boolean }): Link => (step.notAsked ? 'solid' : LINK_INTO[step.state])

/** A step the run has reached: at work, waiting, done, stopped or declined. A skipped step was never reached. */
const REACHED: ReadonlySet<StepState> = new Set(['now', 'wait', 'done', 'err', 'no'])
export const reached = (state: StepState): boolean => REACHED.has(state)

/**
 * A wire: the track between two steps, or the Planner's hand-off to an agent (violet) or to the gate (amber). A wire to a step not
 * reached is dashed, and nothing rides it.
 */
export type WireKind = 'track' | 'ai' | 'gate' | 'todo'

export interface Wire {
  /** "track:2" joins step 1 to step 2. "plan:2" is the Planner's wire to step 2. */
  readonly id: string
  readonly kind: WireKind
  readonly from: 'planner' | number
  readonly to: number
}

export interface StageNode {
  readonly key: string
  readonly label: string
  readonly state: StepState
  readonly notAsked?: true
  /** An agent's face, or the step's icon when no agent is at the step. */
  readonly picture: 'face' | 'icon'
  readonly agent: AgentRef | null
  readonly face: FaceState
  readonly icon: StepIcon
  readonly gate: boolean
  readonly under: Under | null
}

export interface StageModel {
  readonly nodes: readonly StageNode[]
  readonly wires: readonly Wire[]
}

/**
 * The Planner's face follows the run's own state, the one its pill says: at work while the run goes, up with a clock while the gate
 * waits, smiling only when the run succeeded, and frowning when it stopped. A run that was declined, expired, lost or skipped is neither.
 */
export function plannerFaceOf(phase: Phase['state'], tookPart: boolean): FaceState {
  // A run the Planner had no part in, such as Run now on a workflow of n8n blocks, gives its face nothing to show: a tick or a cross there would be a claim about steps it never took.
  if (!tookPart) return 'idle'
  switch (phase) {
    case 'pending':
    case 'working':
    case 'proposed':
    case 'acting':
      return 'thinking'
    case 'awaiting_approval':
      return 'waiting'
    case 'succeeded':
      return 'success'
    case 'failed':
      return 'error'
    default:
      return 'idle'
  }
}

function wireOf(station: Station, index: number): Wire | null {
  if (station.state === 'skip' || index === 0) return null
  const gate = station.spot.at === 'gate'
  const agent = station.spot.at === 'agent' && station.agent !== null && station.agent.id !== 'planner'
  if (!gate && !agent) return null
  const kind: WireKind = !reached(station.state) ? 'todo' : gate ? 'gate' : 'ai'
  return { id: `plan:${index}`, kind, from: 'planner', to: index }
}

/**
 * The stage for a run line, or null when the line is empty or too long and the plain step line draws it. A run the Planner took no part
 * in has no wires from it, since it handed nothing on.
 */
export function stageOf(stations: readonly Station[], plannerTookPart = true): StageModel | null {
  if (stations.length === 0 || stations.length > MAX_STAGE_STEPS) return null
  const nodes = stations.map(
    (station): StageNode => ({
      key: station.key,
      label: station.label,
      state: station.state,
      ...(station.notAsked ? { notAsked: true as const } : {}),
      picture: station.spot.at === 'agent' && station.agent !== null ? 'face' : 'icon',
      agent: station.agent,
      face: station.face,
      icon: station.icon,
      gate: station.spot.at === 'gate',
      under: station.under,
    }),
  )
  const wires = stations.flatMap((station, index): Wire[] => {
    if (index === 0) return []
    const track: Wire = { id: `track:${index}`, kind: reached(station.state) || station.notAsked === true ? 'track' : 'todo', from: index - 1, to: index }
    const plan = plannerTookPart ? wireOf(station, index) : null
    return plan ? [track, plan] : [track]
  })
  return { nodes, wires }
}

/** What the work leaves, and so the picture on the token that carries it to the next step: a schedule or a person that started the run, a read, a gate's yes, a write. The Planner's brief is its own. */
export type Carried = StepIcon | 'brief'

/** The colour a hand-off is drawn in: the work in blue, the Planner's brief in violet, and anything going to or from the gate in amber. */
export type Tone = 'run' | 'ai' | 'wait'

export function carriedBy(stage: StageModel, wire: Wire): Carried {
  if (wire.from === 'planner') return 'brief'
  return stage.nodes[wire.from]?.icon ?? 'read'
}

export function toneOf(stage: StageModel, wire: Wire): Tone {
  if (wire.from === 'planner') return wire.kind === 'gate' ? 'wait' : 'ai'
  return stage.nodes[wire.to]?.gate ? 'wait' : 'run'
}

/** A run is over once it has an ending. Until then Replay would play over work that is still going. */
const OVER: ReadonlySet<Phase['state']> = new Set(['succeeded', 'failed', 'rejected', 'expired', 'lost', 'skipped'])
export const runIsOver = (phase: Phase['state']): boolean => OVER.has(phase)

/**
 * What the stage plays for one step, in seconds after it starts. A hand-off is the work riding the line into the step, and the Planner's
 * brief riding its own line with it. The step then closes, in green or red, when it is done or stops. A step that is at work or waiting
 * lands in its live state, which holds for as long as it lasts: the plays hold only what happens once.
 */
export interface Play {
  /** One per play, so a step that changes again, or a Replay, starts fresh and nothing that played before is left over. */
  readonly key: string
  readonly node: string
  /** The state the step was in when this played. A play is dropped as soon as the step leaves it. */
  readonly state: StepState
  /** The wires ridden into the step: its track, then the Planner's line. Empty when the step was already at work. */
  readonly hands: readonly string[]
  /** When the hand-off leaves. */
  readonly delay: number
  /** When the work is in the step, after the ride. Null when no work was handed on. */
  readonly arrive: number | null
  /** When the ring starts to close, for a step that is done or stopped. Between `arrive` and `close` the step shows it is at work. */
  readonly close: number | null
}

/** The time a hand-off takes, token and line together. */
export const TRAVEL = 0.6
/** When a step ends as the page hears of it, its ring closes this long after the work arrives. */
const CLOSE_AFTER = 0.05
/** The ring takes as long to close as the sketch's one-off reactions (--dur-success), and the tick follows. */
export const CLOSE = 0.56
export const TICK_AFTER = 0.35

/** The stage plays once when it opens, in about five seconds however many steps there are: a step works for less time when there are more. */
const OPENING = 5.5
const FIRST_STEP_CLOSES = 0.2
const FIRST_HAND_OFF = 0.8
const PERIOD_MAX = 1.2
/** After the last step's work: its ring closing and the tick. */
const SETTLE = CLOSE + 0.2

const AT_WORK: ReadonlySet<StepState> = new Set(['now', 'wait'])
const closes = (state: StepState): boolean => state === 'done' || state === 'err'

function handsInto(stage: StageModel, index: number): string[] {
  return stage.wires.filter((wire) => wire.to === index && wire.kind !== 'todo').map((wire) => wire.id)
}

/**
 * The plays when the stage opens: every hand-off the run reached, in order, into a stop or a declined gate too, each with the Planner's
 * line into the same step. Or, with `before`, the plays for the steps whose state changed since. Work is handed into a step that is
 * newly at work, waiting or done, a retry's flow into the step again included. A step that was already at work just closes or stops. A stop
 * and a decline that just happened are not handed anything, since nothing was handed on.
 */
export function playsOf(stage: StageModel, before: Readonly<Record<string, StepState>> | null, epoch: number): Play[] {
  const opening = before === null
  const reachedAfter = stage.nodes.filter((node, index) => index > 0 && reached(node.state)).length
  const period = Math.min(PERIOD_MAX, (OPENING - FIRST_HAND_OFF - SETTLE) / Math.max(1, reachedAfter))
  // Each ring closes as the work leaves for the next step.
  const work = opening ? period - TRAVEL : CLOSE_AFTER
  let leave = 0
  return stage.nodes.flatMap((node, index): Play[] => {
    const prior = before?.[node.key]
    if (!opening && prior === node.state) return []
    const key = `${node.key}:${node.state}:${epoch}`
    if (index === 0) {
      if (!closes(node.state)) return []
      return [{ key, node: node.key, state: node.state, hands: [], delay: 0, arrive: null, close: opening ? FIRST_STEP_CLOSES : 0 }]
    }
    const handed = opening ? reached(node.state) : (node.state === 'now' || node.state === 'wait' || node.state === 'done') && !AT_WORK.has(prior ?? 'todo')
    const hands = handed ? handsInto(stage, index) : []
    const delay = opening && hands.length > 0 ? FIRST_HAND_OFF + leave++ * period : 0
    const arrive = hands.length > 0 ? delay + TRAVEL : null
    const close = !closes(node.state) ? null : arrive === null ? 0 : arrive + work
    if (arrive === null && close === null) return []
    return [{ key, node: node.key, state: node.state, hands, delay, arrive, close }]
  })
}

/** When one green light may cross the whole line: once everything just played has closed. */
export function lightAfter(plays: readonly Play[]): number {
  return Math.max(0.3, ...plays.map((play) => (play.close ?? play.arrive ?? 0) + CLOSE))
}

/** Where the stopped step sits across the stage, as a share of its width: the middle of its column. Null when no step stopped or the stage is not drawn. */
export function stoppedAt(stations: readonly Station[]): number | null {
  if (stageOf(stations) === null) return null
  const index = stations.findIndex((station) => station.state === 'err')
  return index < 0 ? null : (index + 0.5) / stations.length
}

const HUB = 112
const RISE = 44
const NODE_MAX = 84
const NODE_MIN = 52
const COLUMN_PAD = 20

/** A line, and the arrowhead on it, ends this far short of a step, clear of its halo. */
const GAP = 12
const HEAD = 7
const HEAD_WIDE = 6
/** The Planner's lines leave from just under its name, a little to the side of its centre, and turn one rounded corner. */
const LEAVE_Y = HUB - 17
const LEAVE_SIDE = 9
const BEND_Y = HUB + 4
const CORNER = 12
const FLOW_PITCH = 22

export interface Box {
  readonly x: number
  readonly y: number
  readonly width: number
  readonly height: number
}

export interface Geometry {
  readonly columns: readonly number[]
  readonly planner: { readonly x: number; readonly y: number }
  readonly node: number
  readonly centreY: number
  readonly hubHeight: number
  readonly rise: number
  readonly height: number
  /** The line between step `to - 1` and step `to`: from one circle's edge to 12 px short of the next. */
  readonly track: (to: number) => string
  /** The path a hand-off rides on the track, from one circle's centre to the next, under the circles. */
  readonly trackRide: (to: number) => string
  /** What shows of that ride. */
  readonly trackShows: (to: number) => Box
  /** The arrowhead at the end of the track. */
  readonly trackHead: (to: number) => string
  /** The small arrows that flow into a step at work, and where they show. */
  readonly flow: (to: number) => { readonly d: string; readonly shows: Box }
  /** The Planner's line down into step `to`: out from under its name, one rounded corner, then straight down. */
  readonly plan: (to: number) => string
  readonly planRide: (to: number) => string
  readonly planShows: Box
  readonly planHead: (to: number) => string
  /** The whole line, first step to last, for the one light that crosses it. */
  readonly span: string
}

/** Where the parts sit for `count` steps in a stage `width` px wide. The same numbers place the wires and the steps. */
export function geometryOf(count: number, width: number): Geometry {
  const column = width / Math.max(count, 1)
  const columns = Array.from({ length: count }, (_, index) => (index + 0.5) * column)
  const node = Math.max(NODE_MIN, Math.min(NODE_MAX, Math.floor(column - COLUMN_PAD)))
  const centreY = HUB + RISE + node / 2
  const planner = { x: width / 2, y: HUB }
  const top = centreY - node / 2
  const r = (value: number) => Math.round(value * 10) / 10
  const at = (index: number) => columns[index] ?? 0
  const trackFrom = (to: number) => at(to - 1) + node / 2
  const trackTip = (to: number) => Math.max(trackFrom(to), at(to) - node / 2 - GAP)
  const planEnd = top - GAP
  /** Down from the Planner, across, and down into the step. A step nearly under the Planner gets a smaller corner, and one right under it a straight line. */
  const planTo = (to: number, endY: number) => {
    const x = at(to)
    const out = x - planner.x
    const x0 = planner.x + Math.max(-LEAVE_SIDE, Math.min(LEAVE_SIDE, out))
    const run = x - x0
    if (Math.abs(run) < 0.5) return `M${r(x0)} ${LEAVE_Y}V${endY}`
    const side = Math.sign(run)
    const corner = Math.min(CORNER, Math.abs(run) / 2)
    return `M${r(x0)} ${LEAVE_Y}V${BEND_Y - corner}Q${r(x0)} ${BEND_Y} ${r(x0 + corner * side)} ${BEND_Y}H${r(x - corner * side)}Q${r(x)} ${BEND_Y} ${r(x)} ${BEND_Y + corner}V${endY}`
  }
  return {
    columns,
    planner,
    node,
    centreY,
    hubHeight: HUB,
    rise: RISE,
    height: centreY + node / 2,
    track: (to) => `M${r(trackFrom(to))} ${centreY}H${r(trackTip(to))}`,
    trackRide: (to) => `M${r(at(to - 1))} ${centreY}H${r(at(to))}`,
    trackShows: (to) => ({ x: r(trackFrom(to)), y: centreY - 6, width: r(trackTip(to) - trackFrom(to)), height: 12 }),
    trackHead: (to) => {
      const tip = trackTip(to)
      return `M${r(tip - HEAD)} ${centreY - HEAD_WIDE}L${r(tip)} ${centreY}L${r(tip - HEAD)} ${centreY + HEAD_WIDE}`
    },
    flow: (to) => {
      const from = trackFrom(to)
      const tip = trackTip(to)
      const arrows = Math.max(0, Math.ceil((tip - from) / FLOW_PITCH) + 1)
      const d = Array.from({ length: arrows }, (_, index) => `M${r(from - FLOW_PITCH + index * FLOW_PITCH)} ${centreY - 5}l5 5-5 5`).join('')
      return { d, shows: { x: r(from + 6), y: centreY - 9, width: Math.max(0, r(tip - GAP - from - 6)), height: 18 } }
    },
    plan: (to) => planTo(to, planEnd),
    planRide: (to) => planTo(to, centreY),
    planShows: { x: 0, y: LEAVE_Y - 2, width, height: planEnd - LEAVE_Y + 3.5 },
    planHead: (to) => `M${r(at(to) - HEAD_WIDE)} ${planEnd - HEAD}L${r(at(to))} ${planEnd}L${r(at(to) + HEAD_WIDE)} ${planEnd - HEAD}`,
    span: `M${r(at(0))} ${centreY}H${r(at(count - 1))}`,
  }
}
