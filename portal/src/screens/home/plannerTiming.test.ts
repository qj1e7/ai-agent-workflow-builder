import { afterEach, describe, expect, it, vi } from 'vitest'
import { recordDraft, recordFeedback, recordReply } from './plannerTiming'

const reply = () => performance.getEntriesByName('planner.response', 'measure')
const draft = () => performance.getEntriesByName('planner.draft', 'measure')
const feedback = () => performance.getEntriesByName('planner.feedback', 'measure')
const actionable = () => performance.getEntriesByName('planner.actionable', 'measure')

// A fast test worker can be younger than a backdated press. Start at its first whole millisecond.
const press = Math.ceil(performance.timeOrigin)

afterEach(() => {
  vi.unstubAllGlobals()
  performance.clearMeasures('planner.response')
  performance.clearMeasures('planner.draft')
  performance.clearMeasures('planner.feedback')
  performance.clearMeasures('planner.actionable')
})

describe('P09: browser-local Planner timings', () => {
  it('keeps first feedback separate from a usable response or a completed draft', () => {
    recordFeedback(press)
    recordFeedback(press)
    expect(feedback()).toHaveLength(1)
    recordReply(press, { answer: 'draft_started' })
    expect(actionable()).toHaveLength(0)
    recordDraft(press, 1, { state: 'draft', revision: 1 })
    expect(actionable()).toMatchObject([{ detail: { route: 'draft' } }])
    recordReply(press + 10, { answer: 'offline' })
    recordReply(press + 20, { answer: 'didnt_follow' })
    recordDraft(press + 30, 1, { state: 'not_drafted', revision: 1 })
    expect(actionable()).toHaveLength(1)
    recordReply(press + 40, { answer: 'setup_card' })
    expect(actionable().at(-1)).toMatchObject({ detail: { route: 'setup_card' } })
    expect(actionable()).toHaveLength(2)
    expect(feedback()[0]?.startTime).toEqual(draft()[0]?.startTime)
  })

  it('records one initial response and a later finished draft from the same press, with no content or IDs', () => {
    const answer = { answer: 'draft_started' as const, drafted_id: 'private-id', text: 'private message' }
    recordReply(press, answer)
    recordReply(press, answer)
    expect(reply()).toMatchObject([{ detail: { route: 'draft_started' } }])
    recordDraft(press, 1, { state: 'drafting', revision: 1 })
    expect(draft()).toHaveLength(0)
    recordDraft(press, 1, { state: 'draft', revision: 1 })
    recordDraft(press, 1, { state: 'draft', revision: 1 })
    expect(draft()).toMatchObject([{ detail: { route: 'draft' } }])
    expect(draft()[0]?.startTime).toEqual(reply()[0]?.startTime)
    expect(JSON.stringify([reply(), draft()])).not.toContain('private')
  })

  it('distinguishes a timeout from a failed draft and ignores a reopened or superseded card', () => {
    recordReply(press, { answer: 'offline' })
    recordDraft(null, 1, { state: 'draft', revision: 1 })
    recordDraft(press, 1, { state: 'draft', revision: 2 })
    expect(draft()).toHaveLength(0)
    recordDraft(press, 1, { state: 'not_drafted', revision: 1 })
    expect(reply()).toMatchObject([{ detail: { route: 'offline' } }])
    expect(draft()).toMatchObject([{ detail: { route: 'not_drafted' } }])
  })

  it('bounds the number of local entries and works when browser timing is unavailable', () => {
    for (let n = 1; n <= 100; n++) recordReply(press + n, { answer: 'setup_card' })
    expect(reply().length).toBeGreaterThan(0)
    expect(reply().length).toBeLessThanOrEqual(64)
    vi.stubGlobal('performance', {})
    expect(() => recordReply(Date.now(), { answer: 'reply' })).not.toThrow()
  })
})
