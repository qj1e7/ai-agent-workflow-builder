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

/** The tab the pane opens on: Checks when practice failed or gave no answer, or a refinement is offered, otherwise Steps. */
export function openingTab(view: Pick<DraftedWorkflowView, 'simulation' | 'refinement'>): DraftTabId {
  return checkOf(view.simulation)?.stops === true || refinementOffered(view) ? 'checks' : 'steps'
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
