import { useId } from 'react'
import { RetryButton } from '../home/HomeItem'
import type { LiveCheckStop as Stop } from './runModel'
import styles from './panels.module.css'

export const NOTHING_CHANGED = 'Nothing was read or changed.'
export const START_AGAIN = 'Start again'
export const OPERATORS_START_AGAIN = 'An Operator can start it again.'

/** The run's line for a stop by the live check: a field that is missing leads with what ran, and a refused key or no answer says itself (ADR 0067, section 5). */
export function liveCheckLead(stop: Stop): string {
  return stop.result === 'doesnt_fit' ? `Stopped before anything ran. ${stop.words}` : stop.words
}

/** Start again leads the page for a refused key and no answer, and is quiet where a field is missing. */
export const startAgainLeads = (stop: Stop): boolean => stop.result !== 'doesnt_fit'

/**
 * Under the stage when the live check stopped the run before any block ran. Start again is the one button for a refused key and no answer,
 * since starting again is the fix once the key or the system is back, and quiet where a field is missing, since someone must change the
 * workflow or Jira first. There is no Fix it for me: no block failed. A new run is checked again and needs no new approval.
 */
export function LiveCheckStop({ runId, stop, retryable, operator }: { runId: string; stop: Stop; retryable: boolean; operator: boolean }) {
  const lead = useId()
  return (
    <div className={styles['panel']}>
      <p id={lead}>{liveCheckLead(stop)}</p>
      <p>{NOTHING_CHANGED}</p>
      {retryable ? (
        <div className={styles['buttons']}>
          {operator ? <RetryButton runId={runId} label={START_AGAIN} primary={startAgainLeads(stop)} describedBy={lead} /> : <p className={styles['note']}>{OPERATORS_START_AGAIN}</p>}
        </div>
      ) : null}
    </div>
  )
}
