import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ApiError } from '../../api/client'
import { useCacheScope, useErrorWords } from '../../api/context'
import { draftedKey, keyForChange, newestRevisionOf, useChangeDrafted, useReadDrafted } from '../../api/draftedQueries'
import { newIdempotencyKey } from '../../api/idempotency'
import { useCreatePlannerDraft, usePlannerAnswer } from '../../api/plannerQueries'
import { forgetPlan, planReference, rememberPlan, settlePlan } from '../../api/plannerSession'
import { SessionChanged } from '../../api/session'
import type { DraftedWorkflowView, EditReply, PlannerAnswerIn } from '../../api/types'
import type { PanelItem } from '../../ui/sidePanel'
import { revisionWords } from '../drafted/drafted'
import { deskOf, desksReducer, panelOf, type Changing, type DeskAction, type Desks, type Note } from './chatState'
import { newCardMemory, type CardMemory } from './cardMemory'
import { draftIntent, startsOver } from './draftQuestion'
import { activePreview, currentPlan, discoveryFor, readyForReview, receiptReview, selectsPreview, type Planner } from './discovery'
import { asksAboutRecentDraft, bookingTarget, changeHint, clockQuestion, movesTime, recentDraft, replacementOfDraft, timingReply } from './recentDraft'
import { planThread, releasePlan, retryForPlan, savedTimingAnswer } from './planThread'
import { withOffered } from './offered'
import type { CardStart } from './SetupCard'
import { askOf, chatOf, isThinking, keyForTurn, readFailed, type ReadRetry, type Thread } from './threadState'
import { SAVED_DRAFTS } from './SavedDrafts'
import { overLimit } from './PlannerBox'

export const RATE_LIMITED = 'You’ve reached the Planner’s message limit. Wait a minute, then try again.'
export const SEND_FAILED = 'That didn’t send. Try again.'
/** No answer came back, so the turn may have gone through. Sending it again finds what it made, under the same key (C11). */
export const OUTCOME_UNKNOWN = 'No answer came back, so this may have gone through. Send it again to check. It won’t make a second draft.'

/** What to say when a turn fails: the platform refused it, so nothing happened, or no answer came back, so it may have. */
export function sendProblem(error: unknown): string {
  if (!(error instanceof ApiError) || error.status >= 500) return OUTCOME_UNKNOWN
  return error.status === 429 ? RATE_LIMITED : SEND_FAILED
}
export const DRAFT_SAVED = `Your draft is saved. Find it under ${SAVED_DRAFTS}.`
export const DRAFT_NOT_SAVED = 'Your draft didn’t save, so this chat is still here. Try New chat again in a moment.'
export const DRAFTS_FULL = 'Choose Manage saved drafts to make room, then choose New chat.'
const CHANGED_SINCE = 'The draft changed since you opened it, so nothing was changed.'

/** The line under the box once a change met a newer revision, whose card the chat now shows. Send again changes that revision. */
export const changedSince = (newest: number): string => `${CHANGED_SINCE} ${revisionWords(newest)}, its newest, is now in the chat. Send again to change that one.`

/** The line under the box when a change met a newer revision that didn't load, so nothing new is shown and the target stays. */
export const NEWEST_NOT_SHOWN = `${CHANGED_SINCE} Its newest revision didn’t load. Send again in a moment to see it.`

export interface OpenPanel {
  readonly item: PanelItem
  /** Which of the chat's ways to open the item was pressed, counted in page order, so Close hands focus back to it. Null when an answer showed it. */
  readonly from: number | null
  /** The item Back returns to, when the panel was opened from inside another, such as an item from its list. */
  readonly previous: PanelItem | null
  /** The first item, which the chat's control opened, so Close hands focus back to that control. */
  readonly root: PanelItem
}

