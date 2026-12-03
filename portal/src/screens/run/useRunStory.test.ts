import { describe, expect, it } from 'vitest'
import { runId } from '../../stream/brand'
import { parseEvent, type RunEvent } from '../../stream/parse'
import { emptyModel, foldAll } from './runModel'
import { storyOf } from './useRunStory'
import { runPill, stageWords } from './words'

function event(seq: number, kind: string, data: Record<string, unknown>): RunEvent {
  const result = parseEvent({ run_id: 'run_1', seq, ts: '2026-12-03T02:35:46Z', actor: { kind: 'platform', id: 'platform', display: 'Platform' }, summary: '', kind, data }, runId('run_1'))
  if (!result.ok) throw new Error(result.problem)
  return result.event
}

describe('a test run’s story', () => {
  it('says Test run passed on its page, as its row in Recent runs does (walkthrough 2, E-10)', () => {
    const model = foldAll(emptyModel, [
      event(1, 'run_created', { trigger: 'person', started_by: 'carol', use_case_id: 'uc_1', use_case_version: 1 }),
      event(2, 'run_succeeded', { outcome: 'nothing_to_write' }),
    ])
    const story = storyOf({
      run: { run_id: 'run_1', started_at: '2026-12-03T02:35:46Z', test: true },
      live: { shown: model, head: model, loadedUpTo: model.seq },
      me: undefined,
      nameOf: (id) => id,
      useCase: undefined,
      approval: undefined,
      advice: undefined,
      adviceLoading: false,
      modelOff: false,
      now: new Date('2026-12-03T02:40:00Z'),
    })
    expect(runPill(story.facts).label).toBe('Test run passed')
    expect(stageWords(story.facts, (id) => id)).toBe('Test run passed. There was nothing new to write.')
  })
})
