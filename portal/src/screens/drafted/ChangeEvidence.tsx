import type { ChangeEvidenceView } from '../../api/types'
import styles from './Drafted.module.css'

export const WHAT_CHANGED = 'What changed'
export const WHAT_THE_PLATFORM_CHECKED = 'What the platform checked'
export const keepsRunning = (version: number): string => `Version ${version} keeps running until an Approver says yes.`
export const deployOfAChange = (madeBy: string): string => `Deploy to live, a change from ${madeBy}’s sandbox copy`

/**
 * What an Approver reads first on a change to a live workflow (ADR 0058, decision 5): what differs from the live version in plain
 * words. The checks and the practice run follow the decision, in the sketch's order. All of it is the platform's own words. The live
 * version keeps running only while the yes is awaited: after it, the page says where the change stands. When Fix it for me made the
 * candidate, a line for each block it changed follows the platform's own lines (I27): help for the reader, never the check.
 */
export function ChangeWhat({ change, waiting }: { change: ChangeEvidenceView; waiting: boolean }) {
  const lines = [...change.changes, ...change.fixed]
  return (
    <section className={styles['more']} aria-label={WHAT_CHANGED} data-change-evidence>
      <h2 className={styles['kind']}>{WHAT_CHANGED}</h2>
      {lines.length > 0 ? (
        <ul className={styles['rows']}>
          {lines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      ) : null}
      {waiting ? <p className={styles['note']}>{keepsRunning(change.base_version)}</p> : null}
    </section>
  )
}

/**
 * What the platform checked. The practice run sits above the buttons and says itself in every state, in the words and with the tick
 * the deploy approval page has (walk 12 Dec), so the all-passed check is never said beside it.
 */
export function ChangeChecks({ change }: { change: ChangeEvidenceView }) {
  const shown = change.checks.filter((check) => check.check !== 'every_scenario_passed')
  return (
    <section className={styles['more']} aria-label={WHAT_THE_PLATFORM_CHECKED}>
      <h2 className={styles['kind']}>{WHAT_THE_PLATFORM_CHECKED}</h2>
      <ul className={styles['rows']}>
        {shown.map((check) => (
          <li key={check.check}>
            <b>{check.passed ? 'Passed' : check.check === 'safety_check' ? 'Flagged' : 'Did not pass'}</b> <span>{check.words}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}
