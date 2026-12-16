import type { UseCaseView } from '../../api/types'
import type { StepIcon, StepState } from '../../ui/StepLine'
import { emptyModel, foldWire, planOf, stationsOf, TEST_STOPS_HERE, type AgentRef, type BlocksRan } from '../run/runModel'
import { stageFactsOf, stageWords, type StageFacts } from '../run/words'
import { templateLine, type GateTag } from './line'
import { lineWhen } from './times'

/** A run as the page has read it: its events, from the endpoint the run page uses. */
export interface FlowRun {
  readonly runId: string
  readonly events: readonly unknown[]
  readonly startedAt: string
  /** Where the run stands, as the runs list says it, with why it stopped. When absent, the events say it. */
  readonly stage?: StageFacts
  /** Which of its blocks ran. Once n8n's own record is in, it alone says which steps ran. */
  readonly ran?: BlocksRan | null
}

export interface FlowStep {
  readonly key: string
  readonly label: string
  readonly icon: StepIcon
  readonly agent: AgentRef | null
  /** What the step can touch, in a few words. */
  readonly tag: string
  /** Where the latest run left the step. Null when no run is drawn: nothing is guessed. */
  readonly state: StepState | null
}

export interface FlowNote {
  readonly key: string
  /** Quiet for the Ask step a test run stops at by design. */
  readonly tone: 'err' | 'wait' | 'quiet'
  readonly text: string
}

export interface Flow {
  readonly steps: readonly FlowStep[]
  readonly note: FlowNote | null
  /** "last run Mon 14 Dec", after the heading. Null when no run is drawn. */
  readonly ranWhen: string | null
}

/** The heading's time, in the sketch's words: "last run today 8:00", or "last run Mon 14 Dec" for an earlier day. */
export function ranWords(startedAt: string, now: Date): string {
  return `last run ${lineWhen(startedAt, now).replace(/^Today /, 'today ')}`
}

/**
 * The workflow's designed steps, coloured by the latest run when there is one. Names, tags and agents come from the workflow, the
 * states from the run's events, folded as the run page folds them, or, once n8n's own record of the ended run is in, from that record, so a
 * block it never ran reads Not run. A step the run did not reach reads as not reached, and one it skipped as skipped. A run with no events draws no state: nothing is guessed.
 */
export function flowOf(useCase: Pick<UseCaseView, 'schedule' | 'plan' | 'blocks' | 'agents' | 'template'>, run: FlowRun | null, now: Date, gateTag?: GateTag): Flow {
  const designed = templateLine(useCase, gateTag)
  const tagOf = (station: (typeof designed)[number]) => (station.under?.kind === 'note' ? station.under.text : '')
  if (run === null || run.events.length === 0) {
    return { steps: designed.map((station) => ({ key: station.key, label: station.label, icon: station.icon, agent: station.agent, tag: tagOf(station), state: null })), note: null, ranWhen: null }
  }
  const model = foldWire(emptyModel, run.events, run.runId)
  const stations = stationsOf(model, planOf(useCase), '', run.ran ?? null)
  const reached = new Map(stations.map((station) => [station.key, station.state]))
  const steps = designed.map(
    (station): FlowStep => {
      const state = reached.get(station.key) ?? 'todo'
      return { key: station.key, label: station.label, icon: station.icon, agent: station.agent, tag: tagOf(station), state }
    },
  )
  const at = steps.find((step) => step.state === 'err' || step.state === 'wait')
  const testStop = stations.find((station) => station.under?.kind === 'note' && station.under.text === TEST_STOPS_HERE)
  const note: FlowNote | null = at
    ? { key: at.key, tone: at.state === 'err' ? 'err' : 'wait', text: stageWords(run.stage ?? stageFactsOf(model), (id) => id) }
    : testStop
      ? { key: testStop.key, tone: 'quiet', text: TEST_STOPS_HERE }
      : null
  return { steps, note, ranWhen: ranWords(run.startedAt, now) }
}
