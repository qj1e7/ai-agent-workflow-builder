import { describe, expect, it } from 'vitest'
import setup from '../../../../contracts/fixtures/planner/answer.setup_card.json'
import slow from '../../../../contracts/fixtures/planner/answer.offline.too_slow.json'
import type { FreeReply, PlannerReply, QuestionReply, SetupCardReply } from '../../api/types'
import { startOf } from './AnswerCards'
import { draftContent, EMPTY_WHEN, readWhen, restoreDraft } from './card'
import { planThread, changedPlan, releasePlan, savedTimingAnswer } from './planThread'
import { threadReducer, type Message } from './threadState'

const plan = { ...(setup as SetupCardReply), similar: null }
const question: FreeReply = { answer: 'reply', context: 'plan', text: 'An Approver.', form: 'answer', choices: [], about: [], software: null, looked_at: [], offered: [], offer: null, parts: [], trace_id: null }
const revised = { ...plan, name: 'Weekly review', request: 'Summarise closed tickets. Call it Weekly review.' }
const reply = (id: number, answer: PlannerReply): Message => ({ kind: 'reply', reply: answer, typed: 'test', pressed: null, id })
const earlier = [reply(1, plan), { kind: 'me', id: 2, text: 'Who approves it?' } as const]

describe('a schedule question about a reopened card', () => {
  const original = startOf(plan, 'Build a report')
  const resumed = { draft_id: 'saved-7', step: 1, created_at: '', saved_at: '', content: draftContent(original.form, null) }
  const start = { ...original, draftId: resumed.draft_id, resumed }
  const card = { kind: 'card', id: 3, start } as const
  const messages = [...earlier, card]
  const form = { ...start.form, when: readWhen('Every Friday at 09:30 Singapore time') }
  const visible = { draft: resumed.draft_id, form, phase: { kind: 'open' }, keeping: 'keeps' } as const

  it('reads only the time visible on the open card, even after a local correction', () => {
    const action = savedTimingAnswer(messages, 'When will it run?', () => ({ ...visible, edited: true }))
    expect(action?.reply.text).toMatch(/Friday at 0?9:30, Singapore time/)
    expect(action?.reply.text).toMatch(/draft/i)
    expect(action?.savedCard).toBe(3)
    if (!action) throw Error('Expected a local answer')
    const sent = threadReducer({ chat: 'a', last: 3, messages }, { type: 'sent', text: 'When will it run?', chat: 'a' })
    const after = threadReducer(sent, action)
    expect(planThread(after.messages).live).toBeUndefined()
    expect(releasePlan(after.messages, () => visible)).toBe(true)
    const again = savedTimingAnswer(after.messages, 'What time does it run?', () => visible)
    expect(again?.reply.text).toBe(action.reply.text)
    expect(savedTimingAnswer([...after.messages, reply(8, plan)], 'When will it run?', () => visible)).toBeNull()
  })

  it('does not guess missing settings or promise that a manual draft runs automatically', () => {
    const ask = (when: typeof form.when) => savedTimingAnswer(messages, 'How often will it run?', () => ({ ...visible, form: { ...form, when } }))
    expect(ask(EMPTY_WHEN)?.reply.text).toMatch(/choose.*when/i)
    expect(ask({ ...EMPTY_WHEN, often: 'manual' })?.reply.text).toContain('only when you start it')
  })

  it('never answers for a closed, unrelated or missing card, a named workflow or a change', () => {
    const words = 'When will it run?'
    expect(savedTimingAnswer([], words, () => visible)).toBeNull()
    expect(savedTimingAnswer([{ ...card, start: original }], words, () => visible)).toBeNull()
    expect(savedTimingAnswer(messages, words, () => undefined)).toBeNull()
    expect(savedTimingAnswer(messages, words, () => ({ ...visible, draft: 'a different card' }))).toBeNull()
    expect(savedTimingAnswer(messages, words, () => ({ ...visible, phase: { kind: 'dropped' } }))).toBeNull()
    expect(savedTimingAnswer(messages, words, () => ({ ...visible, keeping: 'handed_over' }))).toBeNull()
    for (const sentence of ['When will Billing run?', 'When will it run? Start it now.', 'Set it to Monday.', 'When will it run and who approves it?']) {
      expect(savedTimingAnswer(messages, sentence, () => visible)).toBeNull()
    }
  })
})

