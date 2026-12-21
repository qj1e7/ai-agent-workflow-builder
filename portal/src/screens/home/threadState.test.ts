import { describe, expect, it } from 'vitest'
import type { CantRowView, PlannerReply, WatchlistReply } from '../../api/types'
import setupCard from '@contracts/fixtures/planner/answer.setup_card.json'
import { EMPTY_FORM } from './card'
import { askOf, chatOf, EMPTY, failedAgain, isThinking, keyForTurn, previousOf, sayInRegion, threadReducer, type Thread as ThreadState } from './threadState'

const REPLY: PlannerReply = { trace_id: null, answer: 'abilities', how_to_start: false, parts: [] }

describe('the thread', () => {
  it('shows the person’s words, then the Planner thinking, then its answer in the same place', () => {
    const sent = threadReducer(EMPTY, { type: 'sent', text: 'What can you do?', chat: 'c1' })
    expect(sent.messages.map((m) => m.kind)).toEqual(['me', 'thinking'])
    expect(isThinking(sent)).toBe(true)
    const answered = threadReducer(sent, { type: 'answered', reply: REPLY, typed: 'What can you do?' })
    expect(answered.messages.map((m) => m.kind)).toEqual(['me', 'reply'])
    expect(isThinking(answered)).toBe(false)
  })

  it('takes a failed send back out, so nothing the person did not get an answer to stays in the thread', () => {
    const failed = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'x', chat: 'c1' }), { type: 'failed' })
    expect(failed.messages).toEqual([])
  })

  it('keeps earlier turns when a later one fails', () => {
    const first = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'a', chat: 'c1' }), { type: 'answered', reply: REPLY, typed: 'a' })
    const failed = threadReducer(threadReducer(first, { type: 'sent', text: 'b', chat: 'c1' }), { type: 'failed' })
    expect(failed.messages.map((m) => m.kind)).toEqual(['me', 'reply'])
  })

  it('gives every message its own id, and New chat clears them all', () => {
    const two = threadReducer(threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'a', chat: 'c1' }), { type: 'answered', reply: REPLY, typed: 'a' }), { type: 'sent', text: 'b', chat: 'c1' })
    expect(new Set(two.messages.map((m) => m.id)).size).toBe(4)
    expect(threadReducer(two, { type: 'new_chat' })).toEqual(EMPTY)
  })

  it('hands the next typed request the turn before it: the words, the software it named, the text it answered with, and the kind of answer it was', () => {
    const ask = (reply: PlannerReply, typed: string) => threadReducer(threadReducer(EMPTY, { type: 'sent', text: typed, chat: 'c1' }), { type: 'answered', reply, typed })
    expect(previousOf(EMPTY)).toBeNull()
    const watch = ask({ trace_id: null, answer: 'watchlist', word: 'version', software: 'FastAPI', already_listed: null, also: null, covers: [], parts: [] }, 'Is there a newer FastAPI?')
    expect(previousOf(watch)).toEqual({ request: 'Is there a newer FastAPI?', software: 'FastAPI', answer: null, kind: 'watchlist', trace_id: null })
    const said = ask({ trace_id: null, answer: 'question', text: 'LangGraph is at 1.2.14.', looked_at: ['watchlist'], about_software: [], parts: [] }, 'What is the newest version of LangGraph?')
    expect(previousOf(said)).toEqual({ request: 'What is the newest version of LangGraph?', software: null, answer: 'LangGraph is at 1.2.14.', kind: 'question', trace_id: null })
    expect(previousOf(ask({ trace_id: null, answer: 'offline', why: 'trouble', message: 'x', starters: [], parts: [] }, 'x'))).toBeNull()
  })

  it('hands back the whole request the Planner composed, so a second correction changes the first one’s result (ADR 0083)', () => {
    const composed = 'Fridays at 9 am Singapore time, list the open bugs in KAN in one new ticket in KAN.'
    const card = { ...(setupCard as PlannerReply), request: composed } as PlannerReply
    const thread = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'Actually, Fridays at 9 am Singapore time.', chat: 'c1' }), { type: 'answered', reply: card, typed: 'Actually, Fridays at 9 am Singapore time.' })
    expect(previousOf(thread)?.request).toBe(composed)
    const plain = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'List open bugs', chat: 'c1' }), { type: 'answered', reply: setupCard as PlannerReply, typed: 'List open bugs' })
    expect(previousOf(plain)?.request, 'an answer read from the typed words alone hands back those words').toBe('List open bugs')
  })

  it('passes over offline answers, so a retry, a changed request or a second failure still follows the task (C10)', () => {
    const offline: PlannerReply = { trace_id: null, answer: 'offline', why: 'too_slow', message: 'x', starters: [], parts: [] }
    const asked: PlannerReply = { trace_id: 't1', answer: 'reply', form: 'clarify', text: 'Which day should it run?', choices: [], offer: null, looked_at: [], about: [], software: null, offered: [], parts: [] }
    const turn = (thread: ThreadState, typed: string, reply: PlannerReply) => threadReducer(threadReducer(thread, { type: 'sent', text: typed, chat: 'c1' }), { type: 'answered', reply, typed, chat: 'c1' })
    const task = turn(EMPTY, 'Schedule my Jira report for KAN', asked)
    const before = previousOf(task)
    expect(before).toMatchObject({ request: 'Schedule my Jira report for KAN', answer: 'Which day should it run?', kind: 'reply_clarify' })
    const once = turn(task, 'Friday at 9 am', offline)
    expect(previousOf(once)).toEqual(before)
    expect(askOf('Friday at 9 am', once)).toEqual({ text: 'Friday at 9 am', previous: before })
    expect(previousOf(turn(once, 'Friday at 9 am', offline)), 'a second failure in a row').toEqual(before)
    expect(previousOf(threadReducer(once, { type: 'new_chat', chat: 'c2' })), 'New chat starts clean').toBeNull()
  })

  it('hands over the one software any answer named, so “keep track of it” after it means that software', () => {
    const softwareAfter = (reply: PlannerReply) => previousOf(threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'x', chat: 'c1' }), { type: 'answered', reply, typed: 'x' }))?.software
    const watch: WatchlistReply = { trace_id: null, answer: 'watchlist', word: 'add', software: 'Node Js', already_listed: null, also: null, covers: [], parts: [] }
    const crossed: CantRowView = { kind: 'look_for', text: 'keep track of it', note: 'I didn’t follow this part.', needs: null, system: null, instead: null, unsupported: false }
    expect(softwareAfter({ trace_id: null, answer: 'cant', cant: [crossed], alternative: watch, draft_words: null, parts: [] })).toBe('Node Js')
    expect(softwareAfter({ trace_id: null, answer: 'cant', cant: [crossed], alternative: null, draft_words: null, parts: [] })).toBeNull()
    const about = (names: string[]): PlannerReply => ({ trace_id: null, answer: 'question', text: 'Redis is up to date.', looked_at: ['watchlist'], about_software: names, parts: [] })
    expect(softwareAfter(about(['Redis']))).toBe('Redis')
    expect(softwareAfter(about(['Redis', 'n8n']))).toBeNull()
    const match = (name: string) => ({ software_id: `sw_${name}`, name, source: `x/${name}` })
    const removal = (matches: { software_id: string; name: string; source: string }[]): PlannerReply => ({ trace_id: null, answer: 'remove_software', software: 'node.js', matches, watched: [], parts: [] })
    expect(softwareAfter(removal([match('Node.js')]))).toBe('Node.js')
    expect(softwareAfter(removal([]))).toBe('node.js')
    expect(softwareAfter(removal([match('Node.js'), match('node')]))).toBeNull()
  })

  it('hands the next message the trace of the answer before it, so typing again soon after flags that answer', () => {
    const traced: PlannerReply = { ...REPLY, trace_id: '019a8c3e5b2f7c41a3d29e6f0b7d1c55' }
    const answered = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'a', chat: 'c1' }), { type: 'answered', reply: traced, typed: 'a' })
    expect(previousOf(answered)?.trace_id).toBe('019a8c3e5b2f7c41a3d29e6f0b7d1c55')
    const chip = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'a', chat: 'c1' }), { type: 'answered', reply: REPLY, typed: 'a' })
    expect(previousOf(chip)?.trace_id).toBeNull()
  })

  it('sends tapped words with the turn before, so a choice after a clarifying question says so', () => {
    expect(askOf('Redis', EMPTY)).toEqual({ text: 'Redis' })
    const clarify: PlannerReply = { trace_id: null, answer: 'reply', form: 'clarify', text: 'Which software?', choices: ['Redis', 'Kafka'], offer: null, looked_at: [], about: [], offered: [], software: null, parts: [] }
    const asked = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'watch it', chat: 'c1' }), { type: 'answered', reply: clarify, typed: 'watch it' })
    expect(askOf('Redis', asked)).toEqual({ text: 'Redis', previous: { request: 'watch it', software: null, answer: 'Which software?', kind: 'reply_clarify', trace_id: null } })
  })

  it('does not hand over a request that has no answer yet', () => {
    expect(previousOf(threadReducer(EMPTY, { type: 'sent', text: 'a', chat: 'c1' }))).toBeNull()
  })

  it('opens a resumed draft as a card after the conversation, keeping every turn before it', () => {
    const talked = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'a', chat: 'c1' }), { type: 'answered', reply: REPLY, typed: 'a' })
    const resumed = threadReducer(talked, { type: 'resumed', start: { form: EMPTY_FORM, plan: null, draftId: 'drf-1', similar: null } })
    expect(resumed.messages.map((m) => m.kind)).toEqual(['me', 'reply', 'card'])
    expect(resumed.messages.at(-1)?.id).toBe(resumed.last)
    expect(resumed.last).toBeGreaterThan(talked.last)
  })

  it('answers Which software is behind? at once from the watchlist, never thinking, and never as the turn the next request follows on from', () => {
    const talked = threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'a', chat: 'c1' }), { type: 'answered', reply: REPLY, typed: 'a' })
    const asked = threadReducer(talked, { type: 'asked_behind', text: 'Which software is behind?' })
    expect(asked.messages.map((m) => m.kind)).toEqual(['me', 'reply', 'me', 'behind'])
    expect(isThinking(asked)).toBe(false)
    expect(asked.messages.at(-1)?.id).toBe(asked.last)
    expect(previousOf(asked)).toEqual(previousOf(talked))
  })
})

