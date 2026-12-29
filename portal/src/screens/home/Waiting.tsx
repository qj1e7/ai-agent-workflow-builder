import { useEffect, useState } from 'react'
import { recordFeedback } from './plannerTiming'
import styles from './Planner.module.css'

const WAITING_MS = 2000
export const STILL_WORKING_MS = 8000
export const STILL_WORKING = 'Still waiting for a reply. You can use other pages in this app and return to Home without resending.'

/** What a pending answer says on screen, if anything, and what a screen reader hears. At first the dots say it, as in the sketch. */
export function waitingWords(elapsedMs: number): { readonly shown: string | null; readonly read: string } {
  const shown = elapsedMs >= STILL_WORKING_MS ? STILL_WORKING : elapsedMs >= WAITING_MS ? 'Waiting for a reply…' : null
  return { shown, read: shown ?? 'Working on it' }
}

/** What the Planner says while an answer is pending. No step is named, because none is known. The words are static, so reduced motion needs nothing. */
export function Waiting({ since = null }: { since?: number | null }) {
  const [elapsedMs, setElapsedMs] = useState<number | null>(null)
  useEffect(() => {
    recordFeedback(since)
    const waited = since === null ? 0 : Math.max(0, Date.now() - since)
    const timers = [waited, ...[WAITING_MS, STILL_WORKING_MS].filter(time => time > waited)]
      .map(time => setTimeout(() => setElapsedMs(time), time - waited))
    return () => timers.forEach(timer => clearTimeout(timer))
  }, [since])
  // The status region mounts empty and gets its words after, so screen readers announce them.
  const words = elapsedMs === null ? null : waitingWords(elapsedMs)
  return (
    <p className={styles['waiting']} role="status">
      {words === null ? '' : words.shown ?? <span className="visually-hidden">{words.read}</span>}
    </p>
  )
}
