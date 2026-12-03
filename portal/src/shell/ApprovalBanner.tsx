import type { ReactNode } from 'react'
import { isApprover } from '../api/me'
import { useMe } from '../api/queries'
import { useApprovalSwitchReady } from '../api/settingsQueries'
import { runWhen } from '../screens/workflows/times'
import { IconAlert } from '../ui/icons'
import { Link } from '../ui/Link'
import styles from './ApprovalBanner.module.css'

/**
 * A quiet line across the top while approval is off. It reads `me`, which says who turned it off and when, and asks the registry
 * only while it would show, so a page makes no extra request while approval is on.
 */
export function ApprovalBanner({ now }: { now: Date }) {
  const me = useMe().data
  const off = me?.approval_off ?? null
  const ready = useApprovalSwitchReady({ enabled: off !== null })
  if (!off || !ready) return null
  const when = runWhen(off.at, now).replace(/^Today/, 'today')
  return (
    <p className={styles['banner']} role="status">
      <IconAlert size={15} />
      <span>
        <b>Approval is off.</b> Workflows go live without an Approver. {off.by_name} turned it off {when}.
      </span>
      {isApprover(me) ? (
        <Link className={styles['go']} to="/settings?tab=approval">
          Change it in Settings
        </Link>
      ) : null}
    </p>
  )
}

/** The column beside the rail: the banner above the page, outside `main`, so a page's one primary button is still counted in `main` alone. */
export function ApprovalColumn({ now, children }: { now: Date; children: ReactNode }) {
  return (
    <div className={styles['column']}>
      <ApprovalBanner now={now} />
      {children}
    </div>
  )
}
