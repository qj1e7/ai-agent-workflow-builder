import { useEffect, useId, useState, type CSSProperties } from 'react'
import { AgentFace, type FaceState } from '../../ui/AgentFace'
import { Button } from '../../ui/Button'
import { cx } from '../../ui/cx'
import { IconBrief, IconCheck, IconClock, IconPlay, IconReplay, IconTag, IconTicket, IconX, type Icon } from '../../ui/icons'
import { usePauseUnseen } from '../../ui/loops'
import { motionAllowed } from '../../ui/motion'
import { NOT_ASKED_SR, STEP_ICON, STEP_STATE_WORDS } from '../../ui/StepLine'
import { RunLine, UnderStep } from './RunLine'
import type { StepState } from '../../ui/StepLine'
import type { Phase, Station } from './runModel'
import {
  carriedBy,
  geometryOf,
  lightAfter,
  linkInto,
  plannerFaceOf,
  playsOf,
  runIsOver,
  stageOf,
  TICK_AFTER,
  toneOf,
  TRAVEL,
  type Carried,
  type Geometry,
  type Play,
  type StageModel,
  type StageNode,
  type Wire,
} from './stage'
import styles from './RunStage.module.css'

/** Until the stage is measured, and where nothing can be: a width a normal window gives it. */
const FIRST_WIDTH = 900

function useWidth() {
  const [node, setNode] = useState<HTMLDivElement | null>(null)
  const [width, setWidth] = useState(FIRST_WIDTH)
  useEffect(() => {
    if (!node) return undefined
    const measure = () => setWidth(node.clientWidth || FIRST_WIDTH)
    measure()
    if (typeof ResizeObserver !== 'function') return undefined
    const watch = new ResizeObserver(measure)
    watch.observe(node)
    return () => watch.disconnect()
  }, [node])
  return [width, setNode] as const
}

/** A value that shows `before` until `seconds` have passed, so a face or a tick lands when the ring closes and not at the start. */
function useAfter<T>(value: T, seconds: number, before: T): T {
  const [shown, setShown] = useState<T>(seconds > 0 ? before : value)
  useEffect(() => {
    if (seconds <= 0) return undefined
    const timer = setTimeout(() => setShown(value), seconds * 1000)
    return () => clearTimeout(timer)
  }, [value, seconds])
  return seconds > 0 ? shown : value
}

/** What the stage last drew: the plays that are still its own, so a step reached since plays and the rest holds still. */
interface Seen {
  readonly sig: string
  readonly states: Readonly<Record<string, StepState>>
  readonly phase: Phase['state']
  /** Counts every change and every Replay, so each play has a key of its own. */
  readonly epoch: number
  /** Counts the Replays, which draw every step afresh. */
  readonly run: number
  readonly opening: boolean
  readonly plays: readonly Play[]
  /** How many times each step has played. Its parity picks which of two identical keyframes a step uses, so a step restarts without being drawn again. */
  readonly beats: Readonly<Record<string, number>>
  /** The one green light across the line, when the run succeeded while the page watched. */
  readonly light: { readonly key: string; readonly delay: number } | null
}

const statesOf = (stations: readonly Station[]): Record<string, StepState> => Object.fromEntries(stations.map((station) => [station.key, station.state]))
const sigOf = (stations: readonly Station[], phase: Phase['state']): string => `${phase}|${stations.map((station) => `${station.key}:${station.state}`).join('|')}`

function seenOf(stations: readonly Station[], stage: StageModel | null, phase: Phase['state'], before: Seen | null, replay = false): Seen {
  const states = statesOf(stations)
  const epoch = (before?.epoch ?? 0) + 1
  const fresh = stage ? playsOf(stage, replay || before === null ? null : before.states, epoch) : []
  const beats = { ...before?.beats }
  for (const play of fresh) beats[play.node] = (beats[play.node] ?? 0) + 1
  const kept = before && !replay ? before.plays.filter((play) => states[play.node] === play.state && !fresh.some((next) => next.node === play.node)) : []
  const finished = before !== null && !replay && !runIsOver(before.phase) && phase === 'succeeded'
  return {
    sig: sigOf(stations, phase),
    states,
    phase,
    epoch,
    run: (before?.run ?? 0) + (replay ? 1 : 0),
    opening: before === null || replay,
    plays: [...kept, ...fresh],
    beats,
    light: replay ? null : finished ? { key: `light:${String(epoch)}`, delay: lightAfter(fresh) } : (before?.light ?? null),
  }
}