describe('the turn before, for a free reply', () => {
  const free = (form: 'answer' | 'clarify' | 'cant', text: string, software: string | null = null): PlannerReply => ({ trace_id: null, answer: 'reply', form, text, choices: form === 'clarify' ? ['a', 'b'] : [], offer: null, looked_at: [], about: [], offered: [], software, parts: [] })
  const after = (reply: PlannerReply) => previousOf(threadReducer(threadReducer(EMPTY, { type: 'sent', text: 'hmm', chat: 'c1' }), { type: 'answered', reply, typed: 'hmm' }))

  it('sends the one software the reply’s request named, so “keep track of it” after it means that software', () => {
    expect(after(free('clarify', 'What would you like to do with node js?', 'node js'))?.software).toBe('node js')
    expect(after(free('answer', 'I can’t look that up yet.', 'node js'))?.software).toBe('node js')
    expect(after(free('answer', 'Type what you want.'))?.software).toBeNull()
  })

  it('sends a clarifying question as reply_clarify, with its words, so the runtime refuses a second one in a row', () => {
    expect(after(free('clarify', 'Which one?'))).toEqual({ request: 'hmm', software: null, answer: 'Which one?', kind: 'reply_clarify', trace_id: null })
  })

  it('sends an answer and a can’t as plain reply, with their words', () => {
    expect(after(free('answer', 'Type what you want.'))).toMatchObject({ answer: 'Type what you want.', kind: 'reply' })
    expect(after(free('cant', 'I can’t send email yet.'))).toMatchObject({ answer: 'I can’t send email yet.', kind: 'reply' })
  })

  it('carries no words from the fallback card', () => {
    expect(after({ trace_id: null, answer: 'didnt_follow', parts: [] })).toMatchObject({ answer: null, kind: 'didnt_follow' })
  })
})

