import type { N8nBlockView, UseCaseN8nView, UseCaseView, VersionView } from '../../api/types'
import { publishedWhen } from './times'

export const ADD_THE_YES_BACK = 'Add the approval step back'
export const UNDO = 'Undo'
export const SAVE_AGAIN = 'Save the schedule again'
export const UNKNOWN_PUBLISHER = 'someone we don’t know'
export const DELETED_IN_N8N = 'Deleted in n8n. It won’t run again. Its runs and versions are kept.'

/** What a refused write is called: the ticket when the write block is Create ticket, else its own name. */
export function writeWords(blocks: readonly Pick<N8nBlockView, 'kind' | 'name'>[] | undefined): string {
  const write = blocks?.find((block) => block.kind === 'write')
  if (!write) return 'the write'
  if (/^create tickets?$/i.test(write.name.trim())) return /tickets$/i.test(write.name.trim()) ? 'the tickets' : 'the ticket'
  return `“${write.name}”`
}

/** The workflow page's banner for a version whose writes are refused, as the sketch says it. */
export const refusedBanner = (blocks: readonly Pick<N8nBlockView, 'kind' | 'name'>[] | undefined): string => `Writes refused: there’s no approval step before ${writeWords(blocks)}.`

export const needsFixBanner = (findings: readonly string[]): string => `Needs a fix: ${findings.length > 0 ? findings.join(' ') : 'it can’t run as the platform expects.'}`

/** The state pill's words on the workflow page and its row, whenever the version in use is not safe or it could not move to n8n. */
export const needsFix = (useCase: Pick<UseCaseView, 'grade'> & Partial<Pick<UseCaseView, 'move_refused'>>): boolean =>
  Boolean(useCase.move_refused) || (useCase.grade !== undefined && useCase.grade !== null && useCase.grade !== 'safe')

export const backToVersionToast = (version: number, saved: number): string => `Back to version ${version}, saved as version ${saved}.`
export const yesBackToast = (saved: number): string => `Version ${saved} has the approval step back.`

/** What a version made in n8n, by a roll back, or by a fix or a change an Approver approved says it was, or null for a version the schedule changes made. */
export function madeWords(version: Pick<VersionView, 'made' | 'changes' | 'rolled_back_to'>): string | null {
  switch (version.made) {
    case 'published_in_n8n':
      return ['Changed in n8n.', ...(version.changes ?? [])].join(' ')
    case 'settings_changed_in_n8n':
      return [...(version.changes ?? []), 'Saved in n8n, with nothing published.'].join(' ')
    case 'rolled_back':
      return version.rolled_back_to === null || version.rolled_back_to === undefined ? 'Rolled back' : `Rolled back to version ${version.rolled_back_to}`
    case 'yes_put_back':
      return 'Put “Ask for approval” back'
    case 'moved_to_n8n':
      return 'Moved to its own n8n workflow'
    case 'changed':
      return ['Changed through the sandbox.', ...(version.changes ?? [])].join(' ')
    case 'fixed':
      return ['Fixed after a stopped run.', ...(version.changes ?? [])].join(' ')
    default:
      return null
  }
}

/**
 * The sketch's line beside the version says "Only our blocks are on". n8n's IF, Merge, schedule and data blocks are on too, so the
 * line names them, in the words the sketch's build panel uses for them (principle 5).
 */
export const SAFE_BLOCKS = 'Only our blocks and n8n’s safe ones are on, so every write waits for approval.'
export const NOT_OWN = 'This workflow has no n8n workflow of its own yet.'
export const NOT_LOADED = 'The workflow in n8n could not be loaded.'

/** The sketch's "Version 4, published by Alice, just now". A draft is saved, not published. */
export function inUseLine(view: Pick<UseCaseN8nView, 'version' | 'published_by' | 'published_by_name' | 'published_at'>, draft: boolean, now: Date): string {
  const who = view.published_by === null ? UNKNOWN_PUBLISHER : (view.published_by_name ?? view.published_by)
  return `Version ${String(view.version)}, ${draft ? 'saved as a draft' : 'published'} by ${who}, ${publishedWhen(view.published_at, now)}`
}
