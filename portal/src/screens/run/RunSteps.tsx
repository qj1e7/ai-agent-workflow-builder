import type { ReactNode } from 'react'
import { cx } from '../../ui/cx'
import { IconAlert, IconCheckCircle, IconChevronRight, IconX } from '../../ui/icons'
import { Pill, type PillTone } from '../../ui/Pill'
import { Tile, type TileTone } from '../../ui/Tile'
import { NOT_ASKED_SR, STEP_ICON, STEP_STATE_WORDS, type StepState } from '../../ui/StepLine'
import { UnderStep } from './RunLine'
import { PLANNER_ID, type Phase, type RunModel, type Station } from './runModel'
import { reached, runIsOver } from './stage'
import { failureText } from './support'
import { andList, type NameOf } from './words'
import styles from './RunSteps.module.css'

/** The agent a step is drawn under: the one that joined at an agent's step, the Approvers at the gate, the writer at the write. A step drawn from an n8n block, and the start, name nobody. */
export function actorOf(station: Station): string | null {
  switch (station.spot.at) {
    case 'agent':
      return station.agent?.display ?? null
    case 'gate':
      return 'Approver'
    case 'write':
      return 'Writer'
    default:
      return null
  }
}

interface Words {
  readonly pill: string
  readonly tone: PillTone
}

/** The state pill under a step: the run line's states, in the words a card has room for. A step a run that ended never reached did not run. */
export function pillOf(station: Station, over: boolean): Words {
  if (station.notAsked) return { pill: 'Not asked', tone: 'off' }
  switch (station.state) {
    case 'done':
      return { pill: 'Done', tone: 'ok' }
    case 'err':
      return { pill: 'Stopped', tone: 'bad' }
    case 'now':
      return { pill: 'Working', tone: 'run' }
    case 'wait':
      return { pill: 'Waiting', tone: 'wait' }
    case 'no':
      return { pill: 'Declined', tone: 'bad' }
    case 'skip':
      return { pill: 'Skipped', tone: 'off' }
    case 'notrun':
      return { pill: 'Did not run', tone: 'off' }
    case 'todo':
      return over ? { pill: 'Did not run', tone: 'off' } : { pill: 'Not yet', tone: 'off' }
  }
}

const TILE: Readonly<Partial<Record<StepState, TileTone>>> = { done: 'done', err: 'stop', no: 'stop', wait: 'wait' }

function Mark({ station }: { station: Station }) {
  const Picture = STEP_ICON[station.icon]
  switch (station.state) {
    case 'done':
      return <IconCheckCircle size={20} />
    case 'err':
      return <IconAlert size={20} />
    case 'no':
      return <IconX size={20} />
    default:
      return <Picture size={20} />
  }
}

/** What a step did, in a muted line: what it carries (a timer, tickets, who it was sent to), the stop's own words at the step that stopped, what a Read found, who approved. */
function lineOf(station: Station, stations: readonly Station[], model: RunModel, nameOf: NameOf, found: string | null): ReactNode {
  // A step passed with nobody asked says so on its pill, so its line doesn't say it again (principle 7).
  if (station.under?.kind === 'note' && station.notAsked) return null
  if (station.under) return <UnderStep under={station.under} small={false} />
  const { state } = station
  if (state === 'err' && model.phase.state === 'failed') return failureText(model.phase.message) || null
  if (state !== 'done') return null
  if (station.spot.at === 'gate' && model.approvedBy.length > 0) return `${andList(model.approvedBy.map(nameOf))} approved.`
  if (station.spot.at === 'agent' && found !== null && station.key === stations.findLast((other) => other.spot.at === 'agent' && other.state === 'done')?.key) return found
  const read = model.chat.findLast((item) => item.kind === 'read' && item.block === station.label)
  if (read?.kind === 'read') return read.line
  return null
}

/** The words a hand-off carries: what the step before it did. */
function passedOn(line: ReactNode): ReactNode {
  return typeof line === 'string' && line !== '' ? line : null
}

