import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { PlannerReply } from '../../api/types'
import { EMPTY_FORM } from './card'
import { ChatProvider, clearAfterSaves, DRAFT_NOT_SAVED, DRAFT_SAVED, newWorkflowOf, OUTCOME_UNKNOWN, RATE_LIMITED, SEND_FAILED, sendProblem, useChat, type Chat } from './ChatProvider'
import { newCardMemory } from './cardMemory'
import { desksReducer, type Desks } from './chatState'

const REPLY: PlannerReply = { trace_id: null, answer: 'abilities', how_to_start: false, parts: [] }
const ALICES = desksReducer(
  desksReducer({}, { user: 'alice', action: { type: 'sent', text: 'Check my workflows', chat: 'c1' } }),
  { user: 'alice', action: { type: 'answered', reply: REPLY, typed: 'Check my workflows' } },
)

function Probe() {
  const chat = useChat()
  return <p>{chat.thread.messages.map((message) => (message.kind === 'me' ? `me:${message.text}` : message.kind)).join(',') || 'empty'}</p>
}

function draw(signedInAs: string, initial: Desks): string {
  const session = createDevSession({ getItem: () => signedInAs, setItem: () => undefined })
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <ChatProvider initial={initial}>
          <Probe />
        </ChatProvider>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

function Grab({ onChat }: { onChat: (chat: Chat) => void }) {
  onChat(useChat())
  return null
}

function chatOf(signedInAs: string): Chat {
  const session = createDevSession({ getItem: () => signedInAs, setItem: () => undefined })
  const drawn: Chat[] = []
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <ChatProvider initial={ALICES}>
          <Grab onChat={(chat) => drawn.push(chat)} />
        </ChatProvider>
      </ApiProvider>
    </QueryClientProvider>,
  )
  const [chat] = drawn
  if (chat === undefined) throw new Error('the chat was not drawn')
  return chat
}

describe('a card’s memory in the chat', () => {
  const KEPT = { form: { ...EMPTY_FORM, name: 'Weekly check' }, draft: 'drf-1', phase: { kind: 'open' }, keeping: 'keeps' } as const

  it('hands a card drawn again what it kept, from the same memory every time it is drawn', () => {
    const chat = chatOf('alice')
    const memory = chat.cardMemory(2)
    expect(memory.kept()).toBeUndefined()
    memory.keep(KEPT)
    expect(chat.cardMemory(2)).toBe(memory)
    expect(chat.cardMemory(2).kept()).toEqual(KEPT)
  })

  it('keeps each message’s card apart', () => {
    const chat = chatOf('alice')
    chat.cardMemory(2).keep(KEPT)
    expect(chat.cardMemory(4).kept()).toBeUndefined()
  })
})

describe('the chat above the routes', () => {
  it('gives a person the conversation they left, to whichever page reads it', () => {
    expect(draw('alice', ALICES)).toContain('me:Check my workflows,reply')
  })

  it('shows another person an empty chat, and never the last person’s (ROLE-own-chat)', () => {
    expect(draw('bob', ALICES)).toContain('empty')
    expect(draw('bob', ALICES)).not.toContain('Check my workflows')
  })

  it('starts empty when nothing was kept, which is every reload', () => {
    expect(draw('alice', {})).toContain('empty')
  })

  it('asks for its provider instead of making a second, separate chat', () => {
    const session = createDevSession({ getItem: () => 'alice', setItem: () => undefined })
    const bare = () =>
      renderToStaticMarkup(
        <QueryClientProvider client={new QueryClient()}>
          <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
            <Probe />
          </ApiProvider>
        </QueryClientProvider>,
      )
    expect(bare).toThrow('ChatProvider is missing')
  })
})

describe('New chat with a card they hadn’t finished (review F04)', () => {
  const unfinished = (save: () => Promise<void>) => {
    const memory = newCardMemory()
    memory.keep({ form: EMPTY_FORM, draft: 'drf-1', phase: { kind: 'open' }, keeping: 'keeps' })
    memory.flush.keep(save)
    return memory
  }

  it('says the draft is saved, and clears, only after the save landed', async () => {
    const said: string[] = []
    let cleared = false
    let land = (): void => undefined
    const done = clearAfterSaves([unfinished(() => new Promise<void>((resolve) => (land = resolve)))], () => (cleared = true), (text) => said.push(text))
    expect(cleared).toBe(false)
    expect(said).toEqual([])
    land()
    await done
    expect(cleared).toBe(true)
    expect(said).toEqual([DRAFT_SAVED])
  })

  it('keeps the chat and never says saved when saving fails temporarily', async () => {
    const said: string[] = []
    let cleared = false
    await clearAfterSaves([unfinished(() => Promise.reject(new Error('offline')))], () => (cleared = true), (text) => said.push(text))
    expect(cleared).toBe(false)
    expect(said).toEqual([DRAFT_NOT_SAVED])
  })

  it('explains how to free a slot when the platform refuses another saved draft', async () => {
    const said: string[] = []
    const full = unfinished(() => Promise.reject(new ApiError(409, { detail: 'You have 20 drafts.' })))
    await clearAfterSaves([full], () => { throw new Error('chat should stay') }, text => said.push(text))
    expect(said).toHaveLength(1)
    expect(said[0]).toContain('Manage saved drafts')
    expect(said[0]).not.toContain('in a moment')
  })

  it('clears at once, saying nothing, when no card waits', async () => {
    const said: string[] = []
    let cleared = false
    await clearAfterSaves([], () => (cleared = true), (text) => said.push(text))
    expect(cleared).toBe(true)
    expect(said).toEqual([])
  })
})

describe('New workflow from Workflows (review F05)', () => {
  it('stops changing the drafted workflow before anything else, then starts a new chat', () => {
    const calls: string[] = []
    newWorkflowOf({ cancelChange: () => calls.push('cancel'), newChat: () => calls.push('new chat') })()
    expect(calls).toEqual(['cancel', 'new chat'])
  })

  it('ends the change even when New chat keeps the chat because a save failed', () => {
    const desks = desksReducer(desksReducer({}, { user: 'alice', action: { type: 'change_start', changing: { draftedId: 'dw-1', name: 'Release check', revision: 2 } } }), { user: 'alice', action: { type: 'change_cancel' } })
    expect(desks['alice']?.changing).toBeNull()
  })
})

describe('what a failed send says (C11)', () => {
  it('says nothing happened only when the platform refused it, and otherwise that it may have gone through', () => {
    expect(sendProblem(new ApiError(429, { detail: 'Too many' }))).toBe(RATE_LIMITED)
    expect(sendProblem(new ApiError(404, null))).toBe(SEND_FAILED)
    expect(sendProblem(new ApiError(500, null))).toBe(OUTCOME_UNKNOWN)
    expect(sendProblem(new ApiError(504, null))).toBe(OUTCOME_UNKNOWN)
    expect(sendProblem(new TypeError('fetch failed'))).toBe(OUTCOME_UNKNOWN)
  })
})
