import type { DraftedWorkflowView } from '../../api/types'
import { checksShown, failingChecks } from './ChecksBeforeDeploy'
import { unfixedOf, type AskEdits } from './DraftedSettings'
import { checkOf } from './send'

/** Every piece the draft shows. Each sits in exactly one tab of the pane. */
export type PieceId =
  | 'runLine'
  | 'canvas'
  | 'inShort'
  | 'builtHow'
  | 'setForYou'
  | 'keysNotChecked'
  | 'deployLines'
  | 'n8nNotes'
  | 'settings'
  | 'wayOut'
  | 'cancelledWaiting'
  | 'riskNotes'
  | 'approvalSteps'
  | 'sandboxRefused'
  | 'checksBeforeDeploy'
  | 'simulation'
  | 'refinement'

export type DraftTabId = 'steps' | 'overview' | 'safety' | 'checks'

export interface DraftTab {
  readonly id: DraftTabId
  readonly label: string
  readonly sections: readonly PieceId[]
}

/** The pane's tabs, in order (ADR 0081, point 7). */
export const DRAFT_TABS: readonly DraftTab[] = [
  { id: 'steps', label: 'Steps', sections: ['runLine', 'canvas'] },
  { id: 'overview', label: 'Overview', sections: ['inShort', 'builtHow', 'setForYou', 'keysNotChecked', 'deployLines', 'n8nNotes', 'settings', 'wayOut', 'cancelledWaiting'] },
  { id: 'safety', label: 'Safety check', sections: ['riskNotes', 'approvalSteps', 'sandboxRefused', 'checksBeforeDeploy'] },
  { id: 'checks', label: 'Checks', sections: ['simulation', 'refinement'] },
]

/** The pieces in the order the whole card in a page outside the chat shows them. */
export const CARD_ORDER: readonly PieceId[] = [
  'runLine',
  'inShort',
  'simulation',
  'sandboxRefused',
  'refinement',
  'builtHow',
  'setForYou',
  'keysNotChecked',
  'approvalSteps',
  'riskNotes',
  'wayOut',
  'cancelledWaiting',
  'deployLines',
  'n8nNotes',
  'settings',
  'checksBeforeDeploy',
]

const refinementOffered = (view: Pick<DraftedWorkflowView, 'refinement'>): boolean => view.refinement?.state === 'offered' && view.refinement.can_start

type AskingView = Pick<DraftedWorkflowView, 'simulation' | 'refinement' | 'state' | 'in_n8n' | 'question'>

/**
 * The tab that holds what the draft asks of the person now, or null when it asks nothing: Checks when practice failed or gave no
 * answer, or a refinement is offered, then Overview for a question the draft asks.
 */
export function askingTab(view: AskingView): DraftTabId | null {
  if (checkOf(view.simulation)?.stops === true || refinementOffered(view)) return 'checks'
  if (view.state === 'draft' && view.in_n8n === null && view.question !== null) return 'overview'
  return null
}

/** The tab the pane opens on: the one that asks the person something, otherwise Steps. */
export function openingTab(view: AskingView): DraftTabId {
  return askingTab(view) ?? 'steps'
}

/** The tab the pane showed, chosen by the person or opened by the pane, and the revision it showed it on. */
export interface TabShown {
  readonly revision: number
  readonly tab: DraftTabId
}

/**
 * The tab the pane shows. It keeps the tab it showed while that revision is shown, and after it too, unless a newer revision asks
 * the person something. Then it shows the tab that asks, as an answer makes a new revision whose next question would otherwise sit
 * in a tab nobody has open.
 */
export function shownTab(view: AskingView & Pick<DraftedWorkflowView, 'revision'>, before: TabShown | null): DraftTabId {
  if (before?.revision === view.revision) return before.tab
  return askingTab(view) ?? before?.tab ?? 'steps'
}

/** The tabs whose content waits for the person: a failed check, a question or a number to fix. */
export function tabsNeedingYou(view: DraftedWorkflowView, edits: AskEdits['edits']): ReadonlySet<DraftTabId> {
  const needing = new Set<DraftTabId>()
  if (checkOf(view.simulation)?.stops === true || refinementOffered(view)) needing.add('checks')
  const open = view.state === 'draft' && view.in_n8n === null
  if (open && failingChecks(checksShown(view)).length > 0) needing.add('safety')
  if (open && (view.question !== null || unfixedOf(view, edits))) needing.add('overview')
  return needing
}
