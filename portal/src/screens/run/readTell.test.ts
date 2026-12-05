import { describe, expect, it } from 'vitest'
import { plannerTookPart, ranWords } from './happened'
import { emptyModel, foldWire } from './runModel'
import { plannerFaceOf } from './stage'
import { storyOf } from './useRunStory'

const PLATFORM = { kind: 'platform', id: 'platform', display: 'Platform' }
const event = (seq: number, kind: string, data: Record<string, unknown>) => ({ run_id: 'run_1', seq, ts: '2026-12-05T02:35:46Z', actor: PLATFORM, summary: '', kind, data })
const created = event(1, 'run_created', { trigger: 'person', started_by: 'carol', use_case_id: 'uc_1', use_case_version: 1 })

const useCase = {
  plan: [
    { key: 'step_1', name: 'Read stale open tickets', description: 'Reads Jira', kind: 'step' },
    { key: 'step_2', name: 'Post in Teams', description: 'Posts in Teams', kind: 'step' },
  ],
  blocks: [
    { name: 'Read stale open tickets', kind: 'read' },
    { name: 'Post in Teams', kind: 'tell' },
  ],
  agents: [],
  schedule: null,
} as unknown as Parameters<typeof storyOf>[0]['useCase']

const storyFor = (events: readonly unknown[]) => {
  const model = foldWire(emptyModel, events, 'run_1')
  const story = storyOf({
    run: { run_id: 'run_1', started_at: '2026-12-05T02:35:46Z' },
    live: { shown: model, head: model, loadedUpTo: model.seq },
    me: undefined,
    nameOf: (id) => id,
    useCase,
    approval: undefined,
    advice: undefined,
    adviceLoading: false,
    modelOff: false,
    now: new Date('2026-12-05T02:40:00Z'),
  })
  return { model, story }
}

const TICKETS = [
  { key: 'OPS-7', title: 'Renew the cert' },
  { key: 'OPS-8', title: 'Patch the host' },
  { key: 'OPS-9', title: 'Review access' },
  { key: 'OPS-10', title: 'Retire the VPN' },
  { key: 'OPS-11', title: 'Rotate the key' },
  { key: 'OPS-12', title: 'Archive tickets' },
]

describe('a run whose Read found nothing', () => {
  const { model, story } = storyFor([
    created,
    event(2, 'read', { block: 'Read stale open tickets', found: 0, line: 'Found no tickets in Jira.', items: [] }),
    event(3, 'run_succeeded', { outcome: 'nothing_to_write' }),
  ])
  it('leads with what happened and says why the Tell step did not run', () => {
    expect(ranWords(model, story.stations)).toEqual({ lead: 'Found no tickets in Jira, so nothing was posted.', items: [], where: null, changed: 'Changed nothing.' })
    const tell = story.stations.at(-1)
    expect(tell?.under).toEqual({ kind: 'note', text: 'Nothing was found to post' })
  })
})

describe('a run whose Read found tickets and Teams is not connected', () => {
  const { model, story } = storyFor([
    created,
    event(2, 'read', { block: 'Read stale open tickets', found: 6, line: 'Found 6 tickets in Jira.', items: TICKETS }),
    event(3, 'told', { block: 'Post in Teams', status: 'not_set_up', line: 'Would have posted to CODESparks Ops. Nothing was sent: Teams isn’t connected.' }),
    event(4, 'run_succeeded', { outcome: 'nothing_to_write' }),
  ])
  it('lists the tickets, says where the notice went and never says Tell flow', () => {
    const words = ranWords(model, story.stations)
    expect(words.lead).toBe('Found 6 tickets in Jira.')
    expect(words.items).toEqual(TICKETS)
    expect(words.where).toBe('Teams isn’t connected, so nothing was posted.')
    expect(words.changed).toBe('Changed nothing.')
    expect(JSON.stringify(story.stations)).not.toMatch(/Tell flow/)
    expect(story.stations.at(-1)?.under).toEqual({ kind: 'note', text: 'Teams isn’t connected' })
  })
})

describe('a run whose Tell posted in the practice copy', () => {
  it('says where the notice went in the platform’s words', () => {
    const line = 'Posted in CODESparks Ops, in the practice Teams copy. Nothing reaches the real Teams.'
    const { model, story } = storyFor([
      created,
      event(2, 'read', { block: 'Read stale open tickets', found: 1, line: 'Found 1 ticket in Jira.', items: TICKETS.slice(0, 1) }),
      event(3, 'told', { block: 'Post in Teams', status: 'posted_in_practice', line }),
      event(4, 'run_succeeded', { outcome: 'nothing_to_write' }),
    ])
    expect(ranWords(model, story.stations).where).toBe(line)
  })
})

describe('a run refused at the start', () => {
  const { model, story } = storyFor([created, event(2, 'run_failed', { stage: 'pending', reason: 'SafetyDenied', retryable: false, message: 'This version failed the check.', block: 'Read stale open tickets' })])
  it('draws the stop at the start and every later step as not reached', () => {
    expect(story.stations.map((station) => station.state)).toEqual(['err', 'todo', 'todo'])
  })
  it('keeps the Planner calm, as it had no part in the run', () => {
    expect(plannerTookPart(model)).toBe(false)
    expect(plannerFaceOf(model.phase.state, plannerTookPart(model))).toBe('idle')
  })
})

describe('the Planner’s face', () => {
  it('follows the run once the Planner took part', () => {
    const model = foldWire(emptyModel, [created, { ...event(2, 'agent_joined', { agent: { id: 'version_checker', display: 'Version checker' } }), actor: { kind: 'agent', id: 'planner', display: 'Planner' } }, event(3, 'run_failed', { stage: 'working', reason: 'X', retryable: true, message: 'm' })], 'run_1')
    expect(plannerTookPart(model)).toBe(true)
    expect(plannerFaceOf(model.phase.state, true)).toBe('error')
  })
})
