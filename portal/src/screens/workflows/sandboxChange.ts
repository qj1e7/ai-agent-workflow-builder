import type { ChangeView, WorkflowChangeOut } from '../../api/types'
import { curly, DONE_IN_SANDBOX, EDIT_IN_SANDBOX } from '../drafted/drafted'

export const MAKE_A_SANDBOX_COPY = 'Make a sandbox copy to change'
export const KEEPS_RUNNING = 'The live version keeps running until you deploy the copy.'
export const SEE_WHAT_CHANGED = 'See what changed'
export { APPROVAL_OFF_WORDS, DEPLOY_TO_LIVE } from '../drafted/drafted'
export const DISCARD = 'Discard'
export const FIX_IT_FOR_ME = 'Fix it for me'
/** What Fix it for me on a change does and never does, beside the button, so nobody reads it as going live (principle 6). */
export const FIX_NEVER = 'Nothing is written and nothing goes live. The fixed version is checked again and still needs Deploy to live.'
/**
 * The question Discard asks. Any Operator may discard a change, so one that is someone else's is named, and nobody drops a copy they
 * never saw (walk Z1, W1). A change that goes back to an earlier version has no sandbox copy (ADR 0070).
 */
export function sureDiscard(change: Pick<ChangeView, 'opened_by' | 'opened_by_name' | 'back_to'>, meId: string | undefined): string {
  const whose = change.opened_by === meId ? 'this change' : `${change.opened_by_name}’s change`
  return change.back_to == null ? `Discard ${whose} and its sandbox copy?` : `Discard ${whose}?`
}
export { DONE_IN_SANDBOX }

/**
 * Where a workflow's n8n access stands once the platform has answered (ADR 0058, decision 5). Until it answers nothing opens n8n,
 * so no press goes to the platform's own n8n by a gap. The platform says whether a sandbox n8n is linked, so the live workflow is
 * never offered in the platform's own n8n where one is, whatever this person may do. With none, staff may still hold it as before.
 */
export type Sandbox = { readonly kind: 'loading' } | { readonly kind: 'none' } | { readonly kind: 'offered'; readonly offer: WorkflowChangeOut }

export function sandboxOf(query: { readonly data?: WorkflowChangeOut | undefined; readonly isError: boolean }): Sandbox {
  if (query.isError) return { kind: 'none' }
  const offer = query.data
  if (!offer) return { kind: 'loading' }
  return offer.sandbox === 'available' ? { kind: 'offered', offer } : { kind: 'none' }
}

/** The states the workflow page says something about. Live and dropped ones are over, and the versions say the rest. */
const SHOWN: ReadonlySet<ChangeView['state']> = new Set(['open', 'read_back', 'checked', 'sent', 'approved', 'tried', 'test_failed', 'declined'])
const BAD: ReadonlySet<ChangeView['state']> = new Set(['test_failed', 'declined'])
const WITH_OPENER: ReadonlySet<ChangeView['state']> = new Set(['open', 'read_back', 'checked'])

export const showsChange = (change: ChangeView | null): change is ChangeView => change !== null && SHOWN.has(change.state)

export interface ChangeWords {
  readonly tone: 'wait' | 'bad' | 'off'
  /** Code's own words for the state. For a copy someone else is changing, the platform's reason, which names them. */
  readonly text: string
}

/** The banner's words. The state's own `said` for the person who has the copy and for every state after it is sent, else why it is not theirs. */
export function changeWords(offer: WorkflowChangeOut): ChangeWords | null {
  const { change } = offer
  if (!showsChange(change)) return null
  const someoneElses = WITH_OPENER.has(change.state) && !offer.can_change && offer.why_not !== null
  const text = curly(someoneElses ? (offer.why_not ?? change.said) : change.said)
  return { tone: BAD.has(change.state) ? 'bad' : change.state === 'sent' ? 'wait' : 'off', text }
}

/** The button the copy's state leads with, or null. A page that draws one more main button draws it as a plain one. */
export function leadingPress(change: ChangeView | null): 'done' | 'deploy' | null {
  if (!showsChange(change)) return null
  if (change.can_done) return 'done'
  return change.can_deploy ? 'deploy' : null
}

/** The button that opens the copy: Make a sandbox copy to change, or Edit in the sandbox for the person's own copy that is still open. */
export const openWords = (change: ChangeView | null): string => (showsChange(change) && WITH_OPENER.has(change.state) ? EDIT_IN_SANDBOX : MAKE_A_SANDBOX_COPY)

export const changeLink = (approvalId: string): string => `/deploy-approvals/${encodeURIComponent(approvalId)}`