function Badge({ state }: { state: StepState }) {
  if (state === 'done') return <IconCheck />
  if (state === 'err') return <IconX />
  return null
}

/** The sketch's face size in a step's circle, kept inside the ring in a narrow stage. */
const FACE = 58

/** The picture on a token comes from what the work leaves behind it. */
const TOKEN_ICON: Readonly<Record<Carried, Icon>> = { schedule: IconClock, person: IconPlay, read: IconTag, gate: IconCheck, write: IconTicket, brief: IconBrief }

/** The Planner. Once the run is over, its face lands on the ending after the steps have played, as the steps' faces do. */
function Hub({ face, after }: { face: FaceState; after: number }) {
  const shown = useAfter<FaceState>(face, after, 'idle')
  return (
    <div className={styles['hub']}>
      <AgentFace id="planner" display="Planner" size={FACE} state={shown} />
      <p className={styles['hubWho']}>Planner</p>
    </div>
  )
}

const seconds = (value: number): string => `${value.toFixed(2)}s`

/** The ring round a step, drawn for its shape: the dashes of a step not reached, the colour it is at, the arc that turns while it works, and the ring that closes. */
function Ring({ size, gate }: { size: number; gate: boolean }) {
  const shape = (className: string, extra?: { pathLength: number }) =>
    gate ? <rect className={className} x={1.5} y={1.5} width={size - 3} height={size - 3} rx={14.5} {...extra} /> : <circle className={className} cx={size / 2} cy={size / 2} r={size / 2 - 1.5} {...extra} />
  return (
    <svg className={styles['ring']} viewBox={`0 0 ${String(size)} ${String(size)}`} focusable="false">
      {shape(styles['dash'] ?? '')}
      <g className={styles['work']}>
        {shape(styles['live'] ?? '')}
        {shape(styles['spin'] ?? '', { pathLength: 100 })}
      </g>
      {shape(styles['close'] ?? '', { pathLength: 100 })}
    </svg>
  )
}

interface NodeProps {
  readonly node: StageNode
  readonly size: number
  readonly play: Play | null
  readonly beat: number
  readonly moving: boolean
  /** Why the run stopped, under the step it stopped at. */
  readonly stopNote: string | null
}

/** A face lands in the state the step is in as the work reaches it, and a done or stopped step smiles or frowns once its ring has closed. */
function faceDelay(play: Play | null, state: StepState): number {
  if (!play) return 0
  if (state === 'done' || state === 'err') return (play.close ?? 0) + TICK_AFTER
  return state === 'now' ? (play.arrive ?? 0) : 0
}

function Node({ node, size, play, beat, moving, stopNote }: NodeProps) {
  const Picture = STEP_ICON[node.icon]
  const mark = node.state === 'done' || node.state === 'err'
  const face = useAfter<FaceState>(node.face, moving ? faceDelay(play, node.state) : 0, 'idle')
  const times = play ? ({ '--arrive': seconds(play.arrive ?? 0), '--close': seconds(play.close ?? 0), '--work': seconds(Math.max(0, (play.close ?? 0) - (play.arrive ?? 0))), '--tick': seconds((play.close ?? 0) + TICK_AFTER) } as CSSProperties) : undefined
  const fx = play?.key ?? 'rest'
  return (
    <li
      className={cx(styles['st'], styles[node.state], node.gate && styles['gate'])}
      data-state={node.state}
      aria-current={node.state === 'now' || node.state === 'wait' ? 'step' : undefined}
      data-play={play?.key}
      data-hand={(play && play.hands.length > 0) || undefined}
      data-arrive={(play && play.arrive !== null) || undefined}
      data-close={(play && play.close !== null) || undefined}
      data-beat={play ? beat % 2 : undefined}
      style={times}
    >
      <span className={styles['node']}>
        <span className={styles['fx']} key={fx} aria-hidden="true">
          <span className={styles['tint']} />
          <span className={styles['halo']} />
          <Ring size={size} gate={node.gate} />
          {moving && node.state === 'wait' ? <span className={styles['pulse']} data-ring /> : null}
          <span className={styles['ripple']} />
        </span>
        <span className={styles['picture']}>{node.picture === 'face' && node.agent ? <AgentFace id={node.agent.id} display={node.agent.display} size={Math.min(FACE, size - 16)} state={face} /> : <Picture />}</span>
        {mark && node.picture !== 'face' ? (
          <span className={styles['badge']} key={`badge:${fx}`}>
            <Badge state={node.state} />
          </span>
        ) : null}
      </span>
      {/* The state is for a screen reader, in the step line's words, first as the step line has it. The pill and the shapes say it on screen, and a timer says a step is at work. */}
      <span className="visually-hidden">{node.notAsked ? NOT_ASKED_SR : STEP_STATE_WORDS[node.state]}</span>
      <span className={styles['name']}>{node.label}</span>
      {node.under ? (
        <span className={styles['under']}>
          <UnderStep under={node.under} small={false} />
        </span>
      ) : node.state === 'err' && stopNote ? (
        <span className={cx(styles['under'], styles['why'])}>{stopNote}</span>
      ) : null}
    </li>
  )
}

