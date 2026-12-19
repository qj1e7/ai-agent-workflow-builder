import { describe, expect, it } from 'vitest'
import type { StepState } from '../../ui/StepLine'
import { linkInto, reached, runIsOver } from './stage'

describe('the link into a step', () => {
  it('takes the state of the step it leads into', () => {
    const links: Record<StepState, string> = { todo: 'todo', now: 'flow', wait: 'wait', done: 'solid', err: 'stop', no: 'solid', skip: 'dead', notrun: 'todo' }
    for (const [state, link] of Object.entries(links)) expect(linkInto({ state: state as StepState })).toBe(link)
  })

  it('joins a step nobody was asked at solid, since the run did go that way', () => {
    expect(linkInto({ state: 'skip', notAsked: true })).toBe('solid')
  })
})

describe('which steps a run reached', () => {
  it('counts a step at work, waiting, done, stopped or declined, and not one skipped or not yet reached', () => {
    expect((['now', 'wait', 'done', 'err', 'no'] as const).every(reached)).toBe(true)
    expect((['todo', 'skip', 'notrun'] as const).some(reached)).toBe(false)
  })
})

describe('when a run is over', () => {
  it('is once it has an ending, and not while it works or waits', () => {
    expect(['succeeded', 'failed', 'rejected', 'expired', 'lost', 'skipped'].every((state) => runIsOver(state as never))).toBe(true)
    expect(['pending', 'working', 'proposed', 'awaiting_approval', 'acting'].some((state) => runIsOver(state as never))).toBe(false)
  })
})
