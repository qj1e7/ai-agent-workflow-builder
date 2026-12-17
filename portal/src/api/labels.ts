import type {
  ActivityKind,
  ApprovalStepStatus,
  FailureStage,
  Refusal,
  Role,
  RunOutcome,
  RunState,
  Trigger,
  Verdict,
} from './types'

export const runStateLabel: Record<RunState, string> = {
  pending: 'Starting',
  working: 'Working',
  proposed: 'Preparing a request',
  awaiting_approval: 'Waiting for an Approver',
  acting: 'Writing',
  succeeded: 'Done',
  rejected: 'Declined',
  failed: 'Stopped',
  skipped: 'Skipped',
  expired: 'No answer',
  lost: 'Lost',
}

/** Who started a run, as people say it: "Alice", or "Alice’s schedule" for a scheduled check. */
export function starterName(name: string, trigger: Trigger | undefined): string {
  return trigger === 'schedule' ? `${name}’s schedule` : name
}

export const failureStageLabel: Record<FailureStage, string> = {
  pending: 'Starting up',
  working: 'While the agents were working',
  proposed: 'While the request was prepared',
  acting: 'While writing',
}

export const refusalLabel: Record<Refusal, string> = {
  own_work: 'This run is your own work, so another Approver must decide.',
  not_an_approver: 'Only Approvers can decide this request.',
  not_eligible: 'You are not one of the Approvers for this step.',
  decided_earlier_step: 'You decided an earlier step, so another Approver must decide.',
  wrong_step: 'This is not the step that is waiting for a decision.',
  not_open: 'This request is not open for a decision.',
  stale_digest: 'The request changed after you opened this page. Reload to see what will be written.',
  invalid_decisions: 'The answers on record don’t add up, so nobody can decide this. Ask an Admin to contact whoever runs the platform.',
  live_check: 'The live check didn’t pass, so nothing was approved. The request stays open.',
}

export const approvalStepStatusLabel: Record<ApprovalStepStatus, string> = {
  waiting: 'Waiting for the earlier step',
  open: 'Waiting for an Approver',
  approved: 'Approved',
  declined: 'Declined',
  expired: 'No answer',
  cancelled: 'Deleted before an answer',
  closed: 'Closed by an update',
}

export const verdictLabel: Record<Verdict, string> = {
  approve: 'Approved',
  decline: 'Declined',
}

export const runOutcomeLabel: Record<RunOutcome, string> = {
  written: 'Written',
  nothing_to_write: 'Changed nothing',
  test_passed: 'Test run passed',
  may_have_changed: 'May have changed data',
}

export const roleLabel: Record<Role, string> = {
  operator: 'Operator',
  approver: 'Approver',
  admin: 'Admin',
}

const connectorNames: Record<string, string> = {
  jira: 'Jira',
  github: 'GitHub',
  confluence: 'Confluence',
  gitlab: 'GitLab',
  teams: 'Teams',
}

const operationNames: Record<string, string> = {
  create_ticket: 'Create a ticket',
  read_releases: 'Read releases',
}

function humanise(raw: string): string {
  const spaced = raw.replaceAll('_', ' ').trim()
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}

export function connectorLabel(connector: string): string {
  return connectorNames[connector] ?? humanise(connector)
}

/** Words that go on after a comma, as "last run today, an agent could not finish its work". A name or a code at the start keeps its capitals. */
export function lowerStart(words: string): string {
  const named = /^[A-Z]{2}/.test(words) || Object.values(connectorNames).some((name) => new RegExp(`^${name}\\b`).test(words))
  return named ? words : `${words.charAt(0).toLowerCase()}${words.slice(1)}`
}

/** The connector whose label appears as a whole word, case-insensitive. */
export function connectorNamedIn(words: string): string | null {
  const lower = words.toLowerCase()
  for (const [connector, label] of Object.entries(connectorNames)) {
    if (new RegExp(`\\b${label.toLowerCase()}\\b`).test(lower)) return connector
  }
  return null
}

export function operationLabel(operation: string): string {
  return operationNames[operation] ?? humanise(operation)
}

/**
 * The thing an operation writes, from the contract's verb_object operation keys: create_ticket gives
 * ticket, update_page gives page. Empty when the key has no object part.
 */
export function objectNoun(operation: string): string {
  const parts = operation.split('_').filter(Boolean)
  return parts.length > 1 ? (parts.at(-1) ?? '') : ''
}

/** "Operator", "Operator and Approver" or "Operator, Approver and Admin". */
export function rolesLabel(roles: readonly Role[]): string {
  const names = roles.map((role) => roleLabel[role])
  const last = names.pop()
  return names.length > 0 ? `${names.join(', ')} and ${last}` : (last ?? '')
}

const plumbingKinds: ReadonlySet<ActivityKind> = new Set<ActivityKind>([
  'leg_dispatched',
  'step_started',
  'step_finished',
  'step_retried',
])

export function isPlumbingKind(kind: ActivityKind): boolean {
  return plumbingKinds.has(kind)
}
