import { useEffect } from 'react'
import { Link, useSearchParams } from 'react-router'
import { isOperator } from '../../api/me'
import { useMe, useModelSettings } from '../../api/queries'
import { useSystems } from '../../api/capabilityQueries'
import { useApprovalSwitchReady, useConfirmations } from '../../api/settingsQueries'
import { HowItWorksTab } from '../agents/HowItWorksTab'
import { ApprovalTab } from './ApprovalTab'
import { ModelTab } from './ModelTab'
import { PeopleTab } from './PeopleTab'
import { systemsNeedYou } from './systems'
import { SystemsTab } from './SystemsTab'
import { TeamDefaultsTab } from './TeamDefaultsTab'
import { HOW_IT_WORKS_OPERATORS_ONLY, modelNeedsYou, needsYou, PEOPLE_TAB_KINDS, sectionFrom, settingsTabsFor, tabFrom, type SettingsTab } from './settings'
import styles from './Settings.module.css'

function useNeedsAttention(): Record<Exclude<SettingsTab, 'how'>, boolean> {
  const me = useMe().data
  const model = useModelSettings().data
  const confirmations = useConfirmations().data
  const systems = useSystems().data
  return {
    connections: systemsNeedYou(systems?.added),
    people: needsYou(confirmations, PEOPLE_TAB_KINDS),
    advanced: modelNeedsYou(model, me),
  }
}

export function SettingsTabs({ now = new Date() }: { now?: Date }) {
  const [params, setParams] = useSearchParams()
  const me = useMe().data
  const operator = isOperator(me)
  const approvalReady = useApprovalSwitchReady()
  const tab = tabFrom(params.get('tab'), operator)
  const section = sectionFrom(params.get('tab'))
  const attention = useNeedsAttention()
  // An old address names a section, such as Approval or AI model, and the page lands on it.
  useEffect(() => {
    if (section) document.getElementById(`settings-${section}`)?.scrollIntoView?.({ block: 'start' })
  }, [section])
  // A link to a tab the person can't use says so, and never lands on another one without a word (walk, 12 Dec 2026).
  const turnedAway = me !== undefined && !operator && params.get('tab') === 'how'
  return (
    <>
      <div className={styles['tabs']} role="group" aria-label="Settings sections">
        {settingsTabsFor().map(({ id, label }) => (
          <button
            key={id}
            type="button"
            aria-pressed={tab === id || (tab === 'how' && id === 'advanced')}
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
          {HOW_IT_WORKS_OPERATORS_ONLY}
        </p>
      ) : null}
      {tab === 'connections' ? (
        <SystemsTab now={now} />
      ) : tab === 'people' ? (
        <div className={styles['section']}>
          <div id="settings-people">
            <PeopleTab me={me} />
          </div>
          {approvalReady ? (
            <div id="settings-approval">
              <ApprovalTab myId={me?.id} />
            </div>
          ) : null}
        </div>
      ) : tab === 'advanced' ? (
        <div className={styles['section']}>
          <div id="settings-model">
            <ModelTab now={now} />
          </div>
          <div id="settings-defaults">
            <TeamDefaultsTab />
          </div>
          {operator ? (
            <p className={styles['sectionLink']}>
              <Link to="/settings?tab=how">How it works</Link>: the agents and tools workflows are built from.
            </p>
          ) : null}
        </div>
      ) : (
        <HowItWorksTab now={now} />
      )}
    </>
  )
}

export default SettingsTabs
