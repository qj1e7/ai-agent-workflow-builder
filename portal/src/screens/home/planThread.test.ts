import { describe, expect, it } from 'vitest'
import setup from '../../../../contracts/fixtures/planner/answer.setup_card.json'
import slow from '../../../../contracts/fixtures/planner/answer.offline.too_slow.json'
import type { FreeReply, PlannerReply, SetupCardReply } from '../../api/types'
import { startOf } from './AnswerCards'
import { draftContent, restoreDraft } from './card'
import { planThread, changedPlan } from './planThread'
import type { Message } from './threadState'

const plan = { ...(setup as SetupCardReply), similar: null }
const question: FreeReply = { answer: 'reply', context: 'plan', text: 'An Approver.', form: 'answer', choices: [], about: [], software: null, looked_at: [], offered: [], offer: null, parts: [], trace_id: null }
const revised = { ...plan, name: 'Weekly review', request: 'Summarise closed tickets. Call it Weekly review.' }
const reply = (id: number, answer: PlannerReply): Message => ({ kind: 'reply', reply: answer, typed: 'test', pressed: null, id })
const earlier = [reply(1, plan), { kind: 'me', id: 2, text: 'Who approves it?' } as const]

describe('one plan through a conversation', () => {
  it('keeps the current card while waiting, after an explanation and through a timeout', () => {
    expect(planThread([...earlier, { kind: 'thinking', id: 3, pressed: null }]).live).toBe(1)
    expect(planThread([...earlier, reply(3, question), reply(4, slow as PlannerReply)]).live).toBe(1)
  })

  it('folds each earlier version into the corrected card without retiring an unrelated task', () => {
    const cards = planThread([...earlier, reply(3, question), reply(4, revised), reply(5, revised), reply(6, plan)])
    expect(cards.live).toBe(6)
    expect([...cards.replaced]).toEqual([1, 4])
    expect(cards.before.get(4)).toEqual(plan)
    expect(cards.before.has(6)).toBe(false)
  })

  it('never picks a card after a reset, a saved draft or two plans at once', () => {
    for (const message of [reply(3, { ...question, context: 'reset' }), { kind: 'drafted', id: 3, draftedId: 'a', revision: 2 } as const, reply(3, { ...plan, also: plan })]) {
      expect(planThread([...earlier, message, reply(4, revised)]).replaced.size).toBe(0)
    }
  })

  it('keeps stated restrictions and the conflict when a corrected plan reopens', () => {
    const constraints = [{ text: 'Ask first', note: null }, { text: 'Never post to Teams', note: 'This step sends a notice.' }]
    const start = startOf({ ...revised, constraints }, 'Call it Weekly review.')
    const content = draftContent(start.form, null)
    const restored = restoreDraft({ step: 1, draft_id: 'a', created_at: '', saved_at: '', content }).form
    expect(restored.constraints).toEqual(constraints)
    expect(restored.text).toBe(revised.request)
    const bad = { ...content, form: { ...start.form, constraints: [false, {}] } }
    expect(restoreDraft({ step: 1, draft_id: 'a', created_at: '', saved_at: '', content: bad }).form.rows).toEqual([])
  })

  it('names the confirmed change and persists the complete request, even after a short instruction', () => {
    expect(changedPlan(plan, revised)).toContain('Weekly review')
    expect(startOf(revised, 'Call it Weekly review.').form.text).toBe(revised.request)
    const monday = { ...revised, rows: revised.rows.map(row => row.kind === 'schedule' ? { ...row, text: 'Mondays at 10 am Singapore time' } : row) }
    expect(changedPlan(revised, monday)).toContain('Mondays at 10 am Singapore time')
    expect(changedPlan(revised, revised)).toBeNull()
  })
})
