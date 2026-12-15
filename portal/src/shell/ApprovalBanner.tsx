import type { ReactNode } from 'react'
import { useActAs } from '../api/context'
import { rolesLabel } from '../api/labels'
import { canChangeSettings } from '../api/me'
import { ME_REFRESH_MS, useMe } from '../api/queries'
import { useApprovalControlReady } from '../api/settingsQueries'
import type { ApprovalChange } from '../api/types'
import { runWhen } from '../screens/workflows/times'
import { IconAlert, IconInfo } from '../ui/icons'
import { Link } from '../ui/Link'
import { useNavigate } from 'react-router'
import styles from './ApprovalBanner.module.css'

/** Who asked to turn approval off, who confirmed it and when, while it is off and the control is built. The registry is asked only while approval is off. */
function useApprovalOff(): ApprovalChange | null {
  const off = useMe(true, ME_REFRESH_MS).data?.approval_off ?? null
  const ready = useApprovalControlReady({ enabled: off !== null })
  return ready ? off : null
}

/** Who turned approval off: the Admin who asked and the second Admin who confirmed (ADR 0069, section 4). */
export function turnedOffWords(off: Pick<ApprovalChange, 'by_name' | 'confirmed_by_name'>, when: string): string {
  if (off.confirmed_by_name) return `${off.by_name} turned it off ${when}, and ${off.confirmed_by_name} confirmed it.`
  return `${off.by_name} turned it off ${when}.`
}

/**
 * A quiet line across the top while approval is off. Ask by risk has none, as whatever could change something still waits (ADR 0070). It reads `me`, which says who turned it off and when, and asks the registry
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
 * While an Admin acts as someone, a line on every screen says so, above the approval line. Back to me ends it and goes Home, as
 * the person menu does.
 */
export function ActingBanner() {
  const me = useMe(true, ME_REFRESH_MS).data
  const act = useActAs()
  const navigate = useNavigate()
  if (!me?.real_person) return null
  return (
    <p className={styles['banner']} role="status" data-acting="">
      <IconInfo size={15} />
      <span>
        <b>Acting as {me.display}, {rolesLabel(me.roles) || 'No role'}.</b> What you do is recorded as {me.display}, with your name beside it.
      </span>
      <button
        type="button"
        className={styles['go']}
        onClick={() => {
          act.choose(null)
          void navigate('/')
        }}
      >
        Back to me
      </button>
    </p>
  )
}

/**
 * The column beside the rail: the banner above the page, outside `main`, so a page's one primary button is still counted in `main`
 * alone. While the banner is hidden the column draws no box, so every page lays out as it did before the banner.
 */
export function ApprovalColumn({ now, children }: { now: Date; children: ReactNode }) {
  const acting = useMe(true, ME_REFRESH_MS).data?.real_person != null
  const shown = useApprovalOff() !== null || acting
  return (
    <div className={shown ? styles['column'] : styles['bare']}>
      <ActingBanner />
      <ApprovalBanner now={now} />
      {children}
    </div>
  )
}
