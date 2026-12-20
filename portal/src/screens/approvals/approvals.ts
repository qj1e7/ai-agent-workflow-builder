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

export const DRAFTS_NOT_READ = 'Could not load the drafts you sent for approval.'

/** The read of the person's drafted workflows, as You asked needs it. */
export interface DraftsRead {
  /** Whether they are read at all: only an Operator or an Approver has drafts to list. */
  readonly asked: boolean
  readonly data: readonly DraftedItemView[] | undefined
  readonly failed: boolean
}

export interface AskedSection {
  readonly rows: readonly AskedRow[]
  /** The drafts are still being read, so a draft that waits may be missing. */
  readonly reading: boolean
  /** The drafts couldn't be read, so a draft that waits may be missing. */
  readonly failed: boolean
}

/**
 * You asked, from Home's runs and the drafts read. While the drafts are being read, or their read failed, the section says so, and
 * never that nothing is waiting, since a draft sent for approval may be (principle 7). Drafts read once stay shown after a failed reread.
 */
export function askedSection(waiting: readonly WaitingItem[], drafts: DraftsRead, now: Date): AskedSection {
  const read = drafts.asked ? drafts.data : []
  return {
    rows: askedRows(waiting, read ?? [], now),
    reading: read === undefined && !drafts.failed,
    failed: read === undefined && drafts.failed,
  }
}