interface WireProps {
  readonly wire: Wire
  readonly stage: StageModel
  readonly geometry: Geometry
  /** The play of the step this wire leads into, when it rides this wire. */
  readonly play: Play | null
  readonly moving: boolean
  readonly clip: string
}

/**
 * A wire: its line, always with an arrowhead in its own colour. When the work rides it, the line fills behind the token at the same pace,
 * and a step at work or waiting has small arrows flowing into it.
 */
function WireDraw({ wire, stage, geometry, play, moving, clip }: WireProps) {
  const planner = wire.from === 'planner'
  const into = stage.nodes[wire.to]
  const line = planner ? geometry.plan(wire.to) : geometry.track(wire.to)
  const head = planner ? geometry.planHead(wire.to) : geometry.trackHead(wire.to)
  const ridden = moving && play !== null && play.hands.includes(wire.id)
  // Arrows flow into a step for as long as it is at work or waits, and for the moment it works while the stage plays a step that has ended.
  const worked = ridden && !planner && play.close !== null
  const flowing = moving && !planner && (into?.state === 'now' || into?.state === 'wait' || worked)
  const flow = flowing ? geometry.flow(wire.to) : null
  const shows = planner ? geometry.planShows : geometry.trackShows(wire.to)
  return (
    <g
      className={cx(styles['wire'], planner && styles[wire.kind], ridden && styles['ridden'])}
      data-link={planner ? undefined : into ? linkInto(into) : 'todo'}
      data-hand={planner ? wire.kind : undefined}
      data-worked={worked || undefined}
      style={ridden && play ? ({ '--arrive': seconds(play.arrive ?? 0), '--work': seconds((play.close ?? 0) - (play.arrive ?? 0)), '--tone': toneOf(stage, wire) === 'wait' ? 'var(--wait-line)' : 'var(--run)' } as CSSProperties) : undefined}
    >
      {ridden ? (
        <g className={styles['ghost']}>
          <path d={line} />
          <path d={head} />
        </g>
      ) : null}
      <path className={styles['line']} d={line} />
      <path className={styles['head']} d={head} />
      {flow ? (
        <g className={styles['flowing']}>
          <clipPath id={`${clip}f`}>
            <rect {...flow.shows} />
          </clipPath>
          <g clipPath={`url(#${clip}f)`}>
            <path className={styles['march']} d={flow.d} />
          </g>
        </g>
      ) : null}
      {ridden && play ? (
        <g key={`${play.key}:${wire.id}`}>
          <clipPath id={`${clip}r`}>
            <rect {...shows} />
          </clipPath>
          <g clipPath={`url(#${clip}r)`}>
            <path
              className={styles['fill']}
              data-tone={toneOf(stage, wire)}
              pathLength={100}
              d={planner ? geometry.planRide(wire.to) : geometry.trackRide(wire.to)}
              style={{ '--dl': seconds(play.delay) } as CSSProperties}
            />
          </g>
        </g>
      ) : null}
    </g>
  )
}

interface RunStageProps {
  /** The run's own state, the one its pill says. The Planner's face follows it. */
  readonly phase: Phase['state']
  /** Whether the Planner took part in the run. When it did not, its face shows no state and no line leaves it, so it claims no work it never did. Defaults to true. */
  readonly plannerTookPart?: boolean
  /** One sentence under the stopped step. The run page leaves it out, since the AI troubleshooter's card under the stage says why. */
  readonly stopNote?: string | null
  readonly stations: readonly Station[]
  /** The step the run reached while the page watched. The plain step line, when the stage falls back to it, lands it. */
  readonly arrivedLive: string | null
}