describe('the chat a message goes in', () => {
  const fresh = (...ids: string[]) => () => ids.shift() ?? 'none left'

  it('is made with the first message and kept for every message after it', () => {
    expect(chatOf(EMPTY, fresh('c1'))).toBe('c1')
    const first = threadReducer(EMPTY, { type: 'sent', text: 'a', chat: 'c1' })
    const answered = threadReducer(first, { type: 'answered', reply: REPLY, typed: 'a' })
    expect(chatOf(answered, fresh('c2'))).toBe('c1')
    expect(threadReducer(answered, { type: 'sent', text: 'b', chat: 'c2' }).chat).toBe('c1')
  })

  it('is a new one after New chat', () => {
    const talked = threadReducer(EMPTY, { type: 'sent', text: 'a', chat: 'c1' })
    const cleared = threadReducer(talked, { type: 'new_chat' })
    expect(chatOf(cleared, fresh('c2'))).toBe('c2')
    expect(threadReducer(cleared, { type: 'sent', text: 'b', chat: 'c2' }).chat).toBe('c2')
  })

  it('outlives a send that failed, a resumed card and an answer read from the watchlist', () => {
    const talked = threadReducer(EMPTY, { type: 'sent', text: 'a', chat: 'c1' })
    const failed = threadReducer(talked, { type: 'failed' })
    const behind = threadReducer(failed, { type: 'asked_behind', text: 'Which software is behind?' })
    const resumed = threadReducer(behind, { type: 'resumed', start: { form: EMPTY_FORM, plan: null, draftId: 'drf-1', similar: null } })
    const arrived = threadReducer(resumed, { type: 'arrived', reply: REPLY })
    expect(arrived.chat).toBe('c1')
  })

  it('is a UUID, as the platform takes, and a different one for each new chat', () => {
    const one = chatOf(EMPTY)
    expect(one).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/)
    expect(chatOf(EMPTY)).not.toBe(one)
  })
})

