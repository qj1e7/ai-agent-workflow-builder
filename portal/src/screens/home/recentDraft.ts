import type { DraftedWorkflowView, QuestionReply } from '../../api/types'
import type { PanelItem } from '../../ui/sidePanel'
import { asksAboutTheDraft, isConversation } from './draftQuestion'
import { draftedIn, type Thread } from './threadState'

/** A question may refer to a visible card. A change requires the server's exact revision, too. */
export function recentDraft(thread: Thread, panel: PanelItem | undefined) {
  const last = thread.messages.findLast(m => m.kind !== 'me' && !(m.kind === 'reply' && m.reply.answer === 'offline'))
  const reply = last?.kind === 'reply' ? last.reply : undefined
  const focus = reply?.answer === 'draft_started' || reply?.answer === 'question' ? reply.draft_focus : undefined
  const id = focus?.drafted_id ?? (last && draftedIn(last))
  if (panel?.kind === 'draft' && panel.id !== id) return { id: panel.id, focus: null }
  if (panel?.kind === 'workflow' || panel?.kind === 'build') return null
  return id ? { id, focus } : null
}

const POINTS_HERE = /\b(?:this|it|that|the (?:draft|plan|ticket|workflow|schedule)|approve|approval|what (?:time|happens|would happen)|when|who signs|what if|which project|what else|need anything|need from me|next|preview|recap)\b/i
const ELSEWHERE = /\b(?:other|another|my workflows|workflows|watchlist|last run|needs me|team settings)\b/i

export function asksAboutRecentDraft(text: string): boolean {
  return isConversation(text) || (asksAboutTheDraft(text) && POINTS_HERE.test(text) && !ELSEWHERE.test(text))
}

/** The server checks the entire phrase, selection, revision and existing schedule again. */
const MOVE_TIME = /^(?:(?:please|could you|can you|would you|let['’]s)\s+)?(?:move|set|make|change|shift)\s+(?:it|that|this|the (?:time|schedule))\s+(?:(?:to|for|at)\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?:\s+instead)?(?:,?\s+please)?[.?!]?$/i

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
