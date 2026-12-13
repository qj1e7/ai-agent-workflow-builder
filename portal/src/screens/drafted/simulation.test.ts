import { describe, expect, it } from 'vitest'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import simulated from '../../../../contracts/fixtures/builder/drafted.simulated.json'
import simulating from '../../../../contracts/fixtures/builder/drafted.simulating.json'
import { stillMoving } from '../../api/draftedQueries'
import type { SimulationView, DraftedWorkflowView, SimulatedCaseView } from '../../api/types'
import { allClear, caseLimitWords, casesInOrder, KIND_WORDS, practiceResult, VERDICT_WORDS } from './simulation'

const done = (simulated as DraftedWorkflowView).simulation as SimulationView
const one = (kind: SimulatedCaseView['kind'], verdict: SimulatedCaseView['verdict']): SimulatedCaseView => ({ kind, verdict, expected: 'e', happened: 'h', note: null })
const passed = (n: number) => Array.from({ length: n }, () => one('happy_path', 'passed'))

describe('simulation words (ADR 0054, PR 7)', () => {
  it('says the practice run in one wording: how many cases passed, of how many', () => {
    expect(practiceResult({ ...done, tried: 6, passed: 6, cases: passed(6), not_tried: [] })).toBe('Checked on practice copies: all 6 cases passed.')
    expect(practiceResult({ ...done, tried: 1, passed: 1, cases: passed(1), not_tried: [] })).toBe('Checked on practice copies: the case passed.')
    const failed = [...passed(5), one('odd_data', 'failed')]
    expect(practiceResult({ ...done, tried: 6, passed: 5, cases: failed, not_tried: [] })).toBe('Checked on practice copies: 1 of 6 cases failed.')
  })

  it('walk 12 Dec, 03b: leads with a step practice never ran, and counts the cases it couldn’t try', () => {
    // The Hacker News draft read "Tried 2 cases on practice systems: 2 passed" while its main step never ran and 2 cases weren't tried.
    const why = 'Hacker News is read at a fixed address with no key, and no practice system stands in for it yet.'
    const cases = [one('happy_path', 'passed'), one('nothing_new', 'passed'), one('source_not_found', 'not_tried'), one('timeout', 'not_tried')]
    const hackerNews = { ...done, tried: 2, passed: 2, cases, not_tried: [{ block: 'Get top 5 stories', why }] }
    expect(practiceResult(hackerNews)).toBe('Not every step was tried: “Get top 5 stories” never ran. Checked on practice copies: 2 of 4 cases passed, 2 not tried.')
    const two = { ...hackerNews, not_tried: [...hackerNews.not_tried, { block: 'Tell the team', why: 'No case reached it.' }] }
    expect(practiceResult(two)).toBe('Not every step was tried: “Get top 5 stories” and “Tell the team” never ran. Checked on practice copies: 2 of 4 cases passed, 2 not tried.')
  })

  it('walk 12 Dec, 03e: a step no case reached leads, even when every case passed', () => {
    const jira = { ...done, tried: 4, passed: 4, cases: passed(4), not_tried: [{ block: 'Tell the team', why: 'No case reached it.' }] }
    expect(practiceResult(jira)).toBe('Not every step was tried: “Tell the team” never ran. Checked on practice copies: all 4 cases passed.')
  })

  it('never counts a case no block could play: with none tried, it says so', () => {
    expect(practiceResult({ ...done, tried: 0, passed: 0, cases: [one('timeout', 'not_tried')], not_tried: [] })).toBe('Checked on practice copies: no case could be tried.')
  })

  it('has words only once there is a result', () => {
    expect(practiceResult({ ...done, state: 'running' })).toBeNull()
    expect(practiceResult({ ...done, state: 'unavailable' })).toBeNull()
  })

  it('is all clear only when every case passed and every step ran (#418, walk 12 Dec)', () => {
    const clear = { ...done, tried: 2, passed: 2, cases: passed(2), not_tried: [] }
    expect(allClear(clear)).toBe(true)
    expect(allClear({ ...clear, not_tried: [{ block: 'Tell the team', why: 'No case reached it.' }] })).toBe(false)
    expect(allClear({ ...clear, cases: [...passed(2), one('timeout', 'not_tried')] })).toBe(false)
    expect(allClear({ ...clear, cases: [] })).toBe(false)
    expect(allClear({ ...clear, state: 'running' })).toBe(false)
  })

  it('puts what failed first, then what was not tried, then what passed', () => {
    const cases = [one('happy_path', 'passed'), one('timeout', 'not_tried'), one('odd_data', 'failed'), one('nothing_new', 'passed')]
    expect(casesInOrder(cases).map((c) => c.kind)).toEqual(['odd_data', 'timeout', 'happy_path', 'nothing_new'])
  })

  it('names each kind and verdict in the glossary’s words', () => {
    expect(Object.values(KIND_WORDS)).toEqual(['Normal run', 'Nothing new to report', 'Source can’t be found', 'Source too slow', 'An Approver says no', 'Unusual data'])
    expect(VERDICT_WORDS).toEqual({ passed: 'Passed', failed: 'Failed', not_tried: 'Not tried' })
  })

  it('states each case’s time limit from the platform’s own number', () => {
    expect(caseLimitWords(120)).toBe('Each case can take up to 2 minutes.')
    expect(caseLimitWords(90)).toBe('Each case can take up to 90 seconds.')
  })

  it('reads the drafted workflow again while it is tried on practice systems, and stops once there is a result', () => {
    expect(stillMoving(simulating as DraftedWorkflowView)).toBe(true)
    expect(stillMoving(simulated as DraftedWorkflowView)).toBe(false)
    expect(stillMoving(ready as DraftedWorkflowView)).toBe(false)
  })
})
