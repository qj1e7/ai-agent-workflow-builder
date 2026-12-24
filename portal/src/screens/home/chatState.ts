import type { PanelItem } from '../../ui/sidePanel'
import { panelKey } from '../../ui/sidePanel'
import type { PlannerReply } from '../../api/types'
import type { PlanReference } from '../../api/plannerSession'
import { currentPlan, readyForReview, type Review } from './discovery'
import { recentDraft } from './recentDraft'
import { draftedIn, EMPTY, sameChat, showsRevision, threadReducer, type LostRequest, type Thread, type ThreadAction } from './threadState'

/** What Home keeps for one person between visits: the conversation, the words in the box and the line under it, and a message waiting to be read. */
export interface Desk {
  readonly thread: Thread
  readonly text: string
  readonly problem: string | null
  readonly note: Note | null
  readonly panel: PanelState | null
  /** The draft selected with Ask for a change. Questions read it without changing the revision. */
  readonly changing: Changing | null
  /** Messages up to this point, including pending answers, belonged to the draft the person just left. */
  readonly leftDraftAt?: number
  /** Their last turn to the Planner whose answer never came back, so sending the same words again reuses its key (C11). */
  readonly lost?: LostRequest | null
  readonly review?: Review | null
}

export interface Changing {
  readonly draftedId: string
  readonly name: string
  readonly revision: number
}

/** The items the side panel has shown since the chat opened it, the first at the bottom. `from` is the chat control that opened the first, or null when an answer showed it. */
export interface PanelState {
  readonly stack: readonly PanelItem[]
  readonly from: number | null
}

/** The side panel keeps only a short history, enough for Back from an item to its list. */
export const HISTORY_MAX = 6

export interface Note {
  readonly id: number
  readonly text: string
}

export const EMPTY_DESK: Desk = { thread: EMPTY, text: '', problem: null, note: null, panel: null, changing: null }

/** One desk for each person, so signing in as someone else never shows the last person's chat (spec 5.3). */
export type Desks = Readonly<Record<string, Desk>>

export type DeskAction =
  | ThreadAction
  | { readonly type: 'recover_plan'; readonly reference: PlanReference }
  | { readonly type: 'review'; readonly chat: string; readonly review: Review | null }
  | { readonly type: 'draft_result'; readonly key: string; readonly reply: PlannerReply }
  | { readonly type: 'draft_failed'; readonly key: string; readonly stale: boolean }
  | { readonly type: 'typed'; readonly text: string }
  | { readonly type: 'restore_request'; readonly draftedId: string; readonly text: string }
  /** `chat` names the chat a change was sent from, so its failure never sets the line under another chat's box. */
  | { readonly type: 'problem'; readonly problem: string | null; readonly chat?: string }
  /**
   * A change refused because the drafted workflow has a newer revision. Its card, `revision`, joins the chat the change was sent from,
   * and only then does the change target move to `newest`, so Send again changes the revision the person can see. The words stay
   * in the box, and `problem` says nothing was changed.
   */
  | { readonly type: 'change_conflict'; readonly chat: string; readonly draftedId: string; readonly revision: number; readonly newest: number; readonly name: string | null; readonly problem: string }
  | { readonly type: 'note'; readonly text: string }
  | { readonly type: 'note_read' }
  | { readonly type: 'change_start'; readonly changing: Changing }
  | { readonly type: 'change_cancel' }
  | { readonly type: 'panel_open'; readonly item: PanelItem; readonly from: number | null }
  | { readonly type: 'panel_push'; readonly item: PanelItem }
  | { readonly type: 'panel_back' }
  | { readonly type: 'panel_close' }

/** What the side panel shows, and the item Back returns to, or null when it is closed. */
export function panelOf(panel: PanelState | null): { readonly item: PanelItem; readonly from: number | null; readonly previous: PanelItem | null; readonly root: PanelItem } | null {
  const item = panel?.stack.at(-1)
  if (!panel || !item) return null
  return { item, from: panel.from, previous: panel.stack.at(-2) ?? null, root: panel.stack[0] ?? item }
}