describe('the thread’s one polite region', () => {
  it('reads the newest answer’s sentence as it is now, so its count is the one the card above shows', () => {
    const first = sayInRegion(null, 4, 'Here’s what I understood. Pick the 3 missing parts.')
    const counted = sayInRegion(first, 4, 'Here’s what I understood. Pick the 2 missing parts.')
    expect(counted?.text, 'the card counted its open parts').toBe('Here’s what I understood. Pick the 2 missing parts.')
    expect(sayInRegion(counted, 4, 'Here’s what I understood. Pick the 2 missing parts.'), 'the same words say nothing new').toBe(counted)
    expect(sayInRegion(counted, 6, 'Nothing needs you.'), 'a newer answer replaces it').toEqual({ id: 6, text: 'Nothing needs you.' })
  })
})

describe('a second failed read in a row (C16)', () => {
  const offline = (why: 'too_slow' | 'trouble' | 'no_model'): PlannerReply => ({ trace_id: null, answer: 'offline', why, message: 'x', starters: [], parts: [] })
  const turn = (thread: ThreadState, typed: string, reply: PlannerReply) => threadReducer(threadReducer(thread, { type: 'sent', text: typed, chat: 'c1' }), { type: 'answered', reply, typed })
  const againAt = (thread: ThreadState): boolean[] => thread.messages.map((_, index) => failedAgain(thread.messages, index))

  it('counts only an answer whose answer before failed to read the same words', () => {
    const twice = turn(turn(EMPTY, 'Sum up closed bugs', offline('too_slow')), ' Sum up closed bugs ', offline('trouble'))
    expect(againAt(twice)).toEqual([false, false, false, true])
    expect(againAt(turn(twice, 'Sum up closed bugs', offline('too_slow'))).at(-1), 'a third is again too').toBe(true)
  })

  it('never counts other words, an answer in between, or the AI model’s own trouble', () => {
    expect(againAt(turn(turn(EMPTY, 'a', offline('too_slow')), 'b', offline('too_slow'))).at(-1)).toBe(false)
    expect(againAt(turn(turn(turn(EMPTY, 'a', offline('too_slow')), 'b', REPLY), 'a', offline('too_slow'))).at(-1)).toBe(false)
    expect(againAt(turn(turn(EMPTY, 'a', offline('no_model')), 'a', offline('too_slow'))).at(-1)).toBe(false)
    expect(againAt(turn(turn(EMPTY, 'a', offline('too_slow')), 'a', offline('no_model'))).at(-1)).toBe(false)
  })
})

describe('a card asked for from a chat', () => {
  it('joins a chat with no id yet, which takes the id, and never another chat', () => {
    const card = { type: 'draft_card', draftedId: 'dw_1', revision: 3, chat: 'c1' } as const
    expect(threadReducer(EMPTY, card).chat).toBe('c1')
    expect(threadReducer(EMPTY, card).messages).toHaveLength(1)
    const elsewhere = threadReducer(EMPTY, { type: 'new_chat', chat: 'c2' })
    expect(threadReducer(elsewhere, card)).toBe(elsewhere)
  })

  it('gives each card that joins the thread the chat’s id, so a card always knows its chat', () => {
    expect(threadReducer(EMPTY, { type: 'arrived', reply: REPLY, chat: 'c1' }).chat).toBe('c1')
    expect(threadReducer(EMPTY, { type: 'resumed', start: { form: EMPTY_FORM, plan: null, draftId: 'drf-1', similar: null }, chat: 'c1' }).chat).toBe('c1')
    expect(threadReducer(EMPTY, { type: 'asked_behind', text: 'Which software is behind?', chat: 'c1' }).chat).toBe('c1')
    expect(threadReducer(EMPTY, { type: 'change_sent', chat: 'c1' })).toEqual({ ...EMPTY, chat: 'c1' })
  })
})

describe('the key a turn goes with (C11)', () => {
  const counter = () => {
    let n = 0
    return () => `k${String((n += 1))}`
  }

  it('reuses a lost turn’s key only for the same words in the same chat', () => {
    const fresh = counter()
    const lost = keyForTurn(null, 'c1', 'Sum up closed bugs', fresh)
    expect(lost).toEqual({ chat: 'c1', text: 'Sum up closed bugs', key: 'k1' })
    expect(keyForTurn(lost, 'c1', ' Sum up closed bugs ', fresh)).toBe(lost)
    expect(keyForTurn(lost, 'c1', 'Sum up open bugs', fresh).key, 'other words').toBe('k2')
    expect(keyForTurn(lost, 'c2', 'Sum up closed bugs', fresh).key, 'another chat').toBe('k3')
    expect(keyForTurn(null, 'c1', 'Sum up closed bugs', fresh).key, 'nothing was lost').toBe('k4')
  })
})
