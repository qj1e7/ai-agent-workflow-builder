import { describe, expect, it } from 'vitest'
import type { PlannerReply } from '../../api/types'
import type { PanelItem } from '../../ui/sidePanel'
import { deskOf, desksReducer, EMPTY_DESK, HISTORY_MAX, panelOf, type DeskAction, type Desks } from './chatState'
import { isThinking } from './threadState'

const REPLY: PlannerReply = { trace_id: null, answer: 'abilities', how_to_start: false, parts: [] }

const run = (actions: readonly (readonly [string, DeskAction])[], from: Desks = {}): Desks => actions.reduce((desks, [user, action]) => desksReducer(desks, { user, action }), from)

describe('the chat each person keeps', () => {
  it('starts every person with an empty chat', () => {
    expect(deskOf({}, 'alice')).toBe(EMPTY_DESK)
  })

  it('keeps the conversation while the person is elsewhere, because nothing but the person’s own actions changes it', () => {
    const desks = run([
      ['alice', { type: 'sent', text: 'Check my workflows', chat: 'c1' }],
      ['alice', { type: 'answered', reply: REPLY, typed: 'Check my workflows' }],
    ])
    expect(deskOf(desks, 'alice').thread.messages.map((m) => m.kind)).toEqual(['me', 'reply'])
    expect(deskOf(desks, 'alice')).toBe(deskOf(run([], desks), 'alice'))
  })

  it('never shows one person’s chat to another, and gives it back when the first comes back (ROLE-own-chat)', () => {
    const asAlice = run([
      ['alice', { type: 'sent', text: 'Check my workflows', chat: 'c1' }],
      ['alice', { type: 'answered', reply: REPLY, typed: 'Check my workflows' }],
    ])
    expect(deskOf(asAlice, 'bob').thread.messages).toEqual([])
    const asBob = run([['bob', { type: 'sent', text: 'What did I decide before?', chat: 'c1' }]], asAlice)
    expect(deskOf(asBob, 'bob').thread.messages.map((m) => m.kind === 'me' && m.text)).toEqual(['What did I decide before?', false])
    expect(deskOf(asBob, 'alice').thread.messages.map((m) => m.kind === 'me' && m.text)).toEqual(['Check my workflows', false])
  })

  it('puts an answer in the chat of the person who asked, even when someone else is signed in by the time it arrives', () => {
    const desks = run([
      ['alice', { type: 'sent', text: 'Check my workflows', chat: 'c1' }],
      ['bob', { type: 'typed', text: 'hello' }],
      ['alice', { type: 'answered', reply: REPLY, typed: 'Check my workflows' }],
    ])
    expect(isThinking(deskOf(desks, 'alice').thread)).toBe(false)
    expect(deskOf(desks, 'bob').thread.messages).toEqual([])
    expect(deskOf(desks, 'bob').text).toBe('hello')
  })

  it('empties the box when a message is sent, and puts the words back when the send fails', () => {
    const sent = run([
      ['alice', { type: 'typed', text: 'Watch Redis' }],
      ['alice', { type: 'sent', text: 'Watch Redis', chat: 'c1' }],
    ])
    expect(deskOf(sent, 'alice').text).toBe('')
    const failed = run(
      [
        ['alice', { type: 'failed' }],
        ['alice', { type: 'typed', text: 'Watch Redis' }],
        ['alice', { type: 'problem', problem: 'That didn’t send. Try again.' }],
      ],
      sent,
    )
    expect(deskOf(failed, 'alice')).toMatchObject({ text: 'Watch Redis', problem: 'That didn’t send. Try again.' })
    expect(deskOf(failed, 'alice').thread.messages).toEqual([])
  })

  it('clears only that person’s chat on New chat, and leaves a note for them to read once', () => {
    const both = run([
      ['alice', { type: 'sent', text: 'a', chat: 'c1' }],
      ['bob', { type: 'sent', text: 'b', chat: 'c1' }],
    ])
    const cleared = run(
      [
        ['alice', { type: 'new_chat' }],
        ['alice', { type: 'note', text: 'Your draft is saved. Find it under Saved drafts.' }],
      ],
      both,
    )
    expect(deskOf(cleared, 'alice').thread.messages).toEqual([])
    expect(deskOf(cleared, 'alice').note?.text).toBe('Your draft is saved. Find it under Saved drafts.')
    expect(deskOf(cleared, 'bob').thread.messages).toHaveLength(2)
    expect(deskOf(run([['alice', { type: 'note_read' }]], cleared), 'alice').note).toBeNull()
  })

  it('shows a repeated note afresh, with a new id', () => {
    const once = run([['alice', { type: 'note', text: 'x' }]])
    const twice = run([['alice', { type: 'note', text: 'x' }]], once)
    expect(deskOf(twice, 'alice').note?.id).toBeGreaterThan(deskOf(once, 'alice').note?.id ?? 0)
  })
})

