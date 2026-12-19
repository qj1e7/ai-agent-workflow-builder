import { useEffect } from 'react'
import { Navigate, useSearchParams } from 'react-router'
import { canChangeSettings, isOperator } from '../../api/me'
import { useMe, useModelSettings } from '../../api/queries'
import { useSystems } from '../../api/capabilityQueries'
import { useApprovalControlReady, useConfirmations } from '../../api/settingsQueries'
import { whatItCanDoPath } from '../agents/agents'
import { AiUsageSection } from './AiUsageSection'
import { ApprovalTab } from './ApprovalTab'
import { ModelTab } from './ModelTab'
import { PeopleTab } from './PeopleTab'
import { systemsNeedYou } from './systems'
import { SystemsTab } from './SystemsTab'
import { TeamDefaultsTab } from './TeamDefaultsTab'
import { APPROVAL_NOT_READY_WORDS, APPROVAL_TAB_KINDS, modelNeedsYou, needsYou, PEOPLE_TAB_KINDS, sectionFrom, settingsTabsFor, tabFrom, WHAT_IT_CAN_DO_OPERATORS_ONLY, type SettingsTab } from './settings'
import styles from './Settings.module.css'

function useNeedsAttention(): Record<SettingsTab, boolean> {
  const me = useMe().data
  const model = useModelSettings().data
  const confirmations = useConfirmations().data
  const systems = useSystems().data
  return {
    connections: systemsNeedYou(systems?.added),
    people: needsYou(confirmations, PEOPLE_TAB_KINDS),
    approval: needsYou(confirmations, APPROVAL_TAB_KINDS),
    advanced: modelNeedsYou(model, me),
  }
}

export function SettingsTabs({ now = new Date() }: { now?: Date }) {
  const [params, setParams] = useSearchParams()
  const me = useMe().data
  const operator = isOperator(me)
  const approvalReady = useApprovalControlReady()
  const tab = tabFrom(params.get('tab'))
  const section = sectionFrom(params.get('tab'))
  const attention = useNeedsAttention()
  // An old address names a section, such as Approval or AI model, and the page lands on it.
  useEffect(() => {
    if (section) document.getElementById(`settings-${section}`)?.scrollIntoView?.({ block: 'start' })
  }, [section])
  // The old How it works address is What it can do now, with its view. A link an Operator can't use says so, and never lands on another page without a word (walk, 12 Dec 2026).
  const oldHow = params.get('tab') === 'how'
  const turnedAway = me !== undefined && !operator && oldHow
  if (oldHow && operator) return <Navigate to={whatItCanDoPath({ show: params.get('show'), agent: params.get('agent') })} replace />
  return (
    <>
      <div className={styles['tabs']} role="group" aria-label="Settings sections">
        {settingsTabsFor().map(({ id, label }) => (
          <button
            key={id}
            type="button"
            aria-pressed={tab === id}
            onClick={() => setParams(id === 'connections' ? {} : { tab: id }, { replace: true })}
          >
            {label}
            {attention[id] ? (
              <>
                <span className={styles['dot']} aria-hidden="true" />
                <span className="visually-hidden"> (needs you)</span>
              </>
            ) : null}
          </button>
        ))}
      </div>
      {turnedAway ? (
        <p className="muted" role="status">
          {WHAT_IT_CAN_DO_OPERATORS_ONLY}
        </p>
      ) : null}
      {tab === 'connections' ? (
        <SystemsTab now={now} />
      ) : tab === 'people' ? (
        <div className={styles['section']}>
          <div id="settings-people">
            <PeopleTab me={me} />
          </div>
        </div>
      ) : tab === 'approval' ? (
        <div className={styles['section']}>
          {approvalReady ? (
            <div id="settings-approval">
              <ApprovalTab myId={me?.id} now={now} />
            </div>
          ) : (
            <p className="muted">{APPROVAL_NOT_READY_WORDS}</p>
          )}
        </div>
      ) : (
        <div className={styles['section']}>
          <div id="settings-model">
            <ModelTab now={now} />
          </div>
          {canChangeSettings(me) ? <AiUsageSection /> : null}
          <div id="settings-defaults">
            <TeamDefaultsTab />
          </div>
        </div>
      )}
    </>
  )
}

export default SettingsTabs
