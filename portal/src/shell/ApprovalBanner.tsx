import type { ReactNode } from 'react'
import { canChangeSettings } from '../api/me'
import { ME_REFRESH_MS, useMe } from '../api/queries'
import { useApprovalSwitchReady } from '../api/settingsQueries'
import type { ApprovalSwitchChange } from '../api/types'
import { runWhen } from '../screens/workflows/times'
import { IconAlert } from '../ui/icons'
import { Link } from '../ui/Link'
import styles from './ApprovalBanner.module.css'

/** Who asked to turn approval off, who confirmed it and when, while it is off and the switch is built. The registry is asked only while approval is off. */
function useApprovalOff(): ApprovalSwitchChange | null {
  const off = useMe(true, ME_REFRESH_MS).data?.approval_off ?? null
  const ready = useApprovalSwitchReady({ enabled: off !== null })
  return ready ? off : null
}

/** Who turned approval off: the Admin who asked and the second Admin who confirmed (ADR 0069, section 4). */
export function turnedOffWords(off: Pick<ApprovalSwitchChange, 'by_name' | 'confirmed_by_name'>, when: string): string {
  if (off.confirmed_by_name) return `${off.by_name} turned it off ${when}, and ${off.confirmed_by_name} confirmed it.`
  return `${off.by_name} turned it off ${when}.`
}

/**
 * A quiet line across the top while approval is off. It reads `me`, which says who turned it off and when, and asks the registry
 * only while it would show, so a page makes no extra request while approval is on.
 */
export function ApprovalBanner({ now }: { now: Date }) {
  const me = useMe(true, ME_REFRESH_MS).data
  const off = useApprovalOff()
  if (!off) return null
  const when = runWhen(off.at, now).replace(/^Today/, 'today')
  return (
    <p className={styles['banner']} role="status">
      <IconAlert size={15} />
      <span>
        <b>Approval is off.</b> Workflows go live without an Approver. {turnedOffWords(off, when)}
      </span>
      {canChangeSettings(me) ? (
        <Link className={styles['go']} to="/settings?tab=approval">
          Change it in Settings
        </Link>
      ) : null}
    </p>
  )
}

/**
 * The column beside the rail: the banner above the page, outside `main`, so a page's one primary button is still counted in `main`
 * alone. While the banner is hidden the column draws no box, so every page lays out as it did before the banner.
 */
export function ApprovalColumn({ now, children }: { now: Date; children: ReactNode }) {
  const shown = useApprovalOff() !== null
  return (
    <div className={shown ? styles['column'] : styles['bare']}>
      <ApprovalBanner now={now} />
      {children}
    </div>
  )
}
