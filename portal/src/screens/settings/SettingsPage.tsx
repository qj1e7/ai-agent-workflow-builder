import { lazy, Suspense } from 'react'
import { canChangeSettings } from '../../api/me'
import { useMe } from '../../api/queries'
import { PageHead } from '../../shell/PageHead'
import { SettingsNote } from './marks'
import { SETTINGS_LEAD, VIEWER_NOTE } from './settings'
import styles from './SettingsPage.module.css'

const SettingsTabs = lazy(() => import('./SettingsTabs'))

export function SettingsPage({ heading, lead, now }: { heading: string; lead: string; now: Date }) {
  const me = useMe().data
  return (
    <div className={styles['page']}>
      <PageHead heading={heading} lead={lead || SETTINGS_LEAD} narrow />
      {me !== undefined && !canChangeSettings(me) ? (
        <SettingsNote role="note">{VIEWER_NOTE}</SettingsNote>
      ) : null}
      <Suspense
        fallback={
          <p className="muted" role="status">
            Loading
          </p>
        }
      >
        <SettingsTabs now={now} />
      </Suspense>
    </div>
  )
}
