import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { createApiClient } from '../../api/client'
import { authorizedFetch, createDevSession } from '../../api/session'
import type { RunBlocksView } from '../../api/types'
import { runBlocksOptions } from '../../api/workflowQueries'
import { emptyModel, foldWire, type RunModel } from './runModel'
import { approvalMomentOf, blocksReadOf, storyOf } from './useRunStory'
import { announcementOf, logRowsOf, runPill, stageWords } from './words'

const PLATFORM = { kind: 'platform', id: 'platform', display: 'Platform' }
const event = (seq: number, kind: string, data: Record<string, unknown>, actor: { kind: string; id: string; display: string } = PLATFORM) => ({ run_id: 'run_1', seq, ts: '2026-12-03T02:35:46Z', actor, summary: '', kind, data })

describe('a test run’s story', () => {
  it('draws only the blocks n8n ran as done on the run page, once n8n’s record is in (walk 5, M3-01)', () => {
    const model = foldWire(
      emptyModel,
      [event(1, 'run_created', { trigger: 'person', started_by: 'carol', use_case_id: 'uc_1', use_case_version: 1 }), event(2, 'run_succeeded', { outcome: 'nothing_to_write' })],
      'run_1',
    )
    const useCase = {
      plan: [
        { key: 'step_1', name: 'Read closed tickets', description: 'Reads Jira', kind: 'step' },
        { key: 'step_2', name: 'Shape releases', description: 'Does something the checker can’t describe', kind: 'step' },
      ],
      agents: [],
      schedule: null,
    } as unknown as Parameters<typeof storyOf>[0]['useCase']
    const story = storyOf({
      run: { run_id: 'run_1', started_at: '2026-12-03T02:35:46Z', test: true },
      live: { shown: model, head: model, loadedUpTo: model.seq },
      me: undefined,
      nameOf: (id) => id,
      useCase,
      approval: undefined,
      advice: undefined,
      adviceLoading: false,
      modelOff: false,
      now: new Date('2026-12-03T02:40:00Z'),
      ran: { states: { 'Read closed tickets': 'done' }, from_n8n: true },
    })
    expect(story.stations.map((station) => station.state)).toEqual(['done', 'done', 'notrun'])
  })

  it('says Test run passed on its page, as its row in Recent runs does (walkthrough 2, E-10)', () => {
    const model = foldWire(
      emptyModel,
      [event(1, 'run_created', { trigger: 'person', started_by: 'carol', use_case_id: 'uc_1', use_case_version: 1 }), event(2, 'run_succeeded', { outcome: 'nothing_to_write' })],
      'run_1',
    )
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
    expect(stageWords(story.facts, (id) => id)).toBe('Test run passed. Nothing was written.')
  })

  it('tells one story when it would have posted: both facts stay, and nothing says there was nothing to write (walkthrough 3, E-08)', () => {
    const would = 'Would have posted to CODESparks Ops. Nothing was sent in a test run.'
    const model = foldWire(
      emptyModel,
      [
        event(1, 'run_created', { trigger: 'person', started_by: 'carol', use_case_id: 'uc_1', use_case_version: 1 }),
        event(2, 'told', { line: would, block: 'Post in Teams', status: 'would_have_sent' }),
        event(3, 'run_succeeded', { outcome: 'nothing_to_write' }),
      ],
      'run_1',
    )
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
    const rows = logRowsOf(model.chat, (id) => id, []).map((row) => row.text)
    const last = announcementOf(model.chat.at(-1), (id) => id, null)
    expect(rows).toEqual([would])
    expect(last).toMatch(/Done\. Nothing was written\.$/)
    expect(stageWords(story.facts, (id) => id)).toBe('Test run passed. Nothing was written.')
    expect([...rows, last, stageWords(story.facts, (id) => id)].join(' ')).not.toMatch(/nothing (new )?to write/i)
  })
})