export interface Chat {
  readonly thread: Thread
  readonly planner: Planner | null
  readonly draftFocus: PlannerAnswerIn['answering']
  readonly text: string
  readonly problem: string | null
  readonly note: Note | null
  /** The drafted workflow the next message changes, or null. */
  readonly changing: Changing | null
  readonly startChange: (changing: Changing) => void
  readonly cancelChange: () => void
  readonly busy: boolean
  readonly savingDrafts: boolean
  readonly type: (text: string) => void
  readonly restoreRequest: (draftedId: string) => void
  readonly setProblem: (problem: string | null) => void
  /** Sends words, or an intent, to the Planner. `restore` is put back in the box when the send fails. */
  readonly send: (ask: PlannerAnswerIn, shown: string, restore: string | null) => void
  /** Asks which software is behind. The watchlist answers it, with no model, so nothing goes to the Planner. */
  readonly askBehind: (shown: string) => void
  /** Sends what is in the box, following on from the last answer. */
  readonly sendText: () => void
  /** Sends words they tapped, such as a choice or an offer, following on from the last answer as typed words do. */
  readonly sendWords: (words: string, retryRead?: ReadRetry) => void
  readonly resume: (start: CardStart) => void
  /** Shows the card of a drafted workflow they started with a button. */
  readonly arriveDraft: (draftedId: string, at?: number) => void
  /** Shows the edit card of one workflow, made from the workflow itself, as Change on its page asks. */
  readonly arriveEdit: (reply: EditReply) => void
  /** Puts a new card for a drafted workflow's revision in the thread, so the older card settles. */
  readonly arriveRevision: (draftedId: string, revision: number) => void
  readonly newChat: () => void
  readonly readNote: () => void
  /** Shows words in Home's one message at the bottom of the page, as the side panel does after a decline. */
  readonly say: (text: string) => void
  /** Where the conversation was scrolled to when Home was left. It is never saved. */
  readonly scroll: { readonly get: () => number; readonly set: (top: number) => void }
  readonly cardMemory: (messageId: number) => CardMemory
  /** What the side panel shows beside the chat. It is kept across pages, so a page opened from the panel comes back to it. */
  readonly panel: OpenPanel | null
  readonly openPanel: (item: PanelItem, from: number | null) => void
  /** Opens an item from inside the panel, keeping the panel's current item behind it for Back. */
  readonly pushPanel: (item: PanelItem) => void
  readonly backPanel: () => void
  readonly closePanel: () => void
}

const ChatContext = createContext<Chat | null>(null)

/**
 * New chat's order: save each unfinished card, then clear. It says the draft is saved only when every save landed. When one fails
 * it clears nothing, so the card keeps what they changed and says why beside it (review F04).
 */
export async function clearAfterSaves(unfinished: readonly CardMemory[], clear: () => void, say: (text: string) => void): Promise<void> {
  if (unfinished.length === 0) return clear()
  const saves = await Promise.allSettled(unfinished.map(async memory => memory.flush.kept()?.()))
  if (saves.some(save => save.status === 'rejected' && save.reason instanceof ApiError && save.reason.status === 409)) {
    say(DRAFTS_FULL)
    return
  }
  if (saves.some(save => save.status === 'rejected')) {
    say(DRAFT_NOT_SAVED)
    return
  }
  clear()
  say(DRAFT_SAVED)
}

/**
 * The conversation with the Planner, above the routes. Going to Workflows or the Watchlist and back returns it where it was.
 * Each signed-in person has their own. It lives in memory only: the chat is not the record, so a reload starts fresh.
 * `initial` seeds the desks, for a test.
 */