function pushed(panel: PanelState | null, item: PanelItem): PanelState {
  if (!panel) return { stack: [item], from: null }
  const key = panelKey(item)
  const held = panel.stack.findIndex((held) => panelKey(held) === key)
  const stack = held >= 0 ? panel.stack.slice(0, held + 1) : [...panel.stack, item].slice(-HISTORY_MAX)
  return { ...panel, stack }
}

export const deskOf = (desks: Desks, user: string): Desk => desks[user] ?? EMPTY_DESK

function withPanel(desk: Desk, panel: PanelState | null): Desk {
  const before = desk.panel?.stack.at(-1)
  const after = panel?.stack.at(-1)
  const left = before?.kind === 'draft' && (after?.kind !== 'draft' || after.id !== before.id)
  const changedTarget = after?.kind === 'draft' && desk.changing && after.id !== desk.changing.draftedId
  const focus = recentDraft(desk.thread, undefined, desk.leftDraftAt)?.focus
  const plan = currentPlan(desk.thread, desk.leftDraftAt)
  const switched = (focus || plan || desk.review) && (after?.kind === 'workflow' || after?.kind === 'build' || (after?.kind === 'draft' && after.id !== focus?.drafted_id))
  if (!left && !changedTarget && !switched) return { ...desk, panel }
  return { ...desk, panel, changing: null, review: null, leftDraftAt: desk.thread.last }
}

function withReply(desk: Desk, thread: Thread, reply: PlannerReply): Desk {
  const showing = desk.panel?.stack.at(-1)?.kind === 'plan'
  const next = { ...desk, thread, lost: null, review: null }
  if (reply.answer !== 'discovery') return showing ? { ...next, panel: null } : next
  if (currentPlan(thread, desk.leftDraftAt) !== reply) return next
  const open = showing || (readyForReview(reply) && !desk.text.trim())
  return { ...next, changing: null, panel: open ? { stack: [{ kind: 'plan', id: reply.plan_id }], from: null } : null }
}