describe('one plan through a conversation', () => {
  it('keeps the current card while waiting, after an explanation and through a timeout', () => {
    expect(planThread([...earlier, { kind: 'thinking', id: 3, pressed: null }]).live).toBe(1)
    expect(planThread([...earlier, reply(3, question), reply(4, slow as PlannerReply)]).live).toBe(1)
    expect(planThread([...earlier, reply(3, { ...question, context: 'cancel_choice' })]).live).toBe(1)
  })

  it('keeps only the pending time choices through a question or timeout', () => {
    const choice: FreeReply = { ...question, form: 'clarify', choices: ['10 am', '10 pm'] }
    const picked = [...earlier, reply(3, choice), reply(4, question), reply(5, slow as PlannerReply)]
    expect(planThread(picked).choice).toBe(3)
    expect(planThread([...picked, reply(6, { ...choice, choices: ['11 am', '11 pm'] })]).choice).toBe(6)
    for (const after of [revised, plan, { ...question, context: 'cancel_choice' as const }, { ...question, context: 'reset' as const }, { ...question, context: null }]) {
      expect(planThread([...picked, reply(6, after)]).choice).toBeUndefined()
    }
  })

  it('folds each earlier version into the corrected card without retiring an unrelated task', () => {
    const cards = planThread([...earlier, reply(3, question), reply(4, revised), reply(5, revised), reply(6, plan)])
    expect(cards.live).toBe(6)
    expect([...cards.replaced]).toEqual([1, 4])
    expect(cards.before.get(4)).toEqual({ id: 1, plan })
    expect(cards.before.get(5)).toEqual({ id: 4, plan: revised })
    expect(cards.before.has(6)).toBe(false)
  })

  it('keeps independent read-only help in the chat, but never a selected draft or software offer', () => {
    expect(planThread([...earlier, reply(3, { ...question, context: null })]).live).toBe(1)
    expect(planThread([...earlier, reply(3, { ...question, context: null, software: 'Grafana' })]).live).toBeUndefined()
    const saved: QuestionReply = { answer: 'question', text: 'Draft', looked_at: [], about_software: [], parts: [], trace_id: null, draft_focus: { drafted_id: 'other', revision: 1 } }
    expect(planThread([...earlier, reply(3, saved)]).live).toBeUndefined()
  })

  it('lets the server forget a card that was locally edited, dismissed or replaced by a saved card', () => {
    const card = startOf(plan, 'Build a report')
    const kept = { form: card.form, phase: { kind: 'open' }, draft: null, keeping: 'keeps' } as const
    expect(releasePlan(earlier, () => kept)).toBe(false)
    expect(releasePlan(earlier, () => ({ ...kept, edited: true }))).toBe(true)
    expect(releasePlan(earlier, () => ({ ...kept, keeping: 'handed_over' }))).toBe(true)
    expect(releasePlan(earlier, () => ({ ...kept, phase: { kind: 'dropped' } }))).toBe(true)
    expect(releasePlan([...earlier, { kind: 'card', id: 3, start: card }], () => kept)).toBe(true)
    expect(releasePlan([], () => undefined)).toBe(false)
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

  it('distinguishes the ticket title from a unique workflow name and confirms a detail edit', () => {
    const ticket = { project: 'MOCK', title: null, details: null, reminder: true, has_time: true }
    const before = { ...plan, ticket }
    const named = { ...before, name: 'Weekly review 2', ticket: { ...ticket, title: 'Weekly review' } }
    const described = { ...named, ticket: { ...named.ticket, details: 'Check the support rota' } }
    expect(changedPlan(before, named)).toBe('The ticket would be called “Weekly review”.')
    expect(changedPlan(named, described)).toBe('I’ve updated the ticket description in the plan.')
    expect(changedPlan(named, { ...named, name: 'Weekly review 3' })).toBeNull()
  })

  it('names the confirmed change and persists the complete request, even after a short instruction', () => {
    expect(changedPlan(plan, revised)).toContain('Weekly review')
    expect(startOf(revised, 'Call it Weekly review.').form.text).toBe(revised.request)
    const monday = { ...revised, rows: revised.rows.map(row => row.kind === 'schedule' ? { ...row, text: 'Mondays at 10 am Singapore time' } : row) }
    expect(changedPlan(revised, monday)).toContain('Mondays at 10 am Singapore time')
    const friday = { ...revised, rows: revised.rows.map(row => row.kind === 'schedule' ? { ...row, text: 'Every Friday at 9 am' } : row) }
    expect(changedPlan(revised, friday)).toBe('I’ve changed the plan to every Friday at 9 am.')
    expect(changedPlan(revised, revised)).toBeNull()
  })
})
