import type { KeyedChange } from '../../api/draftedQueries'
import { newIdempotencyKey } from '../../api/idempotency'
import type { DiscoveryInput, PlannerAnswerIn, PlannerReply } from '../../api/types'
import type { CardStart } from './SetupCard'

/** A failed read belongs to the card or saved revision that was selected when it was sent. */
export type ReadRetry =
  | { readonly chat: string; readonly draftedId: string }
  | { readonly chat: string; readonly answering: NonNullable<PlannerAnswerIn['answering']> }
  | { readonly chat: string; readonly planId: number; readonly name: string }

export type Message =
  | { readonly kind: 'me'; readonly id: number; readonly text: string }
  /** `pressed` is when the person sent what it answers, in milliseconds since the epoch, or null when nobody sent anything. */
  | { readonly kind: 'thinking'; readonly id: number; readonly pressed: number | null }
  | { readonly kind: 'reply'; readonly id: number; readonly reply: PlannerReply; /** What the person typed, or the chip’s words. */ readonly typed: string; readonly pressed: number | null; readonly retryRead?: ReadRetry; readonly savedCard?: number }
  | { readonly kind: 'card'; readonly id: number; readonly start: CardStart }
  /** The watchlist’s newer versions, drawn from the watchlist itself with no model, so it needs no Planner reply. */
  | { readonly kind: 'behind'; readonly id: number }
  /** A new revision of a drafted workflow, made by a change they asked for in the box. Its card is drawn from the drafted workflow itself. */
  | { readonly kind: 'drafted'; readonly id: number; readonly draftedId: string; readonly revision: number; readonly at?: number }

export interface Thread {
  readonly messages: readonly Message[]
  readonly last: number
  /** The chat's id, made with its first message, which groups its turns in the Planner's traces (ADR 0050). */
  readonly chat: string | null
}

export const EMPTY: Thread = { messages: [], last: 0, chat: null }

/** What the thread's one polite region says: the sentence of the answer it last read. */
export interface Said {
  readonly id: number
  readonly text: string
}

/**
 * The region after the answer `id` says `text`. A newer answer replaces the older one there, and the same answer's new words replace its
 * old ones, as when a set-up card counts its open parts with what the finder found, so the region and the page never disagree.
 */
export const sayInRegion = (now: Said | null, id: number, text: string): Said | null => (now?.id === id && now.text === text ? now : { id, text })

export type ThreadAction =
  /** `keepsBox` is set when the words came from a chip or an example, not the box, so what they typed there stays. */
  | { readonly type: 'sent'; readonly text: string; readonly chat: string; readonly at?: number; readonly keepsBox?: boolean }
  /** `chat` names the chat the request went in. An answer for a chat they left, with New chat, is dropped, never shown under another request. */
  | { readonly type: 'answered'; readonly reply: PlannerReply; readonly typed: string; readonly chat?: string; readonly retryRead?: ReadRetry; readonly savedCard?: number }
  /** `restore` goes back in the box and `problem` under it, only while the request's chat is still the one shown. */
  | { readonly type: 'failed'; readonly chat?: string; readonly restore?: string | null; readonly problem?: string; readonly lost?: LostRequest }
  /**
   * A version someone published in n8n, found while the chat is open. It comes with no message from the person before it. Like every
   * action that adds a message, it names the chat, which a chat with no id yet takes, so a card in the thread always knows its chat.
   */
  | { readonly type: 'arrived'; readonly reply: PlannerReply; readonly chat?: string; readonly at?: number }
  | { readonly type: 'resumed'; readonly start: CardStart; readonly chat?: string }
  | { readonly type: 'asked_behind'; readonly text: string; readonly chat?: string }
  /** A change was sent from the box. A chat with no id yet takes `chat`, the id what the change answers names. */
  | { readonly type: 'change_sent'; readonly chat: string }
  /** A change they asked for was taken: their words, then the new revision's card. Dropped when `chat` is not the chat shown. */
  | { readonly type: 'changed'; readonly text: string; readonly draftedId: string; readonly revision: number; readonly chat?: string; readonly at?: number }
  /**
   * A new card for a drafted workflow's newest revision, with no message of theirs before it, such as the one read back from n8n.
   * `chat` is the chat it was asked from: another chat never shows it, and a chat with no id yet takes it.
   */
  | { readonly type: 'draft_card'; readonly draftedId: string; readonly revision: number; readonly chat?: string }
  /** `chat` is the new chat's id, made with it, so nothing that answers an earlier chat ever lands in it. */
  | { readonly type: 'new_chat'; readonly chat?: string }

