import type { StepState } from '../../ui/StepLine'
import type { Phase } from './runModel'

/** A link takes the state of the step it leads into: solid once done, dashes into the step at work or the gate that waits, red into a stop. The side panel's small run line draws them. */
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

/** A run is over once it has an ending. A step not reached by then did not run. */
const OVER: ReadonlySet<Phase['state']> = new Set(['succeeded', 'failed', 'rejected', 'expired', 'lost', 'skipped'])
export const runIsOver = (phase: Phase['state']): boolean => OVER.has(phase)
