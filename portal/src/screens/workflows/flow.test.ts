import useCase from '@contracts/fixtures/builder/use-case.json'
import failure from '@contracts/fixtures/runs/failure.json'
import expired from '@contracts/fixtures/runs/expired.json'
import success from '@contracts/fixtures/runs/success.json'
import { describe, expect, it } from 'vitest'
import type { UseCaseView } from '../../api/types'
import { flowOf, flowKeyOf, ranWords } from './flow'

const UC = useCase as unknown as UseCaseView
const NOW = new Date('2026-11-04T15:00:00+08:00')
const TODAY = '2026-11-04T00:00:00Z'
const run = (events: readonly unknown[]) => ({ runId: (events[0] as { run_id: string }).run_id, events, startedAt: TODAY })
const states = (events: readonly unknown[] | null) => flowOf(UC, events ? run(events) : null, NOW).steps.map((step) => step.state)

describe('the flow of a workflow with no run', () => {
  const flow = flowOf(UC, null, NOW)

  it('draws the designed steps with a tag under each, and no state, key, note or time', () => {
    expect(flow.steps.length).toBe(4)
    expect(flow.steps.map((step) => step.state)).toEqual([null, null, null, null])
    expect(flow.steps.map((step) => step.tag)).toEqual(['No system access', 'Reads only', 'Waits for approval', 'Writes after approval'])
    expect(flow.note).toBeNull()
    expect(flow.ranWhen).toBeNull()
    expect(flowKeyOf(flow)).toEqual([])
  })
})

describe('the flow of the latest run', () => {
  it("colours each box by the step the run reached, and keeps the steps' own names and tags", () => {
    expect(states(success)).toEqual(['done', 'done', 'done', 'done'])
    expect(flowOf(UC, run(success), NOW).steps[1]?.tag).toBe('Reads only')
  })

  it('says where a stopped run stopped, with the reason, under that step only', () => {
    const flow = flowOf(UC, run(failure), NOW)
    const at = flow.steps.findIndex((step) => step.state === 'err')
    expect(at).toBeGreaterThan(0)
    expect(flow.note).toMatchObject({ key: flow.steps[at]?.key, tone: 'err' })
    expect(flow.note?.text.length).toBeGreaterThan(0)
    const said = flowOf(UC, { ...run(failure), stage: { state: 'failed', count: 0, tickets: true, approvedBy: [], declinedBy: null, whyStopped: 'An agent could not finish its work.', test: false } }, NOW)
    expect(said.note?.text).toBe('An agent could not finish its work')
    expect(flowKeyOf(flow)).toContain('err')
  })

  it('says a run waits for approval under the gate, in the words the app has', () => {
    const flow = flowOf(UC, run(success.filter((event) => event.seq <= 15)), NOW)
    expect(flow.steps.map((step) => step.state)).toEqual(['done', 'done', 'wait', 'todo'])
    expect(flow.note).toEqual({ key: flow.steps[2]?.key, tone: 'wait', text: 'Waiting for approval' })
  })

  it('lists in the key only the states on the boxes, in a fixed order', () => {
    expect(flowKeyOf(flowOf(UC, run(success.filter((event) => event.seq <= 15)), NOW))).toEqual(['done', 'wait', 'todo'])
  })

  it('draws no state at all when the run has no events, never a guess', () => {
    const flow = flowOf(UC, { runId: 'run_x', events: [], startedAt: TODAY }, NOW)
    expect(flow.steps.map((step) => step.state)).toEqual([null, null, null, null])
    expect(flow.ranWhen).toBeNull()
    expect(flowKeyOf(flow)).toEqual([])
  })

  it("keeps an expired run's gate and write as skipped, never not reached", () => {
    const flow = flowOf(UC, run(expired), NOW)
    expect(flow.steps.map((step) => step.state)).toContain('skip')
    expect(flowKeyOf(flow)).toContain('skip')
  })

  it('names the run by the time it started', () => {
    expect(ranWords('2026-11-04T00:00:00Z', NOW)).toBe('with today’s 8:00 run')
    expect(ranWords('2026-11-02T00:00:00Z', NOW)).toBe('with the Mon 2 Nov run')
  })
})