/**
 * The live activity view as a light stage (ADR 0052): the Planner above one line of up to six steps, the agents' faces on their steps,
 * and the work seen moving. A token carries it from one step into the next with the line filling behind it, and the Planner's brief goes
 * down its own line. A step at work keeps a ring turning and arrows flowing in, a gate that waits does the same in amber, a done step
 * closes its ring in green and a stop shakes once in red. A longer line falls back to the plain step line. Every part comes from the run
 * line, which comes from the run's events. It plays once when it opens, in about five seconds, Replay plays it again once the run is over,
 * and after that only what changed moves. With reduced motion nothing moves and the same words and shapes say the same.
 */
export function RunStage({ stations, arrivedLive, phase, stopNote, plannerTookPart = true }: RunStageProps) {
  const stage = stageOf(stations, plannerTookPart)
  const sig = sigOf(stations, phase)
  const [seen, setSeen] = useState<Seen>(() => seenOf(stations, stage, phase, null))
  if (seen.sig !== sig) setSeen(seenOf(stations, stage, phase, seen))
  const [width, measure] = useWidth()
  const pauseUnseen = usePauseUnseen()
  const moving = motionAllowed()
  const base = useId().replace(/:/g, '')
  if (!stage) return <RunLine stations={stations} arrivedLive={arrivedLive} settled={null} />
  const geometry = geometryOf(stage.nodes.length, width)
  const playOf = (key: string): Play | null => (moving ? (seen.plays.find((play) => play.node === key) ?? null) : null)
  const ridden = stage.wires.flatMap((wire) => {
    const play = playOf(stage.nodes[wire.to]?.key ?? '')
    return play?.hands.includes(wire.id) ? [{ wire, play }] : []
  })
  return (
    <div className={styles['wrap']} ref={pauseUnseen}>
      {moving && runIsOver(phase) ? (
        <div className={styles['replay']}>
          <Button icon={IconReplay} onClick={() => setSeen(seenOf(stations, stage, phase, seen, true))}>
            Replay
          </Button>
        </div>
      ) : null}
      <div
        className={styles['stage']}
        ref={measure}
        style={{ '--hub': `${geometry.hubHeight}px`, '--rise': `${geometry.rise}px`, '--node': `${geometry.node}px`, '--n': stage.nodes.length, '--travel': seconds(TRAVEL) } as CSSProperties}
        data-stage
        data-opening={(moving && seen.opening) || undefined}
        data-moving={moving || undefined}
      >
        <svg className={styles['wires']} width={width} height={geometry.height} aria-hidden="true" focusable="false">
          {stage.wires.map((wire) => (
            <WireDraw key={`${wire.id}:${String(seen.run)}`} wire={wire} stage={stage} geometry={geometry} play={playOf(stage.nodes[wire.to]?.key ?? '')} moving={moving} clip={`${base}${wire.id.replace(':', '')}`} />
          ))}
          {moving && seen.light ? <path key={seen.light.key} className={styles['light']} d={geometry.span} pathLength={100} style={{ '--dl': seconds(seen.light.delay) } as CSSProperties} /> : null}
        </svg>
        <div className={styles['rides']} aria-hidden="true">
          {ridden.map(({ wire, play }) => {
            const Carrying = TOKEN_ICON[carriedBy(stage, wire)]
            const path = wire.from === 'planner' ? geometry.planRide(wire.to) : geometry.trackRide(wire.to)
            return (
              <span key={`${play.key}:${wire.id}`} className={styles['token']} data-glow={wire.id} data-tone={toneOf(stage, wire)} style={{ offsetPath: `path('${path}')`, '--dl': seconds(play.delay) } as CSSProperties}>
                <Carrying size={18} />
              </span>
            )
          })}
        </div>
        <Hub key={seen.run} face={plannerFaceOf(phase, plannerTookPart)} after={moving && seen.opening && runIsOver(phase) ? lightAfter(seen.plays) : 0} />
        <ol className={styles['steps']} aria-label="Steps of this run">
          {stage.nodes.map((node) => (
            <Node key={`${node.key}:${String(seen.run)}`} node={node} size={geometry.node} play={playOf(node.key)} beat={seen.beats[node.key] ?? 0} moving={moving} stopNote={stopNote ?? null} />
          ))}
        </ol>
      </div>
    </div>
  )
}
