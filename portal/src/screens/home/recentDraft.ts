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

const POINTS_HERE = /\b(?:this|it|that|the (?:draft|plan|ticket|workflow|schedule)|approve|approval|what (?:time|happens|would happen)|when|who signs|what if|which project|what else|preview|recap)\b/i
const ELSEWHERE = /\b(?:other|another|my workflows|workflows|watchlist|last run|needs me|team settings)\b/i

export function asksAboutRecentDraft(text: string): boolean {
  return isConversation(text) || (asksAboutTheDraft(text) && POINTS_HERE.test(text) && !ELSEWHERE.test(text))
}

/** The server checks the entire phrase, selection, revision and existing schedule again. */
export const movesTime = (text: string): boolean =>
  /^(?:(?:please|could you|can you|would you|let['’]s)\s+)?(?:move|set|make|change|shift)\s+(?:it|that|this|the (?:time|schedule))\s+(?:(?:to|for|at)\s+)?\d{1,2}(?::\d{2})?\s*(?:am|pm)?(?:\s+instead)?(?:,?\s+please)?[.?!]?$/i.test(text)

/** A setting stays on the same card. Say what that revision actually contains. */
export function timingReply(view: DraftedWorkflowView): QuestionReply {
  const when = view.settings.find(setting => setting.kind === 'run_time')?.value
  const which = view.name ? '“' + view.name + '”' : 'The draft'
  const text = when ? which + ' is now set for ' + when + ' in the draft.' : 'The draft shows the latest schedule.'
  return { answer: 'question', text, draft_focus: { drafted_id: view.drafted_id, revision: view.revision }, trace_id: null, looked_at: ['workflows'], about_software: [], parts: [] }
}
