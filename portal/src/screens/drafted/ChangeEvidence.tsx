import type { ChangeEvidenceView } from '../../api/types'
import { SimulationResult } from './SimulationResult'
import styles from './Drafted.module.css'

export const WHAT_CHANGED = 'What changed'
export const WHAT_THE_PLATFORM_CHECKED = 'What the platform checked'
export const TWO_APPROVERS = 'Two Approvers, one after the other, who are not part of this workflow.'
export const keepsRunning = (version: number): string => `Version ${version} keeps running until an Approver says yes.`
export const approvalOfAChange = (madeBy: string): string => `Approval of a change, from ${madeBy}’s sandbox copy`

const noTryAgain = { pending: false, press: () => undefined }

/**
 * What an Approver reads first on a change to a live workflow (ADR 0058, decision 5): what differs from the live version in plain
 * words, then what the platform checked and the scenarios it ran on practice systems. All of it is the platform's own words.
 */
export function ChangeEvidence({ change }: { change: ChangeEvidenceView }) {
  return (
    <>
      <section className={styles['more']} aria-label={WHAT_CHANGED} data-change-evidence>
        <h2 className={styles['kind']}>{WHAT_CHANGED}</h2>
        {change.changes.length > 0 ? (
          <ul className={styles['rows']}>
            {change.changes.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        ) : null}
        <p className={styles['note']}>{keepsRunning(change.base_version)}</p>
        {change.approvers === 2 ? <p className={styles['said']}>{TWO_APPROVERS}</p> : null}
      </section>
      <section className={styles['more']} aria-label={WHAT_THE_PLATFORM_CHECKED}>
        <h2 className={styles['kind']}>{WHAT_THE_PLATFORM_CHECKED}</h2>
        <ul className={styles['rows']}>
          {change.checks.map((check) => (
            <li key={check.check}>
              <b>{check.passed ? 'Passed' : check.check === 'safety_check' ? 'Flagged' : 'Did not pass'}</b> <span>{check.words}</span>
            </li>
          ))}
        </ul>
        <SimulationResult simulation={{ ...change.simulation, can_try_again: false }} tryAgain={noTryAgain} onWorkflowPage closing="none" />
      </section>
    </>
  )
}
