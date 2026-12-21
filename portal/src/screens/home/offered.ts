import type { PlannerAnswerIn } from '../../api/types'
import type { Thread } from './threadState'

/**
 * The stable ids of the workflows the Planner's last reply listed to pick from, in the order it showed them, sent back with the next
 * message as previous.offered (C06). "The second one." then means the second workflow shown, by its id, whatever order the list has
 * by the next message. The Planner looks each id up among the person's own workflows, so it trusts none of them.
 */
export function offeredOf(thread: Thread): string[] {
  // An offline answer read nothing, so a retry after it still carries the list before it, as previousOf does (C10).
  const last = thread.messages.findLast((m) => m.kind === 'reply' && m.reply.answer !== 'offline')
  if (last?.kind !== 'reply' || last.reply.answer !== 'reply') return []
  return last.reply.offered ?? []
}

/** The message to the Planner with the offered ids of the reply before it, when it listed any. */
export function withOffered(ask: PlannerAnswerIn, thread: Thread): PlannerAnswerIn {
  const offered = offeredOf(thread)
  return ask.previous == null || offered.length === 0 ? ask : { ...ask, previous: { ...ask.previous, offered } }
}
