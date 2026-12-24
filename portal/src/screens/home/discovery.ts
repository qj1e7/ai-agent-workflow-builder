import type { DraftPress } from '../../api/plannerQueries'
import type { DiscoveryInput, DiscoveryReply, PlannerAnswerIn } from '../../api/types'
import type { LostRequest, Thread } from './threadState'

export type PlanAction = NonNullable<DiscoveryInput['action']>

export const DAYS = [
  ['every_day', 'Every day'], ['weekdays', 'Every weekday'],
  ['monday', 'Every Monday'], ['tuesday', 'Every Tuesday'], ['wednesday', 'Every Wednesday'],
  ['thursday', 'Every Thursday'], ['friday', 'Every Friday'], ['saturday', 'Every Saturday'],
  ['sunday', 'Every Sunday'], ['manual', 'Only run it manually'],
] as const

/** Use only the checked day and clock. A reply’s prose is never an instruction. */
export function previewWords(plan: DiscoveryReply): string | null {
  const option = plan.schedule_preview
  if (!option || !/^(?:[01]\d|2[0-3]):[0-5][05]$/.test(option.at)) return null
  const selected = DAYS.find(([id]) => id !== 'manual' && id === option.day)
  return selected ? `${selected[1]} at ${option.at}` : null
}

export function selectsPreview(text: string): boolean {
  return /^(?:please )?(?:use|apply|go with) (?:that|the suggested|the proposed) (?:schedule|time)(?:,? please)?[.!]?$/i.test(text.trim().replace(/\s+/g, ' '))
}

export function activePreview(plan: DiscoveryReply, lost: LostRequest | null | undefined): string | null {
  const choice = previewWords(plan)
  if (!lost) return choice
  // After a lost answer only the same schedule press can reuse this turn’s key.
  return 'chat' in lost && lost.discovery?.action === 'schedule' && lost.discovery.plan_id === plan.plan_id &&
    lost.discovery.revision === plan.revision && lost.text === choice ? choice : null
}

export type Review =
  | { readonly kind: 'editing'; readonly label: string; readonly field: string }
  | { readonly kind: 'paused' }
  | { readonly kind: 'resume' }
  | { readonly kind: 'stale' }
  | { readonly kind: 'unavailable' }
  | { readonly kind: 'creating' | 'unknown'; readonly press: DraftPress }

/** After rollout stops, an Operator can still check a press made before the stop.
 * A missing receipt cannot reopen the plan or start a legacy draft. */
export function receiptReview(review: Review | null | undefined): Review | null {
  if (review?.kind === 'unknown' || review?.kind === 'creating') return review
  return review?.kind === 'stale' ? { kind: 'unavailable' } : null
}

export interface Planner {
  readonly plan: DiscoveryReply | null
  readonly review: Review | null
  readonly canCreate: boolean
  readonly preview: string | null
  readonly tell: (action: PlanAction, text: string) => void
  readonly edit: (label: string | null, field?: string) => void
  readonly pause: (paused: boolean) => void
  readonly create: () => void
}

export function currentPlan(thread: Thread, leftAt = 0): DiscoveryReply | null {
  const last = thread.messages.findLast(m => m.id > leftAt && m.kind !== 'me' && m.kind !== 'thinking' && !(m.kind === 'reply' && m.reply.answer === 'offline'))
  return last?.kind === 'reply' && last.reply.answer === 'discovery' ? last.reply : null
}

export function readyForReview(plan: DiscoveryReply): boolean {
  return !!plan.review_id && !plan.field && !plan.question && !plan.blocked
}

export function discoveryFor(ask: PlannerAnswerIn, plan: DiscoveryReply | null): DiscoveryInput | null {
  if (!ask.text || ask.intent || ask.answering || ask.drafted_id || ask.use_case_id) return null
  if (plan) return { plan_id: plan.plan_id, revision: plan.revision, action: ask.discovery?.action ?? 'message' }
  return ask.discovery ?? { action: 'message' }
}

export function changedFacts(thread: Thread, plan: DiscoveryReply): ReadonlySet<string> {
  const previous = thread.messages.findLast(message =>
    message.kind === 'reply' && message.reply.answer === 'discovery' &&
    message.reply.plan_id === plan.plan_id && message.reply.revision < plan.revision,
  )
  if (previous?.kind !== 'reply' || previous.reply.answer !== 'discovery') return new Set()
  const before = new Map(previous.reply.facts.map(fact => [fact.field, fact.value]))
  return new Set(plan.facts.filter(fact => before.has(fact.field) && before.get(fact.field) !== fact.value).map(fact => fact.field))
}