export function ChatProvider({ children, initial = {}, discovery = false, recoverDrafts = false }: {
  children: ReactNode
  initial?: Desks
  discovery?: boolean
  recoverDrafts?: boolean
}) {
  const user = useCacheScope()
  const queryClient = useQueryClient()
  const { mutateAsync: askPlanner } = usePlannerAnswer()
  const { mutateAsync: createDraft } = useCreatePlannerDraft()
  const pending = useRef(new Set<string>())
  const { mutateAsync: changeDrafted } = useChangeDrafted()
  const readDrafted = useReadDrafted()
  const words = useErrorWords()
  const changeBusy = useRef(false)
  const [clearing, setClearing] = useState<readonly string[]>([])
  const [desks, dispatch] = useReducer(desksReducer, initial)
  const scrolls = useRef(new Map<string, number>())
  const cards = useRef(new Map<string, CardMemory>())
  const desk = deskOf(desks, user)
  const panel = useMemo(() => panelOf(desk.panel), [desk.panel])
  const { thread } = desk
  const recent = useMemo(() => recentDraft(thread, panel?.item, desk.leftDraftAt), [thread, panel, desk.leftDraftAt])
  const savingDrafts = clearing.includes(user)
  const plan = discovery && !desk.changing ? currentPlan(thread, desk.leftDraftAt) : null
  const review = discovery ? desk.review ?? null : recoverDrafts ? receiptReview(desk.review) : null
  const busy = isThinking(thread) || savingDrafts || review?.kind === 'creating'
  const locked = !!review && review.kind !== 'editing'
  const owner = `${user}:${thread.chat ?? ''}`

  const act = useCallback((owner: string) => (action: DeskAction) => dispatch({ user: owner, action }), [])
  useEffect(() => {
    if (!discovery && !recoverDrafts) return
    if (thread.chat === null) {
      const reference = planReference(user)
      if (reference && (discovery || reference.press)) act(user)({ type: 'recover_plan', reference })
      return
    }
    if (!discovery || isThinking(thread) || review?.kind === 'unknown' || review?.kind === 'creating') return
    if (plan || review || (desk.lost && 'discovery' in desk.lost && desk.lost.discovery)) rememberPlan(user, thread.chat)
    else forgetPlan(user)
  }, [act, desk.lost, discovery, plan, recoverDrafts, review, thread, user])

  const openPanel = useCallback((item: PanelItem, from: number | null) => act(user)({ type: 'panel_open', item, from }), [act, user])
  const pushPanel = useCallback((item: PanelItem) => act(user)({ type: 'panel_push', item }), [act, user])
  const backPanel = useCallback(() => act(user)({ type: 'panel_back' }), [act, user])
  const closePanel = useCallback(() => act(user)({ type: 'panel_close' }), [act, user])

  const send = useCallback(
    (ask: PlannerAnswerIn, shown: string, restore: string | null) => {
      const refreshing = ask.discovery?.action === 'refresh' && (review?.kind === 'stale' || review?.kind === 'resume')
      if (busy || pending.current.has(owner) || (locked && !refreshing)) return
      const to = act(user)
      const chat = chatOf(thread)
      const input = discovery ? discoveryFor(ask, plan) : null
      if (input) {
        pending.current.add(owner)
        rememberPlan(user, chat)
      }
      // Words from a chip or an example leave what they typed in the box, so a failed send never loses it.
      to({ type: 'sent', text: shown, chat, at: Date.now(), keepsBox: restore === null })
      // The reply and a failure both name the chat, so one that comes back after New chat never lands in the next chat.
      const turn = keyForTurn(desk.lost && 'chat' in desk.lost ? desk.lost : null, chat, ask.text ?? shown, newIdempotencyKey, ask.drafted_id ?? undefined, ask.answering, input)
      const leftDraft = !recent?.focus && !!recentDraft(thread, undefined)?.focus
      const release = !input && !ask.drafted_id && !ask.answering && (leftDraft || releasePlan(thread.messages, id => cards.current.get(`${user}:${String(id)}`)?.kept()))
      const request = ask.text && release ? { text: ask.text, chat, release_plan: true } : { ...ask, chat }
      const body = input ? { ...request, discovery: input } : request
      void askPlanner({ body, key: turn.key, scope: user }).then(
        (reply) => {
          if (input && reply.answer !== 'discovery' && !(plan && reply.answer === 'offline')) settlePlan(user, chat, 'finished')
          const target = (): ReadRetry | null => {
            if (ask.answering) return { chat, answering: ask.answering }
            if (ask.drafted_id) return { chat, draftedId: ask.drafted_id }
            return release || !ask.text ? null : retryForPlan(thread.messages, chat)
          }
          const retryRead = readFailed(reply) ? target() : null
          to({ type: 'answered', reply, typed: shown, chat, ...(retryRead ? { retryRead } : {}) })
        },
        (error: unknown) => {
          if (input && (error instanceof SessionChanged || (error instanceof ApiError && (error.status === 409 || error.status === 410)))) {
            to({ type: 'failed', chat, restore })
            to({ type: 'review', chat, review: { kind: 'stale' } })
            return
          }
          const problem = input && sendProblem(error) === OUTCOME_UNKNOWN ? 'I couldn’t confirm that reply. Send it again to check.' : sendProblem(error)
          to({ type: 'failed', chat, restore, problem, lost: turn })
        },
      ).finally(() => pending.current.delete(owner))
    },
    [act, askPlanner, busy, desk.lost, discovery, locked, owner, plan, recent, review, thread, user],
  )

  const scroll = useMemo(() => ({ get: () => scrolls.current.get(user) ?? 0, set: (top: number) => void scrolls.current.set(user, top) }), [user])

  const cardMemory = useCallback(
    (messageId: number): CardMemory => {
      const key = `${user}:${String(messageId)}`
      const known = cards.current.get(key)
      if (known) return known
      const memory = newCardMemory()
      cards.current.set(key, memory)
      return memory
    },
    [user],
  )

  /**
   * Sends the words in the box as a change of the drafted workflow it targets. Every result names the chat it was sent from, so one
   * that comes back after New chat is dropped. When the draft has a newer revision, nothing was changed: the words stay in the box,
   * the newest revision is read and its card shown, and only then does the target move to it.
   */
  const sendChange = useCallback(
    (changing: Pick<Changing, 'draftedId' | 'revision'>, typed: string, timeOnly = false) => {
      const to = act(user)
      const chat = chatOf(thread)
      const { draftedId } = changing
      const change = { draftedId, words: typed, revision: changing.revision }
      const last = desk.lost && 'draftedId' in desk.lost ? desk.lost : null
      const timed = timeOnly ? keyForChange(last, { ...change, fromChat: chat }) : null
      const at = Date.now()
      if (timed) to({ type: 'sent', text: typed, chat, at })
      else to({ type: 'change_sent', chat })
      const refused = async (error: unknown): Promise<void> => {
        if (timed) to({ type: 'failed', chat, restore: typed, lost: timed })
        if (newestRevisionOf(error) === null) {
          const uncertain = timeOnly && (!(error instanceof ApiError) || error.status >= 500)
          const problem = uncertain ? 'I couldn’t confirm the new time. Send the same words again to check the draft.' : words(error)
          to({ type: 'problem', chat, problem })
          return
        }
        try {
          // Read now rather than taken from the refusal, so the card and the target are the revision as it stands.
          const view = await readDrafted(draftedId)
          to({ type: 'change_conflict', chat, draftedId, revision: view.card_revision, newest: view.revision, name: view.name, problem: timeOnly ? 'The draft has a newer revision. Review it and choose Ask for a change.' : changedSince(view.revision) })
        } catch {
          to({ type: 'problem', chat, problem: NEWEST_NOT_SHOWN })
        }
      }
      return changeDrafted(timed ?? change).then((view) => {
        if (timeOnly) to({ type: 'answered', reply: timingReply(view), chat, typed })
        else to({ type: 'changed', chat, text: typed, at, draftedId, revision: view.card_revision })
      }, refused)
    },
    [act, changeDrafted, desk.lost, readDrafted, thread, user, words],
  )

  const value = useMemo<Chat>(() => {
    const here = act(user)
    const last = thread.messages.at(-1)
    const current = !!plan && last?.kind === 'reply' && last.reply === plan && !busy && !review
    const canCreate = current && readyForReview(plan) && !desk.lost && !desk.text.trim()
    const preview = current ? activePreview(plan, desk.lost) : null
    const planner: Planner | null = discovery || review ? {
      plan,
      review,
      canCreate,
      preview,
      tell: (action, text) => {
        if (!discovery || (!plan && action !== 'general' && action !== 'refresh')) return
        if (plan && action === 'general') return
        send({ text, discovery: { action } }, text, null)
      },
      edit: (label, field = '') => {
        if (!plan || !thread.chat || busy || locked) return
        here({ type: 'review', chat: thread.chat, review: label === null ? null : { kind: 'editing', label, field } })
      },
      pause: paused => {
        if (!plan || !thread.chat || busy || (locked && review?.kind !== 'paused')) return
        here({ type: 'review', chat: thread.chat, review: paused ? { kind: 'paused' } : null })
      },
      create: () => {
        const chat = thread.chat
        if (!chat || busy || pending.current.has(owner)) return
        const press = review?.kind === 'unknown' ? review.press : canCreate && plan?.review_id ? {
          scope: user, key: newIdempotencyKey(), body: { chat, plan_id: plan.plan_id, revision: plan.revision, review_id: plan.review_id },
        } : null
        if (!press || press.scope !== user || press.body.chat !== chat) return
        pending.current.add(owner)
        rememberPlan(user, chat, press)
        here({ type: 'review', chat, review: { kind: 'creating', press } })
        void createDraft(press).then(
          reply => {
            settlePlan(user, chat, reply.answer === 'discovery' ? 'active' : 'finished', press.key)
            here({ type: 'draft_result', key: press.key, reply })
          },
          (error: unknown) => {
            const stale = error instanceof SessionChanged || (error instanceof ApiError && [403, 404, 409, 410, 422].includes(error.status))
            if (stale) settlePlan(user, chat, 'active', press.key)
            here({ type: 'draft_failed', key: press.key, stale })
          },
        ).finally(() => pending.current.delete(owner))
      },
    } : null
    const draftFocus = desk.changing ? null : recent?.focus
    const pendingQuestion = () => draftFocus ? bookingTarget(queryClient.getQueryData(draftedKey(user, draftFocus.drafted_id)), draftFocus) : null
    return {
      thread,
      planner,
      draftFocus,
      text: desk.text,
      problem: desk.problem,
      note: desk.note,
      changing: desk.changing,
      startChange: (changing) => here({ type: 'change_start', changing }),
      cancelChange: () => here({ type: 'change_cancel' }),
      busy,
      savingDrafts,
      type: (text) => here({ type: 'typed', text }),
      restoreRequest: (draftedId) => {
        const view = queryClient.getQueryData<DraftedWorkflowView>(draftedKey(user, draftedId))
        if (busy || view?.state !== 'not_drafted' || view.revision !== 1 || !view.words.trim()) return
        here({ type: 'restore_request', draftedId, text: view.words })
      },
      setProblem: (problem) => here({ type: 'problem', problem }),
      send,
      askBehind: (shown) => here({ type: 'asked_behind', text: shown, chat: chatOf(thread) }),
      sendText: () => {
        const typed = desk.text.trim()
        if (typed === '' || busy || locked || overLimit(typed) > 0) return
        if (plan) {
          const pick = preview && selectsPreview(typed)
          send(pick ? { text: preview, discovery: { action: 'schedule' } } : { text: typed }, typed, desk.text)
          return
        }
        const answering = pendingQuestion()
        if (answering) {
          send({ text: typed, answering }, typed, desk.text)
          return
        }
        if (startsOver(typed)) {
          here({ type: 'change_cancel' })
          send(askOf(typed, thread), typed, desk.text)
          return
        }
        const changing = desk.changing
        const intent = changing ? draftIntent(typed) : null
        if (intent === 'unclear') {
          here({ type: 'problem', problem: 'What should I change? Try “Move it to Friday” or ask a question about the draft.' })
          return
        }
        const about = changing ? (intent === 'question' ? changing.draftedId : null) : recent && asksAboutRecentDraft(typed) ? recent.id : null
        if (about) {
          send({ ...withOffered(askOf(typed, thread), thread), drafted_id: about }, typed, desk.text)
          return
        }
        const timeOnly = !changing && recent && movesTime(typed)
        if (!changing && recent && (replacementOfDraft(typed) || (timeOnly && !recent.focus))) {
          const view = queryClient.getQueryData<DraftedWorkflowView>(draftedKey(user, recent.id))
          here({ type: 'problem', problem: changeHint(view) })
          return
        }
        const target = changing ?? (timeOnly && recent.focus ? { draftedId: recent.id, revision: recent.focus.revision } : null)
        if (target) {
          const problem = clockQuestion(typed)
          if (problem) {
            here({ type: 'problem', problem })
            return
          }
          if (changeBusy.current) return
          changeBusy.current = true
          // Busy until the newest revision is read after a conflict too, so a second press never sends to the older one.
          void sendChange(target, typed, !!timeOnly).finally(() => {
            changeBusy.current = false
          })
          return
        }
        const local = !recent && savedTimingAnswer(thread.messages, typed, id => cardMemory(id).kept())
        if (local) {
          const chat = chatOf(thread)
          here({ type: 'sent', text: typed, chat })
          here({ ...local, chat })
          return
        }
        send(withOffered(askOf(typed, thread), thread), typed, desk.text)
      },
      sendWords: (words, retryRead) => {
        if (busy) return
        if (retryRead) {
          if (retryRead.chat !== thread.chat) return
          if ('answering' in retryRead) {
            const answering = pendingQuestion()
            if (answering?.drafted_id !== retryRead.answering.drafted_id || answering.revision !== retryRead.answering.revision) {
              here({ type: 'problem', problem: 'That question is no longer open. Check the current request.' })
              return
            }
            send({ text: words, answering }, words, null)
            return
          }
          const selected = desk.changing?.draftedId ?? recent?.id
          if ('planId' in retryRead) {
            const live = planThread(thread.messages).live
            if (selected || live !== retryRead.planId || releasePlan(thread.messages, id => cardMemory(id).kept())) {
              here({ type: 'problem', problem: 'The plan has changed. Ask again about the current card.' })
              return
            }
          } else if (selected !== retryRead.draftedId) {
            here({ type: 'problem', problem: 'Open the original draft before retrying this question.' })
            return
          }
        }
        const ask = withOffered(askOf(words, thread), thread)
        send(retryRead && 'draftedId' in retryRead ? { ...ask, drafted_id: retryRead.draftedId } : ask, words, null)
      },
      // Each card that joins the thread names the chat, so a card in a chat always knows which one it is in.
      resume: (start) => here({ type: 'resumed', start, chat: chatOf(thread) }),
      arriveEdit: (reply) => here({ type: 'arrived', reply, chat: chatOf(thread) }),
      arriveDraft: (draftedId, at) => here({ type: 'arrived', ...(at !== undefined ? { at } : {}), reply: { answer: 'draft_started', drafted_id: draftedId, refused: null, parts: [], trace_id: null }, chat: chatOf(thread) }),
      // A card asks for its next revision's card from the chat it is in, and one that answers after New chat lands nowhere.
      arriveRevision: (draftedId, revision) => here({ type: 'draft_card', draftedId, revision, chat: chatOf(thread) }),
      // A card they hadn't finished is saved as a draft first. The chat clears, and says it is saved, only once every save landed.
      newChat: () => {
        if (savingDrafts) return
        const unfinished = thread.messages.flatMap((message) => {
          const memory = cards.current.get(`${user}:${String(message.id)}`)
          const kept = memory?.kept()
          return memory && kept?.phase.kind === 'open' && kept.keeping === 'keeps' ? [memory] : []
        })
        const clear = () => {
          if (discovery || review) forgetPlan(user)
          for (const key of [...cards.current.keys()]) if (key.startsWith(`${user}:`)) cards.current.delete(key)
          scrolls.current.delete(user)
          here({ type: 'new_chat', chat: newIdempotencyKey() })
        }
        if (unfinished.length === 0) return clear()
        // A send here would belong to the old chat and vanish when its last save lands.
        setClearing((owners) => [...owners, user])
        void clearAfterSaves(unfinished, clear, (text) => here({ type: 'note', text })).finally(() => {
          setClearing((owners) => owners.filter((owner) => owner !== user))
        })
      },
      readNote: () => here({ type: 'note_read' }),
      say: (text) => here({ type: 'note', text }),
      scroll,
      cardMemory,
      panel,
      openPanel,
      pushPanel,
      backPanel,
      closePanel,
    }
  }, [act, backPanel, busy, cardMemory, closePanel, createDraft, desk.changing, desk.lost, desk.note, desk.problem, desk.text, discovery, locked, openPanel, owner, panel, plan, pushPanel, queryClient, recent, review, savingDrafts, scroll, send, sendChange, thread, user])

  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>
}

