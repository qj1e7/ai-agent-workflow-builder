import { useLocation } from 'react-router'

/** The rail pages a link can open another page from. The page it opens leads back to that one, and the rail marks it current. */
export type FromPage = 'workflows' | 'activity' | 'approvals'

const FROM_PAGES: readonly FromPage[] = ['workflows', 'activity', 'approvals']

/** Passed as a link's state when it leaves one of the rail's pages. */
export const fromPage = (page: FromPage) => ({ fromList: true, from: page }) as const

export const FROM_LIST = fromPage('workflows')

export function openedFromList(state: unknown): boolean {
  return typeof state === 'object' && state !== null && 'fromList' in state
}

/** The rail page a link left, or null when the page was opened some other way. */
export function openedFrom(state: unknown): FromPage | null {
  if (typeof state !== 'object' || state === null || !('from' in state)) return null
  return FROM_PAGES.find((page) => page === state.from) ?? null
}

export const useOpenedFrom = (): FromPage | null => openedFrom(useLocation().state)
