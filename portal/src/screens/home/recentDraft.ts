import type { DraftedWorkflowView, QuestionReply } from '../../api/types'
import type { PanelItem } from '../../ui/sidePanel'
import { needsBookingSystem } from '../drafted/drafted'
import { asksAboutTheDraft, isConversation } from './draftQuestion'
import { draftedIn, type Thread } from './threadState'

/** A question may refer to a visible card. A change requires the server's exact revision, too. */
export function recentDraft(thread: Thread, panel: PanelItem | undefined, leftDraftAt = 0) {
  const last = thread.messages.findLast(m => m.id > leftDraftAt && m.kind !== 'me' && !(m.kind === 'reply' && m.reply.answer === 'offline'))
  const reply = last?.kind === 'reply' ? last.reply : undefined
  const focus = reply?.answer === 'draft_started' || reply?.answer === 'question' ? reply.draft_focus : undefined
  const id = focus?.drafted_id ?? (last && draftedIn(last))
  if (panel?.kind === 'draft' && panel.id !== id) return { id: panel.id, focus: null }
  if (panel?.kind === 'workflow' || panel?.kind === 'build') return null
  return id ? { id, focus } : null
}

/** The server checks whether this chat still owns the question when the answer arrives. */
export function bookingTarget(view: DraftedWorkflowView | undefined, focus: QuestionReply['draft_focus']) {
  return view && needsBookingSystem(view) && focus?.drafted_id === view.drafted_id && focus.revision === view.revision ? focus : null
}

const POINTS_HERE = /\b(?:this|it|that|the (?:draft|plan|ticket|workflow|schedule)|approve|approval|what (?:time|happens|happened|would happen)|when|who signs|what if|which project|what else|need anything|need from me|next|preview|recap)\b/i
const ELSEWHERE = /\b(?:other|another|my workflows|workflows|watchlist|last run|needs me|team settings)\b/i
const PLAN_PROGRESS = /\b(?:we (?:decided|agreed|picked|chosen|settled|(?:still )?missing)|where (?:are we|did we leave off)|what(?:’s|'s| is) (?:still )?(?:left|missing))\b/i

const SOURCE_SWITCH = /\bwhy (?:did|have) (?:we|you) (?:(?:go|gone|move[ds]?|change[ds]?) from|switch(?:ed)?)\b/i

export function asksAboutRecentDraft(text: string): boolean {
  return isConversation(text) || (asksAboutTheDraft(text) && (POINTS_HERE.test(text) || PLAN_PROGRESS.test(text) || SOURCE_SWITCH.test(text)) && !ELSEWHERE.test(text))
}

/** The server checks the entire phrase, selection, revision and existing schedule again. */
const MOVE_TIME = /^(?:(?:actually|sorry),?\s+)?(?:(?:please|could you|can you|would you|let['’]s)\s+)?(?:move|set|make|change|shift)\s+(?:it|that|this|the (?:time|schedule))\s+(?:(?:to|for|at)\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?:\s+instead)?(?:,?\s+please)?[.?!]?$/i

export const movesTime = (text: string): boolean => MOVE_TIME.test(text)

/** Ask for a complete clock before sending a saved change. Leave the original in the box. */
export function clockQuestion(text: string): string | null {
  const match = MOVE_TIME.exec(text)
  if (!match) return null
  const hour = Number(match[1])
  const minute = match[2]
  const half = match[3]
  if (!minute && !half && hour >= 1 && hour <= 12) return `Did you mean ${String(hour)} am or ${String(hour)} pm? Add am or pm and send it again.`
  if ((!minute && !half) || (half ? hour < 1 || hour > 12 : hour > 23) || Number(minute) > 59) return 'What time did you mean? Try 10 am or 14:30.'
  return null
}

/** A setting stays on the same card. Say what that revision actually contains. */
export function timingReply(view: DraftedWorkflowView): QuestionReply {
  const when = view.settings.find(setting => setting.kind === 'run_time')?.value
  const which = view.name ? '“' + view.name + '”' : 'The draft'
  const text = when ? which + ' is now set for ' + when + ' in the draft.' : 'The draft shows the latest schedule.'
  return { answer: 'question', text, draft_focus: { drafted_id: view.drafted_id, revision: view.revision }, trace_id: null, looked_at: ['workflows'], about_software: [], parts: [] }
}

/** A replacement without an edit target must not create another workflow from a fragment. */
export function replacementOfDraft(text: string): boolean {
  const words = text.trim().replace(/^(?:actually|please|no|sorry)[,\s]+/i, '')
  if (movesTime(text.trim()) || asksAboutTheDraft(words)) return false
  return /^(?:instead\b|(?:use|send|put|post|create|try|make|do|switch)\b.*\binstead\b|(?:replace|swap)\b.+\b(?:with|for)\b|(?:change|switch) (?:it|this|that|the (?:destination|source|project|schedule|title|name)) to\b)/i.test(words)
}

/** A failed draft has nothing to edit. Only point to a change action on an editable card. */
export function changeHint(view: DraftedWorkflowView | undefined): string {
  if (view?.state === 'not_drafted') return 'The earlier request didn’t produce a draft. Include the full task with your change and send it again.'
  if (view?.state === 'draft' && view.in_n8n === null) return 'To update the draft, choose Ask for a change on its card. To start a separate task, use New chat.'
  return 'I can’t apply that change here. Check the draft’s current status or start a separate task in New chat.'
}