/** Home's one message at the bottom of the page, for a card's short note. Outside the chat, as in a test of one card, it says nothing. */
export function useNote(): (text: string) => void {
  return useContext(ChatContext)?.say ?? NO_NOTE
}

const NO_NOTE = (): void => undefined

export function useChat(): Chat {
  const chat = useContext(ChatContext)
  if (!chat) throw new Error('ChatProvider is missing above this component.')
  return chat
}

export function usePlanner(): Planner | null {
  return useContext(ChatContext)?.planner ?? null
}

export function useBookingTarget(view: DraftedWorkflowView | undefined) {
  return bookingTarget(view, useContext(ChatContext)?.draftFocus)
}

/** Starts a change to a drafted workflow, or null outside the chat, where there is no box to put it in. */
export function useAskForChange(): ((changing: Changing) => void) | null {
  const chat = useContext(ChatContext)
  return chat === null ? null : chat.startChange
}

/**
 * Starts a new workflow from outside Home, as Workflows' New workflow does: the box stops changing any drafted workflow at once, and
 * the chat starts afresh once any unfinished card is saved. Null outside the chat.
 */
export function useNewWorkflow(): (() => void) | null {
  const chat = useContext(ChatContext)
  return chat === null ? null : newWorkflowOf(chat)
}

export const newWorkflowOf = (chat: Pick<Chat, 'cancelChange' | 'newChat'>) => (): void => {
  chat.cancelChange()
  chat.newChat()
}

/** Adds a drafted workflow's card to the thread, as an answer with no message of theirs before it. Null outside the chat. */
export function useShowDraft(): ((draftedId: string, at?: number) => void) | null {
  const chat = useContext(ChatContext)
  return chat === null ? null : chat.arriveDraft
}

/** Puts a new card for a drafted workflow's revision in the thread, or null outside the chat. */
export function useShowRevision(): ((draftedId: string, revision: number) => void) | null {
  const chat = useContext(ChatContext)
  return chat === null ? null : chat.arriveRevision
}