const NEEDS: PanelItem = { kind: 'needs' }
const WORKFLOWS: PanelItem = { kind: 'workflows' }
const flow = (id: string): PanelItem => ({ kind: 'workflow', id })
const shownBy = (desks: Desks, user = 'alice') => panelOf(deskOf(desks, user).panel)

describe('the side panel’s short history', () => {
  it('starts closed, with nothing to go back to', () => {
    expect(shownBy({})).toBeNull()
  })

  it('opens one item from the chat, replacing whatever was open', () => {
    const desks = run([
      ['alice', { type: 'panel_open', item: NEEDS, from: 1 }],
      ['alice', { type: 'panel_open', item: flow('a'), from: 0 }],
    ])
    expect(shownBy(desks)).toEqual({ item: flow('a'), from: 0, previous: null, root: flow('a') })
  })

  it('keeps the list when an item opens from inside it, so Back returns to the list', () => {
    const desks = run([
      ['alice', { type: 'panel_open', item: WORKFLOWS, from: 2 }],
      ['alice', { type: 'panel_push', item: flow('a') }],
    ])
    expect(shownBy(desks)).toEqual({ item: flow('a'), from: 2, previous: WORKFLOWS, root: WORKFLOWS })
    const back = run([['alice', { type: 'panel_back' }]], desks)
    expect(shownBy(back)).toEqual({ item: WORKFLOWS, from: 2, previous: null, root: WORKFLOWS })
  })

  it('does not add the item it already shows, and cuts back to an item it already holds', () => {
    const base = run([
      ['alice', { type: 'panel_open', item: NEEDS, from: 0 }],
      ['alice', { type: 'panel_push', item: flow('a') }],
      ['alice', { type: 'panel_push', item: flow('a') }],
    ])
    expect(shownBy(base)?.previous).toEqual(NEEDS)
    const again = run([['alice', { type: 'panel_push', item: NEEDS }]], base)
    expect(shownBy(again)).toEqual({ item: NEEDS, from: 0, previous: null, root: NEEDS })
  })

  it('has nothing to go back to at the first item, and Back there changes nothing', () => {
    const desks = run([['alice', { type: 'panel_open', item: NEEDS, from: 0 }]])
    expect(shownBy(run([['alice', { type: 'panel_back' }]], desks))).toEqual(shownBy(desks))
  })

  it('keeps only the last few, so it stays short', () => {
    const pushes = Array.from({ length: HISTORY_MAX + 3 }, (_, i): readonly [string, DeskAction] => ['alice', { type: 'panel_push', item: flow(String(i)) }])
    const desks = run([['alice', { type: 'panel_open', item: NEEDS, from: 0 }], ...pushes])
    expect(deskOf(desks, 'alice').panel?.stack).toHaveLength(HISTORY_MAX)
    expect(shownBy(desks)?.item).toEqual(flow(String(HISTORY_MAX + 2)))
  })

  it('closes on Close and on New chat, for that person only', () => {
    const both = run([
      ['alice', { type: 'panel_open', item: NEEDS, from: 0 }],
      ['bob', { type: 'panel_open', item: WORKFLOWS, from: 0 }],
    ])
    expect(shownBy(run([['alice', { type: 'panel_close' }]], both))).toBeNull()
    expect(shownBy(run([['alice', { type: 'new_chat' }]], both))).toBeNull()
    expect(shownBy(run([['alice', { type: 'panel_close' }]], both), 'bob')?.item).toEqual(WORKFLOWS)
  })

  it('shows each person their own panel (ROLE-own-chat)', () => {
    const desks = run([['alice', { type: 'panel_open', item: NEEDS, from: 0 }]])
    expect(shownBy(desks, 'bob')).toBeNull()
  })
})

