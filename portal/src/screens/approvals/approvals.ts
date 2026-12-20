import type { DraftedItemView, WaitingItem } from '../../api/types'
import { draftedRowPath, draftedRowWords } from '../drafted/drafted'
import { waitingWords } from '../home/home'

export interface AskedRow {
  readonly key: string
  readonly name: string
  readonly sub: string
  readonly to: string
}

/** A run of the person's own that waits for another Approver's yes, in the words Home gives it. */
export function waitingRow(item: WaitingItem, now: Date): AskedRow {
  const { name, sub, to } = waitingWords(item, now)
  return { key: `run:${item.run_id}`, name, sub, to }
}

/** The person's own drafts sent for approval and still waiting. A draft whose approval they may decide is Waiting for you instead. */
export const draftsAskedFor = (drafted: readonly DraftedItemView[]): readonly DraftedItemView[] =>
  drafted.filter((item) => item.state === 'waiting' && !item.approval_to_decide)

export function draftRow(item: DraftedItemView, now: Date): AskedRow {
  const { name, sub } = draftedRowWords(item, now)
  return { key: `draft:${item.drafted_id}`, name, sub, to: draftedRowPath(item) }
}

/** What You asked holds: the runs first, in Home's order, then the drafts. */
export const askedRows = (waiting: readonly WaitingItem[], drafted: readonly DraftedItemView[], now: Date): readonly AskedRow[] => [
  ...waiting.map((item) => waitingRow(item, now)),
  ...draftsAskedFor(drafted).map((item) => draftRow(item, now)),
]
