import { Link } from 'react-router'
import type { DeployApprovalView } from '../../api/types'
import { CardFold } from '../../ui/Card'
import { changeLink } from '../workflows/sandboxChange'
import styles from './Drafted.module.css'

const OPEN_THAT_APPROVAL = 'Open that approval'

/**
 * What differs from the version in use, and the last version an Approver approved, with its own page (ADR 0074, build step 2). Every
 * line is platform-api's. A request from before the platform kept that version has none, so it draws as it did.
 */
export function Compared({ compared }: { compared: NonNullable<DeployApprovalView['compared']> }) {
  const { in_use: inUse, changes, last_approved: lastApproved, last_approval_id: approvalId } = compared
  return (
    <div className={styles['box']} data-compared>
      <CardFold summary={`What differs from version ${inUse}`}>
        <div className={styles['more']}>
          <p className={styles['note']}>Version {inUse} was in use when this was sent.</p>
          <ul className={styles['bullets']} aria-label={`What differs from version ${inUse}`}>
            {changes.map((line, at) => (
              <li key={at}>{line}</li>
            ))}
          </ul>
          <p className={styles['said']}>
            {lastApproved} {approvalId === null ? null : <Link to={changeLink(approvalId)}>{OPEN_THAT_APPROVAL}</Link>}
          </p>
        </div>
      </CardFold>
    </div>
  )
}
