import type { ChangeEvidenceView } from '../../api/types'
import styles from './Drafted.module.css'

/** What Fix it for me set in the change, one line for each block: help for the reader, never the check (I27). */
export const FIX_IT_SET = 'What Fix it for me set'
export const WHAT_THE_PLATFORM_CHECKED = 'What the platform checked'
export const keepsRunning = (version: number): string => `Version ${version} keeps running until an Approver says yes.`

/**
 * What the platform checked. The practice run sits above the buttons and says itself in every state, in the words and with the tick
 * the deploy approval page has (walk 12 Dec), so the all-passed check is never said beside it.
 */
export function ChangeChecks({ change }: { change: ChangeEvidenceView }) {
  const shown = change.checks.filter((check) => check.check !== 'every_scenario_passed')
  return (
    <section className={styles['more']} aria-label={WHAT_THE_PLATFORM_CHECKED}>
      <h2 className={styles['section']}>{WHAT_THE_PLATFORM_CHECKED}</h2>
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
