import { useId } from 'react'
import { RetryButton } from '../home/HomeItem'
import { liveCheckLead, type LiveCheckStop as Stop } from './runModel'
import styles from './panels.module.css'

export const NOTHING_CHANGED = 'Nothing was read or changed.'
export const START_AGAIN = 'Start again'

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
      {retryable && operator ? (
        <div className={styles['buttons']}>
          <RetryButton runId={runId} label={START_AGAIN} primary={startAgainLeads(stop)} describedBy={lead} />
        </div>
      ) : null}
    </div>
  )
}