interface Hand {
  readonly from: string
  readonly to: string
  readonly said: ReactNode
}

/**
 * The hand-off drawn before step `index`, or null. Work passes from one agent to the next once the next step is reached, and the
 * Planner hands the run to the first agent that took it. A step nobody was asked at is passed too, since the run did go that way.
 */
function handBefore(stations: readonly Station[], index: number, plannerTookPart: boolean, lines: readonly ReactNode[]): Hand | null {
  const station = stations[index]
  const before = stations[index - 1]
  if (!station || !before) return null
  const to = actorOf(station)
  if (to === null || !(reached(station.state) || station.notAsked === true)) return null
  const from = actorOf(before)
  if (from !== null) return from === to ? null : { from, to, said: passedOn(lines[index - 1]) }
  if (!plannerTookPart || before.spot.at !== 'started' || to === 'Planner' || station.agent?.id === PLANNER_ID) return null
  return { from: 'Planner', to, said: before.label }
}

interface RunStepsProps {
  readonly stations: readonly Station[]
  readonly model: RunModel
  readonly nameOf: NameOf
  readonly phase: Phase['state']
  /** Whether the Planner took part in the run. When it did not, no hand-off starts from it. */
  readonly plannerTookPart: boolean
  /** The sentence the page says of what the run found, put under the last agent's step that is done, so the words are said from one place. */
  readonly found?: string | null
  /** The run's stage, the animated picture of these steps, drawn between the heading and the cards. Null where there is none. */
  readonly stage?: ReactNode
}

/**
 * A run's steps as Direction B's Steps list: one card for each step with its state, what it did and the agent at it, and a hand-off
 * between two agents' steps. It is built from the same stations as the run line, so the words and states are the line's, and it
 * fills in as the run's events arrive. A step the run stopped at is tinted red, and a step that did not run is dashed and muted.
 */
export function RunSteps({ stations, model, nameOf, phase, plannerTookPart, found = null, stage = null }: RunStepsProps) {
  const over = runIsOver(phase)
  const lines = stations.map((station) => lineOf(station, stations, model, nameOf, found))
  return (
    <section className={styles['steps']} aria-labelledby="run-steps-heading" data-run-steps>
      <h2 id="run-steps-heading">Steps</h2>
      {stage}
      <ol className={styles['list']} aria-label="Steps of this run">
        {stations.flatMap((station, index) => {
          const hand = handBefore(stations, index, plannerTookPart, lines)
          const words = pillOf(station, over)
          const actor = actorOf(station)
          const tone = TILE[station.state]
          const line = lines[index]
          const cards: ReactNode[] = []
          if (hand) {
            cards.push(
              <li key={`${station.key}:hand`} className={styles['hand']} data-hand={`${hand.from} to ${hand.to}`}>
                <span className={styles['chip']}>
                  <b>{hand.from}</b>
                  <IconChevronRight size={13} />
                  <b>{hand.to}</b>
                </span>
                {hand.said ? <span className={styles['said']}>{hand.said}</span> : null}
              </li>,
            )
          }
          cards.push(
            <li
              key={station.key}
              className={cx(styles['step'], styles[station.state])}
              data-state={station.state}
              data-agent={actor ?? undefined}
              data-not-asked={station.notAsked || undefined}
              aria-current={station.state === 'now' || station.state === 'wait' ? 'step' : undefined}
            >
              <Tile {...(tone ? { tone } : {})} className={styles['mark']}>
                <Mark station={station} />
              </Tile>
              <span className={styles['copy']}>
                <span className="visually-hidden">{station.notAsked ? NOT_ASKED_SR : STEP_STATE_WORDS[station.state]}</span>
                <b data-step-title>{station.label}</b>
                {line ? <span className={styles['line']} data-step-line>{line}</span> : null}
              </span>
              <span className={styles['state']}>
                {actor ? <span className={styles['agent']}>{actor}</span> : null}
                <Pill tone={words.tone}>{words.pill}</Pill>
              </span>
            </li>,
          )
          return cards
        })}
      </ol>
    </section>
  )
}
