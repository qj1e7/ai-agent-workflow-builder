import type { DeployNeedsView } from '../../api/types'

/** The card's Approves row (ADR 0066, point 1 of the card): who approves going live, and, only with an Ask an Approver step, who approves each run. */
export const APPROVES = 'Approves'

const EACH_RUN = 'any Approver except you, on each run.'

/** A step with a number (ADR 0070, section 5): the server's number, or `unfixed` while the person's number isn't one. */
const askedWords = (ask: number | 'unfixed' | null | undefined): string =>
  ask === 'unfixed' ? 'any Approver except you, above a number of records. Fix the number first.' : typeof ask === 'number' ? `any Approver except you, only above ${String(ask)} ${ask === 1 ? 'record' : 'records'}.` : EACH_RUN

/** Why nobody approves it: it only reads and reports, or approval is off. */
const NOBODY = { reads: 'It only reads and reports.', off: 'Approval is off.' } as const

/**
 * One line, from the approval control and the Ask an Approver steps the platform laid out. An Approver approves once before it goes
 * live, or two do when it deletes something or changes who has access. Under Ask by risk nobody does when it only reads and reports, and
 * while approval is off nobody does at all (ADR 0070). A step that stands before a write adds each run's own approval, and with none the runs ask nobody.
 */
export function approvesLine(view: { readonly approval_off: boolean; readonly needs?: DeployNeedsView | null }, steps: readonly { readonly kept: boolean }[], ask?: number | 'unfixed' | null): string {
  const perRun = steps.some((step) => step.kept)
  const nobody = view.approval_off ? NOBODY.off : view.needs?.approvers === 0 ? NOBODY.reads : null
  if (nobody !== null) return perRun ? `Nobody before it goes live. ${nobody} Then ${askedWords(ask)}` : `Nobody. ${nobody}`
  return `${(view.needs?.approvers ?? 1) > 1 ? 'Two Approvers, one after the other,' : 'An Approver, once,'} before it goes live. ${perRun ? `Then ${askedWords(ask)}` : 'Its runs ask nobody.'}`
}