describe('the story of a run of an older version', () => {
  it('draws the steps of the version it ran, not the one in use, with its stop where it stopped (walk 6, S2-04)', () => {
    const model = foldWire(
      emptyModel,
      [
        event(1, 'run_created', { trigger: 'person', started_by: 'carol', use_case_id: 'uc_1', use_case_version: 1 }),
        event(2, 'told', { line: 'Posted to CODESparks Ops.', block: 'Post in Teams', status: 'sent' }),
        event(3, 'run_failed', { stage: 'working', reason: 'WorkflowNodeError', retryable: true, message: 'mock-github could not be reached.', block: 'HTTP Request' }),
      ],
      'run_1',
    )
    const read = { key: 'step_1', name: 'Read latest releases', description: 'Reads GitHub', kind: 'step' }
    const post = { key: 'step_2', name: 'Post in Teams', description: 'Posts in Teams', kind: 'step' }
    const block = (name: string, kind: string) => ({ name, kind, badge: 'ours', tag: null, next: [] })
    const inUse = { plan: [read, post], blocks: [block('Read latest releases', 'read'), block('Post in Teams', 'tell')], agents: [], schedule: null } as unknown as Parameters<typeof storyOf>[0]['useCase']
    const ran = {
      plan: [read, post, { key: 'step_3', name: 'HTTP Request', description: 'Calls a web address', kind: 'step' }],
      blocks: [block('Read latest releases', 'read'), block('Post in Teams', 'tell'), block('HTTP Request', 'other')],
      states: { 'Read latest releases': 'done', 'Post in Teams': 'done', 'HTTP Request': 'failed' },
      from_n8n: true,
    } as unknown as NonNullable<Parameters<typeof storyOf>[0]['ran']>
    const story = storyOf({
      run: { run_id: 'run_1', started_at: '2026-12-03T02:35:46Z' },
      live: { shown: model, head: model, loadedUpTo: model.seq },
      me: undefined,
      nameOf: (id) => id,
      useCase: inUse,
      approval: undefined,
      advice: undefined,
      adviceLoading: false,
      modelOff: false,
      now: new Date('2026-12-03T02:40:00Z'),
      ran,
    })
    expect(story.stations.slice(1).map((station) => [station.label, station.state])).toEqual([
      ['Read latest releases', 'done'],
      ['Post in Teams', 'done'],
      ['HTTP Request', 'err'],
    ])
    expect(story.stations[0]?.state).toBe('done')
  })
})

describe('the story of a run whose Tell the practice copy kept', () => {
  it('says under the step why nothing was sent, as its history does (walk 6, S2-07)', () => {
    const line = 'Would have posted to CODESparks Ops. Nothing was sent: the Tell flow isn’t set up yet.'
    const model = foldWire(
      emptyModel,
      [
        event(1, 'run_created', { trigger: 'person', started_by: 'carol', use_case_id: 'uc_1', use_case_version: 3 }),
        event(2, 'told', { line, block: 'Post releases in Teams', status: 'not_set_up' }),
        event(3, 'run_succeeded', { outcome: 'nothing_to_write' }),
      ],
      'run_1',
    )
    const useCase = {
      plan: [
        { key: 'step_1', name: 'Read latest releases', description: 'Reads GitHub', kind: 'step' },
        { key: 'step_2', name: 'Post releases in Teams', description: 'Posts in Teams', kind: 'step' },
      ],
      agents: [],
      schedule: null,
    } as unknown as Parameters<typeof storyOf>[0]['useCase']
    const story = storyOf({
      run: { run_id: 'run_1', started_at: '2026-12-03T02:35:46Z' },
      live: { shown: model, head: model, loadedUpTo: model.seq },
      me: undefined,
      nameOf: (id) => id,
      useCase,
      approval: undefined,
      advice: undefined,
      adviceLoading: false,
      modelOff: false,
      now: new Date('2026-12-03T02:40:00Z'),
    })
    const tell = story.stations.at(-1)
    expect([tell?.label, tell?.state, tell?.under]).toEqual(['Post releases in Teams', 'skip', { kind: 'note', text: 'Tell flow isn’t set up' }])
    expect(logRowsOf(model.chat, (id) => id, []).map((row) => row.text)).toEqual([line])
  })
})

