import { useState } from 'react'
import { useApprovalSwitch, useSetApproval } from '../../api/settingsQueries'
import type { ApprovalSwitchIn, ApprovalSwitchView } from '../../api/types'
import { Button } from '../../ui/Button'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { Pill } from '../../ui/Pill'
import { FieldError, History, useFocusOnNextRender, useSettingsWords } from './SettingsParts'
import tab from './ApprovalTab.module.css'
import styles from './Settings.module.css'

export const SWITCH_NAME = 'Approve each deploy to live'
export const SWITCH_ID = 'approval-switch'
export const APPROVAL_WHAT =
  'While it is on, an Approver who didn’t make a workflow checks what it reads, what it changes and what looks risky, then approves it before it goes live. While it is off, a workflow goes live as soon as an Operator deploys it.'
export const ASK_NAME = 'Turn approval off?'
export const ASK_WORDS =
  'Workflows then go live as soon as an Operator deploys them, and nobody else looks first. The log keeps your name, and everyone sees a banner while it is off.'
export const APPROVAL_NOTE = 'Runs don’t wait for anyone, unless a workflow has its own approval step. This switch never turns those steps off.'
/** Said to everyone, the Approver who can change it and the Operator who can't, in the same words. */
export const APPROVER_ONLY_WORDS = 'Only an Approver can change this.'
export const APPROVAL_HISTORY_TITLE = 'Changes to this setting'

export type SwitchEvent = 'press' | 'keep' | 'yes'

/**
 * What a press on the switch, "Keep it on" or "Yes, turn it off" does. Turning off asks first and sends nothing until the yes.
 * Turning on needs no question. The yes counts only while the question is open on a switch that is on.
 */
export function stepSwitch(on: boolean, asking: boolean, event: SwitchEvent): { asking: boolean; send: ApprovalSwitchIn | null } {
  if (event === 'keep') return { asking: false, send: null }
  if (event === 'press') return on ? { asking: true, send: null } : { asking: false, send: { on: true, confirmed: false } }
  return on && asking ? { asking: true, send: { on: false, confirmed: true } } : { asking, send: null }
}

interface PanelProps {
  readonly view: ApprovalSwitchView
  readonly asking: boolean
  readonly busy: boolean
  readonly problem: string | undefined
  readonly onEvent: (event: SwitchEvent) => void
}

export function ApprovalPanel({ view, asking, busy, problem, onEvent }: PanelProps) {
  const canChange = view.you_can_change
  const state = view.on ? 'On' : 'Off'
  return (
    <div className={tab['set']}>
      <div className={tab['row']}>
        <div>
          <h3>{SWITCH_NAME}</h3>
          <p className={styles['small']}>{APPROVAL_WHAT}</p>
          <p className={styles['small']}>{APPROVER_ONLY_WORDS}</p>
        </div>
        {canChange ? (
          <button
            type="button"
            id={SWITCH_ID}
            role="switch"
            aria-checked={view.on}
            aria-label={SWITCH_NAME}
            aria-disabled={busy || undefined}
            className={tab['switch']}
            onClick={() => (busy ? undefined : onEvent('press'))}
          >
            <i aria-hidden="true" />
            {state}
          </button>
        ) : (
          <Pill tone={view.on ? 'on' : 'off'}>{state}</Pill>
        )}
      </div>
      {canChange && view.on && asking ? (
        <div className={tab['ask']}>
          <ConfirmLine
            groupName={ASK_NAME}
            question={
              <>
                <b>{ASK_NAME}</b> {ASK_WORDS}
              </>
            }
            keep="Keep it on"
            yes="Yes, turn it off"
            busy={busy}
            onKeep={() => onEvent('keep')}
            onYes={() => onEvent('yes')}
          />
        </div>
      ) : null}
      <FieldError id="approval-problem" words={problem} />
      <p className={styles['small']}>{APPROVAL_NOTE}</p>
      <History area="approval" title={APPROVAL_HISTORY_TITLE} />
    </div>
  )
}

export function ApprovalTab() {
  const view = useApprovalSwitch()
  const set = useSetApproval()
  const words = useSettingsWords()
  const focusLater = useFocusOnNextRender()
  const [asking, setAsking] = useState(false)
  const [problem, setProblem] = useState<string | undefined>()

  function onEvent(event: SwitchEvent) {
    if (!view.data) return
    const step = stepSwitch(view.data.on, asking, event)
    setAsking(step.asking)
    if (event === 'keep') focusLater(SWITCH_ID)
    if (!step.send) return
    setProblem(undefined)
    set.mutate(step.send, {
      onSuccess: () => {
        setAsking(false)
        focusLater(SWITCH_ID)
      },
      onError: (error) => {
        setAsking(false)
        setProblem(words(error))
        focusLater(SWITCH_ID)
      },
    })
  }

  return (
    <section className={styles['panel']} aria-labelledby="approval-heading">
      <h2 id="approval-heading" className={styles['sectionTitle']}>
        Approval
      </h2>
      {view.isPending ? (
        <p className="muted" role="status">
          Loading
        </p>
      ) : view.isError ? (
        <>
          <p role="status">{words(view.error)}</p>
          <div className={styles['buttons']}>
            <Button onClick={() => void view.refetch()}>Try again</Button>
          </div>
        </>
      ) : (
        <ApprovalPanel view={view.data} asking={asking} busy={set.isPending} problem={problem} onEvent={onEvent} />
      )}
    </section>
  )
}