function deskReducer(desk: Desk, action: DeskAction): Desk {
  switch (action.type) {
    case 'recover_plan': {
      if (desk.thread.chat || desk.thread.messages.length || desk.changing || desk.panel || desk.text) return desk
      const { chat, press } = action.reference
      const review: Review = press ? { kind: 'unknown', press } : { kind: 'resume' }
      return { ...desk, thread: { ...desk.thread, chat }, review }
    }
    case 'review':
      return sameChat(desk.thread, action.chat) ? { ...desk, review: action.review } : desk
    case 'draft_failed': {
      if (desk.review?.kind !== 'creating' || desk.review.press.key !== action.key) return desk
      return { ...desk, review: action.stale ? { kind: 'stale' } : { kind: 'unknown', press: desk.review.press } }
    }
    case 'draft_result': {
      if (desk.review?.kind !== 'creating' || desk.review.press.key !== action.key) return desk
      const thread = threadReducer(desk.thread, { type: 'arrived', chat: desk.review.press.body.chat, reply: action.reply })
      return withReply(desk, thread, action.reply)
    }
    case 'typed':
      return { ...desk, text: action.text }
    case 'restore_request': {
      const last = desk.thread.messages.at(-1)
      const focus = recentDraft(desk.thread, undefined, desk.leftDraftAt)?.focus
      if (!last || (draftedIn(last) !== action.draftedId && focus?.drafted_id !== action.draftedId) || desk.text || desk.changing || panelOf(desk.panel)?.item.kind === 'draft') return desk
      return { ...desk, text: action.text, problem: null, leftDraftAt: desk.thread.last }
    }
    case 'problem':
      if (!sameChat(desk.thread, action.chat)) return desk
      return { ...desk, problem: action.problem }
    case 'note':
      return { ...desk, note: { id: (desk.note?.id ?? 0) + 1, text: action.text } }
    case 'change_start': {
      const focus = recentDraft(desk.thread, undefined, desk.leftDraftAt)?.focus
      const switched = focus && (focus.drafted_id !== action.changing.draftedId || focus.revision !== action.changing.revision)
      const plan = currentPlan(desk.thread, desk.leftDraftAt) ?? desk.review
      return { ...desk, changing: action.changing, problem: null, ...(switched || plan ? { leftDraftAt: desk.thread.last } : {}), ...(plan ? { review: null, panel: null } : {}) }
    }
    case 'change_cancel':
      return { ...desk, changing: null }
    case 'change_sent':
      return { ...desk, thread: threadReducer(desk.thread, action), problem: null }
    case 'changed':
      // A change saved for a chat they left never empties the box, the line or the change target of the chat shown.
      if (!sameChat(desk.thread, action.chat)) return desk
      return { ...desk, thread: threadReducer(desk.thread, action), text: '', problem: null, changing: null }
    case 'change_conflict': {
      if (!sameChat(desk.thread, action.chat)) return desk
      const { chat, draftedId, revision } = action
      const thread = showsRevision(desk.thread, draftedId, revision) ? desk.thread : threadReducer(desk.thread, { type: 'draft_card', draftedId, revision, chat })
      const changing = desk.changing?.draftedId === draftedId ? { ...desk.changing, name: action.name ?? desk.changing.name, revision: action.newest } : desk.changing
      return { ...desk, thread, problem: action.problem, changing }
    }
    case 'note_read':
      return { ...desk, note: null }
    case 'panel_open':
      return withPanel(desk, { stack: [action.item], from: action.from })
    case 'panel_push':
      return withPanel(desk, pushed(desk.panel, action.item))
    case 'panel_back':
      return desk.panel && desk.panel.stack.length > 1 ? withPanel(desk, { ...desk.panel, stack: desk.panel.stack.slice(0, -1) }) : desk
    case 'panel_close':
      return withPanel(desk, null)
    case 'sent':
      return { ...desk, thread: threadReducer(desk.thread, action), text: action.keepsBox === true ? desk.text : '', problem: null }
    case 'failed': {
      if (!sameChat(desk.thread, action.chat)) return desk
      const both = action.restore && desk.text && action.restore !== desk.text
      const text = both ? `${action.restore}\n${desk.text}` : action.restore ?? desk.text
      return { ...desk, thread: threadReducer(desk.thread, action), text, problem: action.problem ?? desk.problem, lost: action.lost ?? null }
    }
    case 'answered':
      if (!sameChat(desk.thread, action.chat)) return desk
      // A draft still in the panel would otherwise capture the first question of the new task.
      if (action.reply.answer === 'reply' && action.reply.context === 'reset') {
        return { ...desk, thread: threadReducer(desk.thread, action), panel: null, changing: null, lost: null }
      }
      return withReply(desk, threadReducer(desk.thread, action), action.reply)
    case 'new_chat':
      return { ...desk, thread: threadReducer(desk.thread, action), text: '', problem: null, panel: null, changing: null, lost: null, review: null, leftDraftAt: 0 }
    case 'arrived':
    case 'resumed':
    case 'draft_card':
    case 'asked_behind': {
      const thread = threadReducer(desk.thread, action)
      if (thread === desk.thread || (!desk.review && !currentPlan(desk.thread, desk.leftDraftAt))) return { ...desk, thread }
      return { ...desk, thread, panel: null, review: null, leftDraftAt: desk.thread.last }
    }
    default:
      return { ...desk, thread: threadReducer(desk.thread, action) }
  }
}

/** The action is for one person's desk, named when it was sent, because an answer can arrive after the person has changed. */
export function desksReducer(desks: Desks, { user, action }: { readonly user: string; readonly action: DeskAction }): Desks {
  return { ...desks, [user]: deskReducer(deskOf(desks, user), action) }
}