/** The thread lives only on the page. It is never saved: the chat is not the record. */
export function threadReducer(state: Thread, action: ThreadAction): Thread {
  switch (action.type) {
    case 'sent': {
      const me = state.last + 1
      return { messages: [...state.messages, { kind: 'me', id: me, text: action.text }, { kind: 'thinking', id: me + 1, pressed: action.at ?? null }], last: me + 1, chat: state.chat ?? action.chat }
    }
    case 'answered':
      if (!sameChat(state, action.chat)) return state
      return { ...state, messages: state.messages.map((m) => (m.kind === 'thinking' ? {
        kind: 'reply', id: m.id, reply: action.reply, typed: action.typed, pressed: m.pressed,
        ...(action.retryRead ? { retryRead: action.retryRead } : {}),
        ...(action.savedCard !== undefined ? { savedCard: action.savedCard } : {}),
      } : m)) }
    case 'asked_behind': {
      const me = state.last + 1
      return { ...state, messages: [...state.messages, { kind: 'me', id: me, text: action.text }, { kind: 'behind', id: me + 1 }], last: me + 1, chat: named(state, action.chat) }
    }
    case 'change_sent':
      return { ...state, chat: named(state, action.chat) }
    case 'changed': {
      if (!sameChat(state, action.chat)) return state
      const me = state.last + 1
      return { ...state, messages: [...state.messages, { kind: 'me', id: me, text: action.text }, { kind: 'drafted', id: me + 1, draftedId: action.draftedId, revision: action.revision, ...(action.at !== undefined ? { at: action.at } : {}) }], last: me + 1 }
    }
    case 'draft_card':
      if (state.chat !== null && !sameChat(state, action.chat)) return state
      return { ...state, messages: [...state.messages, { kind: 'drafted', id: state.last + 1, draftedId: action.draftedId, revision: action.revision }], last: state.last + 1, chat: named(state, action.chat) }
    case 'arrived': {
      if (state.chat !== null && !sameChat(state, action.chat)) return state
      // A request still waiting for its answer stays last, so a failed send takes back only the request.
      const card: Message = { kind: 'reply', id: state.last + 1, reply: action.reply, typed: '', pressed: action.at ?? null }
      const waiting = isThinking(state) ? state.messages.slice(-2) : []
      const before = state.messages.slice(0, state.messages.length - waiting.length)
      return { ...state, messages: [...before, card, ...waiting], last: state.last + 1, chat: named(state, action.chat) }
    }
    case 'failed':
      if (!sameChat(state, action.chat)) return state
      return { ...state, messages: state.messages.slice(0, -2) }
    case 'resumed':
      return { ...state, messages: [...state.messages, { kind: 'card', id: state.last + 1, start: action.start }], last: state.last + 1, chat: named(state, action.chat) }
    case 'new_chat':
      return action.chat === undefined ? EMPTY : { ...EMPTY, chat: action.chat }
  }
}

/** Whether a reply belongs to the chat shown: always, for a reply that names no chat. */
export const sameChat = (state: Thread, chat: string | undefined): boolean => chat === undefined || state.chat === chat

/** The chat's id: its own, or for a chat with none yet, the one the action names. */
const named = (state: Thread, chat: string | undefined): string | null => state.chat ?? chat ?? null

/** Whether a drafted workflow already has a card for this revision in the thread. */
export const showsRevision = (state: Thread, draftedId: string, revision: number): boolean => state.messages.some((m) => m.kind === 'drafted' && m.draftedId === draftedId && m.revision === revision)

/** The drafted workflow whose card a message is, or null for any other message. */
export function draftedIn(message: Message): string | null {
  if (message.kind === 'drafted') return message.draftedId
  return message.kind === 'reply' && message.reply.answer === 'draft_started' ? message.reply.drafted_id : null
}

/** A message the Planner answered, however it was made. */
export const isAnswer = (message: Message): boolean => message.kind === 'reply' || message.kind === 'behind' || message.kind === 'drafted'

/** An offline answer to a read that was too slow or failed. The same words are worth trying again. The model’s own trouble needs Settings first. */
export const readFailed = (reply: PlannerReply): boolean => reply.answer === 'offline' && (reply.why === 'too_slow' || reply.why === 'trouble')

/**
 * Whether the answer at `index` is a second failed read in a row of the same words (C16): the answer just before it failed to read
 * them too. A thread is one chat, and New chat starts an empty one, so two chats never count as a row.
 */
