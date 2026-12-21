import { describe, expect, it } from 'vitest'
import type { PlannerReply } from '../../api/types'
import { offeredOf, withOffered } from './offered'
import { EMPTY, threadReducer, type Thread } from './threadState'

const WHICH: PlannerReply = {
  trace_id: null,
  answer: 'reply',
  form: 'clarify',
  text: 'Which one? Tap it.',
  choices: ['Release check', 'Weekly review'],
  offer: null,
  looked_at: [],
  about: [],
  software: null,
  offered: ['uc_release', 'uc_weekly'],
  parts: [],
}
const OFFLINE: PlannerReply = { trace_id: null, answer: 'offline', why: 'too_slow', message: 'x', starters: [], parts: [] }
const CARD: PlannerReply = { trace_id: null, answer: 'abilities', how_to_start: false, parts: [] }

const turn = (thread: Thread, typed: string, reply: PlannerReply): Thread =>
  threadReducer(threadReducer(thread, { type: 'sent', text: typed, chat: 'c1' }), { type: 'answered', reply, typed, chat: 'c1' })

describe('the workflows a reply listed to pick from (C06)', () => {
  const asked = turn(EMPTY, 'Change the other one.', WHICH)

  it('goes back with the next message, in the order shown', () => {
    expect(offeredOf(asked)).toEqual(['uc_release', 'uc_weekly'])
    expect(withOffered({ text: 'The second one.', previous: { request: 'Change the other one.' } }, asked).previous?.offered).toEqual(['uc_release', 'uc_weekly'])
  })

  it('still goes back with a retry after an offline answer, and a second one', () => {
    const once = turn(asked, 'The second one.', OFFLINE)
    expect(offeredOf(once)).toEqual(['uc_release', 'uc_weekly'])
    expect(offeredOf(turn(once, 'The second one.', OFFLINE))).toEqual(['uc_release', 'uc_weekly'])
  })

  it('is gone once another answer came, and with New chat', () => {
    expect(offeredOf(turn(asked, 'What can you do?', CARD))).toEqual([])
    expect(offeredOf(threadReducer(asked, { type: 'new_chat', chat: 'c2' }))).toEqual([])
  })
})
