import { useState } from 'react'
import { useCacheScope, useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import { isConflict, liveCheckRefusalOf, refusalOf, useDecide } from '../../api/queries'
import type { ApprovalStepView, ApprovalView, DecisionIn, DecisionView, Verdict } from '../../api/types'
import { lineText, pressedLate } from '../decision/card'
import type { Declined } from './runModel'
import { CONFLICT_WORDS, declinedOfSteps, lockWords, type Party } from './words'

/** What the page says after the live check refused a yes. */
export const REQUEST_STAYS_OPEN = 'The request stays open.'

export function openStep(approval: ApprovalView): ApprovalStepView | null {
  return approval.steps.find((step) => step.status === 'open') ?? null
}

/**
 * Where a request stands, from its steps: waiting at one step, or over. Only an open request takes a decision, so an expired,
 * cancelled or decided one says why instead of offering buttons.
 */
export type Standing =
  | { readonly is: 'open'; readonly step: number; readonly steps: number; readonly approvedBy: readonly string[] }
  | { readonly is: 'approved'; readonly by: readonly string[]; readonly at: string | null }
  | { readonly is: 'declined'; readonly record: Declined; readonly at: string | null }
  | { readonly is: 'expired' | 'cancelled' | 'closed' }

export function standingOf(steps: readonly ApprovalStepView[]): Standing {
  const declined = steps.find((step) => step.status === 'declined')
  if (declined) return { is: 'declined', record: declinedOfSteps(steps) ?? { by: declined.decided_by ?? '', approvedBy: [], reason: declined.reason ?? null }, at: declined.decided_at ?? null }
  if (steps.some((step) => step.status === 'expired')) return { is: 'expired' }
  if (steps.some((step) => step.status === 'cancelled')) return { is: 'cancelled' }
  if (steps.some((step) => step.status === 'closed')) return { is: 'closed' }
  const approved = steps.filter((step) => step.status === 'approved')
  const by = approved.flatMap((step) => (step.decided_by ? [step.decided_by] : []))
  const open = steps.find((step) => step.status === 'open' || step.status === 'waiting')
  if (open) return { is: 'open', step: open.index, steps: steps.length, approvedBy: by }
  return { is: 'approved', by, at: approved.at(-1)?.decided_at ?? null }
}

/**
 * The steps with this person's recorded decision in, until the platform's next read shows it. A later step no longer names them,
 * since no one says yes twice.
 */
export function stepsAfter(steps: readonly ApprovalStepView[], decision: DecisionView): readonly ApprovalStepView[] {
  if (steps.find((step) => step.index === decision.step)?.status !== 'open') return steps
  const status = decision.verdict === 'approve' ? ('approved' as const) : ('declined' as const)
  return steps.map((step) => {
    if (step.index === decision.step) return { ...step, status, decided_by: decision.by, decided_at: decision.at, reason: decision.reason ?? null }
    return step.index > decision.step ? { ...step, sent_to: (step.sent_to ?? []).filter((person) => person.id !== decision.by) } : step
  })
}

/**
 * How the person is tied to the run: the owner, the starter and the retriers, the same people the gate refuses.
 * It reads the approval's own fields, so it needs no events.
 */
export function partyOf(approval: ApprovalView | undefined, me: string | undefined): Party | null {
  if (!approval || me === undefined) return null
  return {
    ownsIt: approval.owner === me,
    startedIt: approval.started_by === me,
    retriedIt: approval.retried_by.includes(me),
    schedule: approval.trigger === 'schedule',
  }
}

/** What the agents found. The activity has it for good, and the approval holds it only while the request waits. */
export function foundOf(fromActivity: string, fromApproval: string | undefined): string {
  return fromActivity !== '' ? fromActivity : (fromApproval ?? '')
}

/** Where the person answers, kept with the decision for the record (ADR 0075, section 5). */
type AnsweredIn = DecisionIn['answered_in']

/** What the person decides. Only a decline takes a reason, and it is optional (spec 10.4). */
export type Choice = { readonly verdict: 'approve' } | { readonly verdict: 'decline'; readonly reason: string | null }

export const APPROVE: Choice = { verdict: 'approve' }

/** A few quick reasons to decline, as the prototype offers them. The software check has its own. */
export function declineReasons(template: string | undefined): readonly string[] {
  return template === 'software_watchlist' ? ['Not this week', 'Wrong version', 'Needs testing first'] : ['Not needed this time', 'Something in it is wrong']
}

/** What to post, or null when the platform said this person may not decide or nothing is open. Never from the stream. */
export function decisionFor(approval: ApprovalView | undefined, choice: Choice, answeredIn: AnsweredIn = 'app'): DecisionIn | null {
  if (!approval?.you_can_decide) return null
  const step = openStep(approval)
  if (!step) return null
  const body = { step: step.index, verdict: choice.verdict, digest: approval.digest, answered_in: answeredIn }
  return choice.verdict === 'decline' && choice.reason ? { ...body, reason: choice.reason } : body
}

/** Whether this person may say yes now: the platform says so, the request is open, and they haven't just decided it here. */
export function canDecideNow(approval: ApprovalView, decision: Pick<Decision, 'recorded' | 'steps'>): boolean {
  return approval.you_can_decide && standingOf(decision.steps ?? approval.steps).is === 'open' && decision.recorded === null
}

/** Whether a decision sent from this page belongs to this person and this request, so another request never shows it (review F01). */
export function sentHere<T extends { readonly by: string; readonly approvalId: string }>(sent: T | null, user: string, approvalId: string | undefined): sent is T {
  return sent !== null && sent.by === user && sent.approvalId === approvalId
}

export interface Decision {
  readonly pending: Verdict | null
  /** The verdict the platform recorded for this person on this page. */
  readonly recorded: Verdict | null
  /** The record of the decline the platform recorded for this person on this page. */
  readonly declined: Declined | null
  /** The request's steps with that decision in, ahead of the next read. Null until this person decides here. */
  readonly steps: readonly ApprovalStepView[] | null
  readonly error: string | null
  decide(this: void, choice: Choice): void
}

/**
 * It posts only when the platform said this person may decide. A second press before the first answer is dropped.
 * A dev user switch starts clean, because it remembers who sent it, and so does another request, because it remembers which one.
 */
export function useDecision(approval: ApprovalView | undefined, party: Party | null, onRecorded?: (decision: DecisionView) => void, answeredIn?: AnsweredIn): Decision {
  const mutation = useDecide(approval?.approval_id ?? '')
  const latch = useLatch()
  const user = useCacheScope()
  const errorWords = useErrorWords()
  const [sent, setSent] = useState<{ by: string; approvalId: string; verdict: Verdict } | null>(null)
  const mine = sentHere(sent, user, approval?.approval_id)

  function decide(choice: Choice): void {
    const body = decisionFor(approval, choice, answeredIn)
    if (!body || !approval) return
    latch.run((settled) => {
      setSent({ by: user, approvalId: approval.approval_id, verdict: choice.verdict })
      mutation.mutate(body, {
        onSuccess: (answer) => onRecorded?.(answer.decision),
        onSettled: settled,
      })
    })
  }

  let error: string | null = null
  if (mine && mutation.isError) {
    const refusal = refusalOf(mutation.error)
    const checked = liveCheckRefusalOf(mutation.error)
    const late = approval ? pressedLate(approval.card, mutation.error) : null
    if (late) error = lineText(late)
    else if (refusal) error = lockWords(refusal.refusal, party)
    else if (checked) error = `${checked.message} ${REQUEST_STAYS_OPEN}`
    else if (isConflict(mutation.error)) error = CONFLICT_WORDS
    else error = errorWords(mutation.error)
  }
  const recorded = mine && mutation.isSuccess ? mutation.data.decision : null
  const steps = recorded && approval ? stepsAfter(approval.steps, recorded) : null
  return {
    pending: mine && mutation.isPending ? sent.verdict : null,
    recorded: recorded ? recorded.verdict : null,
    declined: recorded?.verdict === 'decline' && steps ? declinedOfSteps(steps) : null,
    steps,
    error,
    decide,
  }
}
