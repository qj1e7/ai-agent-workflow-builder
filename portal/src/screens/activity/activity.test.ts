import { describe, expect, it } from 'vitest'
import type { RunView } from '../../api/types'
import { POLL_MS } from '../../api/queries'
import { activityPoll, activityRows, filtered, filtersOf, olderJoined, loadedWords, RESTING_MS, startedWords } from './activity'

const base = { events_url: '', last_seq: 0, test: false, trigger: 'person', updated_at: '2026-12-18T01:00:00Z', use_case_id: 'uc_1', use_case_version: 1, started_by: 'alice' }
const run = (extra: Record<string, unknown>): RunView => ({ ...base, ...extra }) as unknown as RunView

const RUNS: readonly RunView[] = [
  run({ run_id: 'run_a', state: 'succeeded', started_at: '2026-12-18T01:00:00Z', use_case_name: 'Release check', written: [], outcome: 'nothing_to_write' }),
  run({ run_id: 'run_b', state: 'failed', started_at: '2026-12-18T03:00:00Z', use_case_name: 'Access review', what_happened: 'Jira did not answer.', reason: 'x', message: 'x', retryable: true, stage: 'working' }),
  run({ run_id: 'run_c', state: 'working', started_at: '2026-12-18T02:00:00Z', use_case_name: 'Patch housekeeping' }),
  run({ run_id: 'run_d', state: 'succeeded', started_at: '2026-12-17T01:00:00Z', use_case_name: 'Release check', written: [], outcome: 'nothing_to_write', trigger: 'schedule' }),
]

describe('Activity’s rows', () => {
  const rows = activityRows(RUNS)

  it('run newest first, in the words the run page uses', () => {
    expect(rows.map((row) => row.runId)).toEqual(['run_b', 'run_c', 'run_a', 'run_d'])
    expect(rows.map((row) => row.pill.label)).toEqual(['Stopped', 'Running', 'Done', 'Done'])
  })

  it('say why a stopped run stopped, and nothing for any other run', () => {
    expect(rows.map((row) => row.reason)).toEqual(['Jira did not answer.', null, null, null])
  })

  it('say who started a run, and whose schedule did', () => {
    const nameOf = (id: string) => (id === 'alice' ? 'Alice' : id)
    const now = new Date('2026-12-18T05:00:00Z')
    expect(startedWords(rows[0]!, now, nameOf)).toMatch(/^Started Today, .* by Alice$/)
    expect(startedWords(rows[3]!, now, nameOf)).toMatch(/by Alice’s schedule$/)
  })

  it('offer a filter only for a state some run is in, once each', () => {
    expect(filtersOf(rows).map((filter) => filter.label)).toEqual(['Stopped', 'Running', 'Done'])
    expect(filtersOf([])).toEqual([])
  })

  it('keep the rows of one state, and every row for a state no run is in', () => {
    expect(filtered(rows, 'done').map((row) => row.runId)).toEqual(['run_a', 'run_d'])
    expect(filtered(rows, 'waiting-for-approval')).toBe(rows)
    expect(filtered(rows, null)).toBe(rows)
  })
})

describe('how often Activity reads the runs again', () => {
  it('reads every few seconds while a run is moving, so its steps show as they happen', () => {
    expect(activityPoll(RUNS)).toBe(POLL_MS)
    for (const state of ['pending', 'proposed', 'acting']) expect(activityPoll([run({ run_id: 'run_e', state })])).toBe(POLL_MS)
  })

  it('reads less often once no run is moving, a run waiting for an Approver included', () => {
    const ended = RUNS.filter((r) => r.state !== 'working')
    expect(activityPoll(ended)).toBe(RESTING_MS)
    expect(activityPoll([...ended, run({ run_id: 'run_e', state: 'awaiting_approval' })])).toBe(RESTING_MS)
    expect(activityPoll([])).toBe(RESTING_MS)
    expect(RESTING_MS).toBeGreaterThan(POLL_MS)
  })

  it('reads every few seconds before the first read has come back', () => {
    expect(activityPoll(undefined)).toBe(POLL_MS)
  })
})

describe('Activity’s pages', () => {
  it('puts older pages after the newest page, and the newest page’s copy of a run wins (F25)', () => {
    const [a, b, c, d] = RUNS as [RunView, RunView, RunView, RunView]
    const moved = { ...b, state: 'succeeded' } as RunView
    expect(olderJoined([a, moved], [b, c, d]).map((r) => [r.run_id, r.state])).toEqual([
      ['run_a', 'succeeded'],
      ['run_b', 'succeeded'],
      ['run_c', 'working'],
      ['run_d', 'succeeded'],
    ])
  })
})

describe('What Activity says it covers while older runs are not loaded', () => {
  it('names the loaded runs, so a filter never reads as the whole history (principle 7)', () => {
    expect(loadedWords(50, 50, null)).toBe('Showing the newest 50 runs.')
    expect(loadedWords(3, 50, 'Check stopped')).toBe('3 of the newest 50 runs are check stopped. Show more to look further back.')
    expect(loadedWords(1, 50, 'Done')).toBe('1 of the newest 50 runs is done. Show more to look further back.')
  })
})