describe('a reply that comes back after New chat (review F03)', () => {
  const ANSWER_A: PlannerReply = { trace_id: null, answer: 'reply', form: 'answer', text: 'Answer to A only', software: null, about: [] } as unknown as PlannerReply
  const ANSWER_B: PlannerReply = { trace_id: null, answer: 'reply', form: 'answer', text: 'Answer to B', software: null, about: [] } as unknown as PlannerReply
  const twoChats = run([
    ['alice', { type: 'sent', text: 'A', chat: 'chat-a' }],
    ['alice', { type: 'new_chat' }],
    ['alice', { type: 'sent', text: 'B', chat: 'chat-b' }],
  ])
  const shown = (desks: Desks) => deskOf(desks, 'alice').thread.messages.map((m) => (m.kind === 'me' ? m.text : m.kind === 'reply' ? `${m.typed}:${(m.reply as { text?: string }).text ?? ''}` : m.kind))

  it('drops the answer to A, whichever arrives first, and keeps B’s answer under B', () => {
    const aFirst = run(
      [
        ['alice', { type: 'answered', reply: ANSWER_A, typed: 'A', chat: 'chat-a' }],
        ['alice', { type: 'answered', reply: ANSWER_B, typed: 'B', chat: 'chat-b' }],
      ],
      twoChats,
    )
    const bFirst = run(
      [
        ['alice', { type: 'answered', reply: ANSWER_B, typed: 'B', chat: 'chat-b' }],
        ['alice', { type: 'answered', reply: ANSWER_A, typed: 'A', chat: 'chat-a' }],
      ],
      twoChats,
    )
    expect(shown(aFirst)).toEqual(['B', 'B:Answer to B'])
    expect(shown(bFirst)).toEqual(['B', 'B:Answer to B'])
  })

  it('drops a failure of A, so B’s request, its box and its line stay as they are', () => {
    const failed = run([['alice', { type: 'failed', chat: 'chat-a', restore: 'A', problem: 'That didn’t send. Try again.' }]], twoChats)
    expect(shown(failed)).toEqual(['B', 'thinking'])
    expect(deskOf(failed, 'alice')).toMatchObject({ text: '', problem: null })
  })

  it('takes back the request and restores the box when the chat shown is the one that failed', () => {
    const failed = run([['alice', { type: 'failed', chat: 'chat-b', restore: 'B', problem: 'That didn’t send. Try again.' }]], twoChats)
    expect(shown(failed)).toEqual([])
    expect(deskOf(failed, 'alice')).toMatchObject({ text: 'B', problem: 'That didn’t send. Try again.' })
  })
})

describe('an example or a chip sent while words wait in the box (review F23)', () => {
  it('keeps the words in the box when it is sent, and when it fails', () => {
    const sent = run([
      ['alice', { type: 'typed', text: 'my own request' }],
      ['alice', { type: 'sent', text: 'Keep track of the LangGraph version', chat: 'c1', keepsBox: true }],
    ])
    expect(deskOf(sent, 'alice').text).toBe('my own request')
    const failed = run([['alice', { type: 'failed', chat: 'c1', restore: null, problem: 'That didn’t send. Try again.' }]], sent)
    expect(deskOf(failed, 'alice')).toMatchObject({ text: 'my own request', problem: 'That didn’t send. Try again.' })
  })
})

it('clears the hint and keeps the words when Ask for a change selects the draft', () => {
  const changing = { draftedId: 'dw_1', name: 'Daily check', revision: 4 }
  const text = 'Use Jira instead.'
  const selected = run([
    ['alice', { type: 'typed', text }],
    ['alice', { type: 'problem', problem: 'Choose Ask for a change.' }],
    ['alice', { type: 'change_start', changing }],
  ])
  expect(deskOf(selected, 'alice')).toMatchObject({ text, changing, problem: null })
})

