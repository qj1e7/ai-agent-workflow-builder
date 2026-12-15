/** The card's Approves row (ADR 0066, point 1 of the card): who approves going live, and, only with an Ask an Approver step, who approves each run. */
export const APPROVES = 'Approves'

const EACH_RUN = 'any Approver except you, on each run.'

/**
 * One line, from the approval switch and the Ask an Approver steps the platform laid out. With the switch on, an Approver approves once
 * before it goes live, or two do when it deletes something or changes who has access (ADR 0070). A step that stands before a write adds each run's own approval, and with none the runs ask nobody.
 */
export function approvesLine(approvalOff: boolean, steps: readonly { readonly kept: boolean }[], approvers = 1): string {
  const perRun = steps.some((step) => step.kept)
  if (approvalOff) return perRun ? `Nobody before it goes live. Approval is off. Then ${EACH_RUN}` : 'Nobody. Approval is off.'
  return `${approvers > 1 ? 'Two Approvers, one after the other,' : 'An Approver, once,'} before it goes live. ${perRun ? `Then ${EACH_RUN}` : 'Its runs ask nobody.'}`
}
