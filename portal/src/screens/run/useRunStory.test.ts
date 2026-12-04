import { describe, expect, it } from 'vitest'
import { emptyModel, foldWire } from './runModel'
import { storyOf } from './useRunStory'
import { announcementOf, logRowsOf, runPill, stageWords } from './words'

const event = (seq: number, kind: string, data: Record<string, unknown>) => ({ run_id: 'run_1', seq, ts: '2026-12-03T02:35:46Z', actor: { kind: 'platform', id: 'platform', display: 'Platform' }, summary: '', kind, data })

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