describe('a change sent from one chat that answers after New chat (C12)', () => {
  const changing = { draftedId: 'dw_1', name: 'Release check', revision: 2 }
  const inChatA = run([
    ['alice', { type: 'change_start', changing }],
    ['alice', { type: 'typed', text: 'post at 10 instead' }],
    ['alice', { type: 'change_sent', chat: 'chat-a' }],
  ])
  const inChatB = run(
    [
      ['alice', { type: 'new_chat', chat: 'chat-b' }],
      ['alice', { type: 'typed', text: 'my next request' }],
    ],
    inChatA,
  )
  const late = (action: DeskAction) => deskOf(run([['alice', action]], inChatB), 'alice')

  it('names the chat it was sent from, which a chat with no id yet takes', () => {
    expect(deskOf(inChatA, 'alice').thread.chat).toBe('chat-a')
    expect(deskOf(inChatB, 'alice').thread.chat).toBe('chat-b')
  })

  it('drops the saved change, its refusal and its new revision’s card, so chat B keeps its box, line and target', () => {
    for (const action of [
      { type: 'changed', chat: 'chat-a', text: 'post at 10 instead', draftedId: 'dw_1', revision: 3 },
      { type: 'problem', chat: 'chat-a', problem: 'It’s still drafting.' },
      { type: 'change_conflict', chat: 'chat-a', draftedId: 'dw_1', revision: 3, newest: 3, name: null, problem: 'The draft changed.' },
      { type: 'draft_card', chat: 'chat-a', draftedId: 'dw_1', revision: 3 },
    ] satisfies DeskAction[]) {
      expect(late(action), action.type).toEqual(deskOf(inChatB, 'alice'))
    }
  })

  it('lands in the chat it was sent from', () => {
    const saved = deskOf(run([['alice', { type: 'changed', chat: 'chat-a', text: 'post at 10 instead', draftedId: 'dw_1', revision: 3 }]], inChatA), 'alice')
    expect(saved).toMatchObject({ text: '', problem: null, changing: null })
    expect(saved.thread.messages.map((m) => m.kind)).toEqual(['me', 'drafted'])
  })
})

describe('a change of a revision that is no longer the newest (C13)', () => {
  const changing = { draftedId: 'dw_1', name: 'Release check', revision: 2 }
  const sent = run([
    ['alice', { type: 'change_start', changing }],
    ['alice', { type: 'typed', text: 'post at 10 instead' }],
    ['alice', { type: 'change_sent', chat: 'chat-a' }],
  ])
  const conflict: DeskAction = { type: 'change_conflict', chat: 'chat-a', draftedId: 'dw_1', revision: 3, newest: 4, name: 'Release check v2', problem: 'The draft changed.' }

  it('shows the newest revision’s card, keeps the words, and only then moves the target to that revision', () => {
    const desk = deskOf(run([['alice', conflict]], sent), 'alice')
    expect(desk.thread.messages).toEqual([{ kind: 'drafted', id: 1, draftedId: 'dw_1', revision: 3 }])
    expect(desk).toMatchObject({ text: 'post at 10 instead', problem: 'The draft changed.', changing: { draftedId: 'dw_1', name: 'Release check v2', revision: 4 } })
  })

  it('shows a card already in the chat once, and leaves alone a target they moved to another draft', () => {
    const twice = deskOf(run([['alice', conflict], ['alice', conflict]], sent), 'alice')
    expect(twice.thread.messages).toHaveLength(1)
    const other = { draftedId: 'dw_2', name: 'Leavers', revision: 1 }
    const moved = deskOf(run([['alice', { type: 'change_start', changing: other }], ['alice', conflict]], sent), 'alice')
    expect(moved.changing).toEqual(other)
  })

  it('clears the line under the box when the change is sent again', () => {
    const again = deskOf(run([['alice', conflict], ['alice', { type: 'change_sent', chat: 'chat-a' }]], sent), 'alice')
    expect(again.problem).toBeNull()
  })
})

describe('the turn whose answer was lost (C11)', () => {
  const lost = { chat: 'c1', text: 'Sum up closed bugs', key: 'k1' }
  const failed = run([
    ['alice', { type: 'sent', text: lost.text, chat: 'c1' }],
    ['alice', { type: 'failed', chat: 'c1', restore: lost.text, problem: 'x', lost }],
  ])

  it('is kept for the person whose send failed, and nobody else', () => {
    expect(deskOf(failed, 'alice').lost).toEqual(lost)
    expect(deskOf(failed, 'bob').lost ?? null).toBeNull()
  })

  it('is forgotten once an answer in that chat arrives, and by New chat', () => {
    const answered = run([['alice', { type: 'sent', text: lost.text, chat: 'c1' }], ['alice', { type: 'answered', reply: REPLY, typed: lost.text, chat: 'c1' }]], failed)
    expect(deskOf(answered, 'alice').lost).toBeNull()
    expect(deskOf(run([['alice', { type: 'new_chat', chat: 'c2' }]], failed), 'alice').lost).toBeNull()
  })

  it('stays when an answer for another chat arrives late', () => {
    const late = run([['alice', { type: 'answered', reply: REPLY, typed: 'b', chat: 'c0' }]], failed)
    expect(deskOf(late, 'alice').lost).toEqual(lost)
  })
})
