import { useId, type ReactNode } from 'react'
import type { LiveCheckView } from '../../api/types'
import { OpenInN8nButton, RetryButton } from '../home/HomeItem'
import { liveCheckWho, opensInN8n, START_AGAIN } from '../liveCheckWords'
import { OPEN_IN_N8N } from './RunMore'
import type { LiveCheckStop as Stop } from './runModel'
import styles from './panels.module.css'

export const NOTHING_CHANGED = 'Nothing was read or changed.'
export { START_AGAIN }

/** Start again leads the page for a refused key and no answer, and is quiet where a field is missing. */
export const startAgainLeads = (stop: Stop): boolean => stop.result !== 'doesnt_fit'

/** The check that says who can fix a write that no longer fits, which only a stop for a missing field reads (ADR 0067, point 8). */
const whoCheck = (stop: Stop, check: LiveCheckView | null): LiveCheckView | null => (stop.result === 'doesnt_fit' ? check : null)

/** Whether Open in n8n is this stop's main button: n8n's own block no longer fits, and this person may open the copy. */
export const opensN8nFor = (stop: Stop, check: LiveCheckView | null, mayOpenN8n: boolean): boolean => {
  const found = whoCheck(stop, check)
  return found !== null && opensInN8n(found, mayOpenN8n)
}

/**
 * Under the status box, which says it stopped before anything ran, when the live check stopped the run before any block ran. It says why. Start again is the one button for a refused key and no answer,
 * since starting again is the fix once the key or the system is back. Where a field is missing it is quiet, since someone must change the
 * workflow or Jira first: a line says who can, and for n8n's own block Open in n8n is the main button. There is no Fix it for me: no block
 * failed. A new run is checked again and needs no new approval.
 */
export function LiveCheckStop({ runId, useCaseId, stop, check, mayOpenN8n, retryable, operator, children }: { runId: string; useCaseId: string; stop: Stop; check: LiveCheckView | null; mayOpenN8n: boolean; retryable: boolean; operator: boolean; children?: ReactNode }) {
  const lead = useId()
  const found = whoCheck(stop, check)
  const who = found ? liveCheckWho(found, mayOpenN8n) : null
  const opens = opensN8nFor(stop, check, mayOpenN8n)
  const showRetry = retryable && operator
  return (
    <div className={styles['panel']}>
      <p id={lead}>{stop.words}</p>
      {who ? <p>{who}</p> : null}
      <p>{NOTHING_CHANGED}</p>
      {showRetry || opens ? (
        <div className={styles['buttons']}>
          {opens ? <OpenInN8nButton useCaseId={useCaseId} label={OPEN_IN_N8N} primary={true} describedBy={lead} /> : null}
          {showRetry ? <RetryButton runId={runId} label={START_AGAIN} primary={!opens && startAgainLeads(stop)} describedBy={lead} /> : null}
        </div>
      ) : null}
      {children}
    </div>
  )
}
