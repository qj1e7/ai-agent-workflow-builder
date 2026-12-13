/**
 * The four states a workflow has, and the one word each is called by (ADR 0066, point 3). Every pill, filter and list reads this table,
 * so a fifth word cannot appear on one screen alone.
 */
export type WorkflowState = 'draft' | 'waiting' | 'live' | 'paused'

export const STATE_LABEL: Readonly<Record<WorkflowState, string>> = {
  draft: 'Draft',
  waiting: 'Waiting for approval',
  live: 'Live',
  paused: 'Paused',
}
