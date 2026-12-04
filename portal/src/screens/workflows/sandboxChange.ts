import type { ChangeView, WorkflowChangeOut } from '../../api/types'
import { curly, DONE_IN_SANDBOX, EDIT_IN_SANDBOX } from '../drafted/drafted'

export const MAKE_A_SANDBOX_COPY = 'Make a sandbox copy to change'
export const KEEPS_RUNNING = 'The live version keeps running until you deploy the copy.'
export const SEE_WHAT_CHANGED = 'See what changed'
export { APPROVAL_OFF_WORDS, DEPLOY_TO_LIVE } from '../drafted/drafted'
export const DISCARD = 'Discard'
export const BUILD_IN_SANDBOX = 'Build it in the sandbox'
export const BUILT_THERE = 'Starts an empty workflow in the sandbox n8n. Nothing runs for real until it’s deployed to live.'
export const SURE_DISCARD = 'Discard this change and its sandbox copy?'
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

/** The platform's words for a workflow that is not running, and for a check that passed, as its change says them. */
const STAYS_PAUSED = 'stays paused'
const READY_TO_DEPLOY = ' Deploy it to live when it’s ready.'

/**
 * The banner's words. The state's own `said` for the person who has the copy and for every state after it is sent, else why it is not theirs.
 * The platform words every change for a workflow that is not running as paused, so a workflow it turned off reads "stays turned off". A
 * check that passed with something left to fix does not say it is ready to deploy, since the reason it can't be sits beside it.
 */
export function changeWords(offer: WorkflowChangeOut, turnedOff = false): ChangeWords | null {
  const { change } = offer
  if (!showsChange(change)) return null
  const someoneElses = WITH_OPENER.has(change.state) && !offer.can_change && offer.why_not !== null
  let text = curly(someoneElses ? (offer.why_not ?? change.said) : change.said)
  if (turnedOff) text = text.replace(STAYS_PAUSED, 'stays turned off')
  if (change.state === 'checked' && !change.can_deploy && change.why_not_deploy) text = text.replace(READY_TO_DEPLOY, '')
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