export function failedAgain(messages: readonly Message[], index: number): boolean {
  const now = messages[index]
  if (now?.kind !== 'reply' || !readFailed(now.reply)) return false
  const before = messages.slice(0, index).findLast((message) => message.kind !== 'me' && message.kind !== 'thinking')
  return before?.kind === 'reply' && readFailed(before.reply) && before.typed.trim() === now.typed.trim()
}

export const isThinking = (thread: Thread): boolean => thread.messages.some((m) => m.kind === 'thinking')

/** The turn the next typed request may follow on from: what the person asked, the software the Planner named, and the words it answered with. */
export type PreviousTurn = NonNullable<PlannerAnswerIn['previous']>

/**
 * What goes to the Planner for words they typed or tapped: the words, with the turn before when there is one. A tapped choice
 * carries it too, so the Planner knows it follows a clarifying question and never asks a second one in a row.
 */
export function askOf(text: string, thread: Thread): PlannerAnswerIn {
  const previous = previousOf(thread)
  return previous === null ? { text } : { text, previous }
}

/** Retried requests retain their own target and identity even if the chat is remounted. */
export type LostRequest = KeyedTurn | KeyedChange

/** A turn sent to the Planner, with the Idempotency-Key it went with. */
export interface KeyedTurn {
  readonly chat: string
  readonly text: string
  readonly readDraftId?: string
  readonly answering?: PlannerAnswerIn['answering']
  readonly discovery?: DiscoveryInput
  readonly key: string
}

/**
 * Sending the same words about the same draft in the same chat, after the answer to them was lost, reuses that turn's
 * key, so the platform finds the draft the turn made, however late, and never makes a second (C11). Any other turn gets a new key.
 */
export function keyForTurn(lost: KeyedTurn | null, chat: string, text: string, fresh: () => string = newIdempotencyKey, readDraftId?: string, answering?: PlannerAnswerIn['answering'], discovery?: DiscoveryInput | null): KeyedTurn {
  if (lost !== null && lost.chat === chat && lost.readDraftId === readDraftId && lost.text.trim() === text.trim() &&
    !!lost.discovery === !!discovery && lost.discovery?.action === discovery?.action && lost.discovery?.plan_id === discovery?.plan_id && lost.discovery?.revision === discovery?.revision &&
    lost.answering?.drafted_id === answering?.drafted_id && lost.answering?.revision === answering?.revision) return lost
  return { chat, text, key: fresh(), ...(readDraftId ? { readDraftId } : {}), ...(answering ? { answering } : {}), ...(discovery ? { discovery } : {}) }
}

/** The chat a message to the Planner goes in: the thread's own, or a new one for its first message. */
export const chatOf = (thread: Thread, fresh: () => string = newIdempotencyKey): string => thread.chat ?? fresh()

/**
 * The one software an answer named, so a request that only asks to watch it, such as “keep track of it”, means that software. A
 * free reply gives the one its request named, never a name from its `about`, which can be a workflow.
 */
export function softwareNamed(reply: PlannerReply): string | null {
  switch (reply.answer) {
    case 'watchlist':
    case 'reply':
      return reply.software
    case 'cant':
      return reply.alternative?.answer === 'watchlist' ? reply.alternative.software : null
    case 'question': {
      const [only, ...others] = reply.about_software ?? []
      return others.length === 0 ? (only ?? null) : null
    }
    case 'remove_software': {
      const [only, ...others] = reply.matches
      if (others.length > 0) return null
      return only === undefined ? reply.software : only.name
    }
    default:
      return null
  }
}

/**
 * The turn before: the newest answer the Planner read. An offline answer read nothing, so it is passed over, and Try again, a
 * changed request, or a second failure in a row all still follow the task and the question it answered (C10). New chat starts an
 * empty thread, so a chat never follows another.
 */
export function previousOf(thread: Thread): PreviousTurn | null {
  const last = thread.messages.findLast((m) => m.kind === 'reply' && m.reply.answer !== 'offline')
  if (last === undefined || last.kind !== 'reply') return null
  const { reply, typed } = last
  if (reply.answer === 'discovery' || reply.answer === 'discovery_created') return null
  return {
    // The whole request the Planner composed from the task before, when it did, so a second correction changes that (ADR 0083).
    request: reply.request ?? typed,
    software: softwareNamed(reply),
    answer: reply.answer === 'question' || reply.answer === 'reply' ? reply.text : null,
    // The runtime refuses a second clarifying question in a row, and tells one from an answer by this word.
    kind: reply.answer === 'reply' && reply.form === 'clarify' ? 'reply_clarify' : reply.answer,
    trace_id: reply.trace_id,
  }
}