describe('the flow of a workflow n8n carries with no agent', () => {
  const N8N: UseCaseView = {
    ...UC,
    agents: [],
    plan: [
      { key: 'step_1', name: 'Read langgraph releases', description: 'Reads GitHub', kind: 'step' },
      { key: 'step_2', name: 'Tell Teams channel', description: 'Tells the team', kind: 'step' },
    ],
  }
  const event = (seq: number, kind: string, data: object) => ({
    run_id: 'run_n8n',
    seq,
    ts: '2026-11-04T02:14:00Z',
    actor: { kind: 'platform', id: 'platform', display: 'Platform' },
    summary: kind,
    kind,
    data,
  })
  const created = event(1, 'run_created', { use_case_id: 'uc_n8n', use_case_version: 1, started_by: 'bob', trigger: 'person' })
  const stoppedAt = (block: string | null, stage = 'working') =>
    run([created, event(2, 'run_failed', { stage, reason: 'SafetyDenied', retryable: false, message: 'This version failed the check.', block })])
  const statesOf = (flow: ReturnType<typeof flowOf>) => flow.steps.map((step) => step.state)

  it('lists every block a run meets, Tell included, by its own name and tag', () => {
    const flow = flowOf(N8N, null, NOW)
    expect(flow.steps.map((step) => step.label).slice(1)).toEqual(['Read langgraph releases', 'Tell Teams channel'])
    expect(flow.steps.map((step) => step.tag)).toEqual(['No system access', 'Reads GitHub', 'Tells the team'])
  })

  it('draws the stop on the block where the execution stopped', () => {
    const flow = flowOf(N8N, stoppedAt('Tell Teams channel'), NOW)
    expect(statesOf(flow)).toEqual(['done', 'done', 'err'])
    expect(flow.note?.key).toBe(flow.steps[2]?.key)
    // A refusal at the start ran nothing, so the stop stays on the start step whichever block it names (W16b).
    expect(statesOf(flowOf(N8N, stoppedAt('Read langgraph releases', 'pending'), NOW))).toEqual(['err', 'todo', 'todo'])
  })

  it('draws a stop at Record the run on the start, and never counts Record the run as a step', () => {
    const flow = flowOf(N8N, stoppedAt('Record the run', 'pending'), NOW)
    expect(statesOf(flow)).toEqual(['err', 'todo', 'todo'])
    expect(flow.steps.some((step) => step.label === 'Record the run')).toBe(false)
  })

  it('draws no block done or skipped that the events don’t show, while n8n’s own record is not read (walk 10, major 1)', () => {
    const done = run([created, event(2, 'run_succeeded', { outcome: 'nothing_to_write' })])
    expect(statesOf(flowOf(N8N, done, NOW))).toEqual(['done', 'todo', 'todo'])
    expect(statesOf(flowOf(N8N, { ...done, ran: { states: {}, from_n8n: false } }, NOW))).toEqual(['done', 'todo', 'todo'])
    const read = run([created, event(2, 'read', { block: 'Read langgraph releases', found: 1, line: 'Found 1.2.16.' }), event(3, 'run_succeeded', { outcome: 'nothing_to_write' })])
    expect(statesOf(flowOf(N8N, read, NOW)), 'a Read that answered shows the run got there').toEqual(['done', 'done', 'todo'])
  })

  it('draws only the blocks n8n ran once its record is read, and every other block as not run (walk 5, M3-01)', () => {
    const done = run([created, event(2, 'run_succeeded', { outcome: 'nothing_to_write' })])
    const flow = flowOf(N8N, { ...done, ran: { states: { 'Read langgraph releases': 'done' }, from_n8n: true } }, NOW)
    expect(statesOf(flow)).toEqual(['done', 'done', 'notrun'])
    expect(flowKeyOf(flow)).toEqual(['done', 'notrun'])
  })

  it('draws only the start of a version that holds no block but its starts, never an Agent it doesn’t have (walk 6, E-04)', () => {
    const starts: UseCaseView = {
      ...N8N,
      template: 'agent_cards',
      schedule: null,
      plan: [],
      blocks: [
        { name: 'When clicking ‘Execute workflow’', kind: 'manual', badge: 'n8n', tag: null, next: [] },
        { name: 'Start from the Portal', kind: 'start', badge: 'ours', tag: null, next: [] },
      ],
    }
    const done = run([created, event(2, 'run_succeeded', { outcome: 'test_passed' })])
    expect(flowOf(starts, null, NOW).steps.map((step) => step.label)).toEqual(['Run now'])
    expect(flowOf(starts, done, NOW).steps.map((step) => [step.label, step.state])).toEqual([['Run now', 'done']])
  })
})

describe('the flow after a test run, which stops at the Ask an Approver step by design (walk 10, minor 4)', () => {
  const NW11: UseCaseView = {
    ...UC,
    agents: [],
    plan: [
      { key: 'step_1', name: 'Edit Fields', description: 'Shapes the data', kind: 'step' },
      { key: 'step_2', name: 'Ask an Approver', description: 'Waits for approval', kind: 'approval' },
      { key: 'step_3', name: 'Edit Fields1', description: 'Shapes the data', kind: 'step' },
    ],
  }
  const event = (seq: number, kind: string, data: object) => ({ run_id: 'run_test', seq, ts: '2026-11-04T02:14:00Z', actor: { kind: 'platform', id: 'platform', display: 'Platform' }, summary: kind, kind, data })
  const tested = run([event(1, 'run_created', { use_case_id: 'uc_nw11', use_case_version: 1, started_by: 'carol', trigger: 'person' }), event(2, 'run_succeeded', { outcome: 'test_passed' })])
  const record = { states: { 'Edit Fields': 'done' as const, 'Ask an Approver': 'failed' as const }, from_n8n: true }

  it('never marks the Ask step stopped beside Test run passed, and says the test run stops there and asks nobody', () => {
    for (const flow of [flowOf(NW11, { ...tested, ran: record }, NOW), flowOf(NW11, tested, NOW)]) {
      expect(flowKeyOf(flow)).not.toContain('err')
      expect(flow.steps[2]?.state).toBe('skip')
      expect(flow.note).toEqual({ key: flow.steps[2]?.key, tone: 'quiet', text: 'The test run stops here and asks nobody.' })
    }
    expect(flowOf(NW11, { ...tested, ran: record }, NOW).steps.map((step) => step.state)).toEqual(['done', 'done', 'skip', 'notrun'])
  })
})