describe('the history of a run whose Read answered', () => {
  it('lists what the Read found, so it never says 0 steps beside a done Read (walk 6, S2-01)', () => {
    const model = foldWire(
      emptyModel,
      [
        event(1, 'run_created', { trigger: 'person', started_by: 'alice', use_case_id: 'uc_1', use_case_version: 1 }),
        event(2, 'execution_linked', { execution_id: '54', mode: 'manual' }),
        event(3, 'read', { block: 'Read closed tickets', found: 0, line: 'Found no tickets in Jira.' }),
        event(4, 'run_succeeded', { outcome: 'nothing_to_write' }),
      ],
      'run_1',
    )
    expect(logRowsOf(model.chat, (id) => id, []).map((row) => row.text)).toEqual(['Found no tickets in Jira.'])
  })
})

describe('a run page left open while its run waits at an Ask an Approver step, with no reload (walk 10, major 1)', () => {
  const user = (id: string, display: string) => ({ kind: 'user', id, display })
  const step = (index: number, status: string) => ({ index, label: 'Team approver', status, post: 'waiting', sent_to: [], sent_at: null, decided_by: null, decided_at: null, reason: null })
  const waits = [
    event(1, 'run_created', { trigger: 'person', started_by: 'alice', use_case_id: 'uc_nw8', use_case_version: 2 }, user('alice', 'Alice')),
    event(2, 'execution_linked', { execution_id: '130', mode: 'webhook' }, { kind: 'workflow', id: 'n8n', display: 'Workflow engine' }),
    event(3, 'approval_requested', { approval_id: 'apr_1', link: '/approvals/apr_1', steps: [step(0, 'open'), step(1, 'waiting')] }),
    event(4, 'approval_announced', { approval_id: 'apr_1', link: '/approvals/apr_1', channel: 'CODESparks Ops', sent_at: '2026-12-03T02:36:00Z', sent_to: [[{ id: 'bob', display: 'Bob' }, { id: 'erin', display: 'Erin' }], [{ id: 'bob', display: 'Bob' }, { id: 'erin', display: 'Erin' }]] }),
  ]
  const approved = [
    ...waits,
    event(5, 'approval_decided', { approval_id: 'apr_1', by: 'bob', step: 0, verdict: 'approve', digest: 'sha256:1' }, user('bob', 'Bob')),
    event(6, 'approval_decided', { approval_id: 'apr_1', by: 'erin', step: 1, verdict: 'approve', digest: 'sha256:1' }, user('erin', 'Erin')),
    event(7, 'execution_resumed', { execution_id: '130' }, { kind: 'workflow', id: 'n8n', display: 'Workflow engine' }),
    event(8, 'run_succeeded', { outcome: 'nothing_to_write', blocks: null }),
  ]
  const declined = [
    ...waits,
    event(5, 'approval_decided', { approval_id: 'apr_1', by: 'bob', step: 0, verdict: 'decline', digest: 'sha256:1' }, user('bob', 'Bob')),
    event(6, 'run_rejected', { by: 'bob', step: 0, reason: 'Not needed this time' }),
  ]
  const nw8 = {
    plan: [
      { key: 'step_1', name: 'Edit Fields', description: 'Shapes the data', kind: 'step' },
      { key: 'step_2', name: 'Ask an Approver', description: 'Waits for approval', kind: 'approval' },
      { key: 'step_3', name: 'Edit Fields1', description: 'Shapes the data', kind: 'step' },
    ],
    blocks: ['Start from the Portal:start', 'Edit Fields:other', 'Ask an Approver:ask', 'Edit Fields1:other', 'Record the run:record'].map((pair) => {
      const [name, kind] = pair.split(':')
      return { name, kind, badge: 'ours', tag: null, next: [] }
    }),
    agents: [],
    schedule: null,
  } as unknown as Parameters<typeof storyOf>[0]['useCase']

  /** The platform's blocks read: the platform's own calls while the run goes, then n8n's record once n8n has it. */
  function platform(record: RunBlocksView['states']) {
    let recorded = false
    const reads: string[] = []
    const fetchImpl = ((input: RequestInfo | URL, init?: RequestInit) => {
      reads.push(new Request(input, init).url)
      const body: RunBlocksView = recorded
        ? { run_id: 'run_1', plan: null, blocks: [], states: record, from_n8n: true }
        : { run_id: 'run_1', plan: null, blocks: [], states: { 'Record the run': 'done', 'Ask an Approver': 'waiting' }, from_n8n: false }
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    }) as typeof fetch
    const session = createDevSession(null)
    session.choose('carol')
    const client = createApiClient(authorizedFetch(session, fetchImpl, 'http://portal.test'), 'http://portal.test')
    return { client, reads, record: () => (recorded = true) }
  }

  const drawn = (model: RunModel, ran: RunBlocksView | undefined) =>
    storyOf({
      run: { run_id: 'run_1', started_at: '2026-12-03T02:35:46Z' },
      live: { shown: model, head: model, loadedUpTo: 4 },
      me: undefined,
      nameOf: (id) => id,
      useCase: nw8,
      approval: undefined,
      advice: undefined,
      adviceLoading: false,
      modelOff: false,
      now: new Date('2026-12-03T02:40:00Z'),
      ran: ran ?? null,
    }).stations.map((station) => `${station.label}: ${station.state}`)

  async function watch(events: readonly ReturnType<typeof event>[], record: RunBlocksView['states']) {
    const { client, reads, record: n8nHasIt } = platform(record)
    const queryClient = new QueryClient()
    const opened = { run_id: 'run_1', last_seq: 4, state: 'awaiting_approval' as const }
    const waiting = foldWire(emptyModel, events.slice(0, 4), 'run_1')
    const observer = new QueryObserver(queryClient, runBlocksOptions(client, 'carol', blocksReadOf(opened, waiting)))
    const stop = observer.subscribe(() => undefined)
    await vi.waitFor(() => expect(observer.getCurrentResult().data?.from_n8n).toBe(false))
    const atWait = drawn(waiting, observer.getCurrentResult().data)
    const ended = foldWire(emptyModel, events, 'run_1')
    n8nHasIt()
    observer.setOptions(runBlocksOptions(client, 'carol', blocksReadOf(opened, ended)))
    const beforeRecord = drawn(ended, observer.getCurrentResult().data)
    await vi.waitFor(() => expect(observer.getCurrentResult().data?.from_n8n).toBe(true), { timeout: 500 })
    const afterRecord = drawn(ended, observer.getCurrentResult().data)
    stop()
    return { atWait, beforeRecord, afterRecord, reads }
  }

  it('an approved run: its steps follow the live events, never a guess, then n8n’s record once it is read again', async () => {
    const { atWait, beforeRecord, afterRecord, reads } = await watch(approved, { 'Edit Fields': 'done', 'Ask an Approver': 'done', 'Edit Fields1': 'done', 'Record the run': 'done' })
    expect(atWait).toEqual(['Started by alice: done', 'Edit Fields: done', 'Ask an Approver: wait', 'Edit Fields1: todo'])
    expect(beforeRecord, 'the events show the Approvers said yes, and nothing yet about Edit Fields1').toEqual(['Started by alice: done', 'Edit Fields: done', 'Ask an Approver: done', 'Edit Fields1: todo'])
    expect(afterRecord).toEqual(['Started by alice: done', 'Edit Fields: done', 'Ask an Approver: done', 'Edit Fields1: done'])
    expect(reads).toHaveLength(2)
  })

  it('reads the approval again at each decision and at the end, so the panel never stays on a step already decided', () => {
    const moments = approved.map((_, index) => approvalMomentOf(foldWire(emptyModel, approved.slice(0, index + 1), 'run_1')))
    const readAgainAt = approved.flatMap((item, index) => (index > 0 && moments[index] !== moments[index - 1] ? [item.kind] : []))
    expect(readAgainAt).toEqual(['approval_decided', 'approval_decided', 'run_succeeded'])
  })

  it('a declined run: the Ask step reads declined, and the step after it is never drawn done', async () => {
    const { beforeRecord, afterRecord } = await watch(declined, { 'Edit Fields': 'done', 'Ask an Approver': 'done', 'Record the run': 'done' })
    expect(beforeRecord).toEqual(['Started by alice: done', 'Edit Fields: done', 'Ask an Approver: no', 'Edit Fields1: todo'])
    expect(afterRecord.at(-1)).toBe('Edit Fields1: notrun')
  })
})
