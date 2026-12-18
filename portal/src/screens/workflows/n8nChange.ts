import type { UseCaseN8nView, UseCaseView, VersionView } from '../../api/types'
import { publishedWhen } from './times'

export const UNDO = 'Undo'
export const SAVE_AGAIN = 'Save the schedule again'
export const UNKNOWN_PUBLISHER = 'someone we don’t know'
export const DELETED_IN_N8N = 'Deleted in n8n. It won’t run again. Its runs and versions are kept.'

export const needsFixBanner = (findings: readonly string[]): string => `Needs a fix: ${findings.length > 0 ? findings.join(' ') : 'it can’t run as the platform expects.'}`

/** The state pill's words on the workflow page and its row, whenever the version in use can't run or it could not move to n8n. */
export const needsFix = (useCase: Pick<UseCaseView, 'grade'> & Partial<Pick<UseCaseView, 'move_refused'>>): boolean =>
  Boolean(useCase.move_refused) || (useCase.grade !== undefined && useCase.grade !== null && useCase.grade !== 'can_run')

export const backToVersionToast = (version: number, saved: number): string => `Back to version ${version}, saved as version ${saved}.`

/** Said once Roll back opened a change, since the version needs two Approvers first (ADR 0070). */
export const goingBackToast = (version: number): string => `Checking version ${version}. Nothing is live yet. Deploy it to live from the top of this page.`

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
      return 'Put “Ask an Approver” back'
    case 'moved_to_n8n':
      return 'Moved to its own n8n workflow'
    case 'changed':
      return ['Changed through a sandbox copy.', ...(version.changes ?? [])].join(' ')
    case 'repository_renamed':
      return ['Reads the new name of a repository that moved on GitHub.', ...(version.changes ?? [])].join(' ')
    case 'fixed':
      return ['Fixed after a stopped run.', ...(version.changes ?? [])].join(' ')
    default:
      return null
  }
}

export const NOT_OWN = 'This workflow has no n8n workflow of its own yet.'
export const NOT_LOADED = 'The workflow in n8n could not be loaded.'

/** The sketch's "Version 4, published by Alice, just now". A draft is saved, not published. */
export function inUseLine(view: Pick<UseCaseN8nView, 'version' | 'published_by' | 'published_by_name' | 'published_at'>, draft: boolean, now: Date): string {
  const who = view.published_by === null ? UNKNOWN_PUBLISHER : (view.published_by_name ?? view.published_by)
  return `Version ${String(view.version)}, ${draft ? 'saved as a draft' : 'published'} by ${who}, ${publishedWhen(view.published_at, now)}`
}
