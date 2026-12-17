import { useMemo, useSyncExternalStore } from 'react'

/** How far one person got. Kept by step, not by number, so a step added or removed later never shifts what they did. */
export interface TourProgress {
  readonly open: boolean
  readonly passed: Readonly<Record<string, 'done' | 'skipped'>>
}

export const FRESH: TourProgress = { open: false, passed: {} }

/** What the device kept. Anything it can't read starts the tour afresh. */
export function parseTour(raw: string | null): TourProgress {
  try {
    const kept: unknown = JSON.parse(raw ?? 'null')
    if (typeof kept !== 'object' || kept === null || !('open' in kept) || !('passed' in kept)) return FRESH
    const { open, passed } = kept
    if (typeof open !== 'boolean' || typeof passed !== 'object' || passed === null) return FRESH
    const entries = Object.entries(passed)
    return entries.every(([, how]) => how === 'done' || how === 'skipped') ? { open, passed: Object.fromEntries(entries) } : FRESH
  } catch {
    return FRESH
  }
}

/** One record for each person who uses this device, on the device only. */
const keyOf = (personId: string) => `portal.tour.${personId}`

/** What this tab couldn't write, as when storage is blocked. The tour still works until the tab closes. */
const unwritten = new Map<string, string>()
const listeners = new Set<() => void>()

function recordOf(personId: string): string | null {
  const key = keyOf(personId)
  const mine = unwritten.get(key)
  if (mine !== undefined) return mine
  try {
    return window.localStorage.getItem(key)
  } catch {
    return null
  }
}

/** Changes what the device holds now, not what this tab last saw, so two tabs never take back each other's steps. */
export function changeTour(personId: string, change: (now: TourProgress) => TourProgress): void {
  const key = keyOf(personId)
  const next = JSON.stringify(change(parseTour(recordOf(personId))))
  try {
    window.localStorage.setItem(key, next)
    unwritten.delete(key)
  } catch {
    unwritten.set(key, next)
  }
  for (const listener of listeners) listener()
}

/** The browser sends `storage` to every tab but the one that wrote. */
function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  window.addEventListener('storage', listener)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', listener)
  }
}

export function useKeptTour(personId: string | null): TourProgress {
  const record = useSyncExternalStore(
    subscribe,
    () => (personId === null ? null : recordOf(personId)),
    () => null,
  )
  return useMemo(() => parseTour(record), [record])
}
