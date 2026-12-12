import { useSearchParams } from 'react-router'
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
import { HOW_IT_WORKS_OPERATORS_ONLY, modelNeedsYou, needsYou, settingsTabsFor, tabFrom, type SettingsTab } from './settings'
import styles from './Settings.module.css'

function useNeedsAttention(): Record<SettingsTab, boolean> {
  const me = useMe().data
  const model = useModelSettings().data
  const confirmations = useConfirmations().data
  const systems = useSystems().data
  return {
    systems: systemsNeedYou(systems?.added),
    defaults: false,
    approval: false,
    model: modelNeedsYou(model, me),
    people: needsYou(confirmations, 'approver'),
    how: false,
  }
}

export function SettingsTabs({ now = new Date() }: { now?: Date }) {
  const [params, setParams] = useSearchParams()
  const me = useMe().data
  const operator = isOperator(me)
  const approvalReady = useApprovalSwitchReady()
  const tab = tabFrom(params.get('tab'), operator, approvalReady)
  const attention = useNeedsAttention()
  // A link to a tab the person can't use says so, and never lands on another one without a word (walk, 12 Dec 2026).
  const turnedAway = me !== undefined && !operator && params.get('tab') === 'how'
  return (
    <>
      <div className={styles['tabs']} role="group" aria-label="Settings sections">
        {settingsTabsFor(operator, approvalReady).map(({ id, label }) => (
          <button key={id} type="button" aria-pressed={tab === id} onClick={() => setParams(id === 'systems' ? {} : { tab: id }, { replace: true })}>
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
      {tab === 'systems' ? <SystemsTab now={now} /> : tab === 'defaults' ? <TeamDefaultsTab /> : tab === 'approval' ? <ApprovalTab /> : tab === 'model' ? <ModelTab now={now} /> : tab === 'how' ? <HowItWorksTab now={now} /> : <PeopleTab me={me} />}
    </>
  )
}

export default SettingsTabs
