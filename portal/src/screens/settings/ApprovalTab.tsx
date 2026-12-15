import { useState } from 'react'
import { useApprovalSwitch, useDecideConfirmation, useSetApproval } from '../../api/settingsQueries'
import type { ApprovalSwitchIn, ApprovalSwitchView } from '../../api/types'
import { Button } from '../../ui/Button'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { Pill } from '../../ui/Pill'
import { whenWords } from './settings'
import { FieldError, History, useFocusOnNextRender, useSettingsWords } from './SettingsParts'
import tab from './ApprovalTab.module.css'
import styles from './Settings.module.css'

export const SWITCH_NAME = 'Approve each deploy to live'
export const SWITCH_ID = 'approval-switch'
export const APPROVAL_WHAT =
  'While it is on, an Approver who didn’t make a workflow checks what it reads, what it changes and what looks risky, then approves it before it goes live. While it is off, a workflow goes live as soon as an Operator deploys it.'
export const ASK_NAME = 'Ask to turn approval off?'
export const ASK_WORDS =
  'A second Admin must confirm it within 24 hours. Then workflows go live as soon as an Operator deploys them, and nobody else looks first. The log keeps both names, and everyone sees a banner while it is off.'
export const APPROVAL_NOTE = 'Runs don’t wait for anyone, unless a workflow has its own approval step. This switch never turns those steps off.'
/** Said to everyone, the Admin who can change it and anyone who can't, in the same words (ADR 0069, section 4). */
export const ADMIN_ONLY_WORDS = 'Only an Admin can change this. Turning it off needs a second Admin to confirm.'
export const APPROVAL_HISTORY_TITLE = 'Changes to this setting'
export const WAITING_PILL = 'Off: waiting for a second Admin'

type OffRequest = NonNullable<ApprovalSwitchView['waiting']>

/** The request to turn approval off while it waits. Approval stays on until a second Admin confirms it. */
export function offRequestWords(waiting: OffRequest, myId: string | undefined): string {
  const who = waiting.asked_by === myId ? 'You' : waiting.asked_by_name
  return `${who} asked to turn approval off. It stays on until a second Admin confirms. The request ends ${whenWords(waiting.ends_at)}.`
}

export type SwitchEvent = 'press' | 'keep' | 'yes' | 'keep_on' | 'confirm_off' | 'not_now'

/**
 * What a press on the switch, "Keep it on" or "Yes, turn it off" does. Turning off asks first and sends nothing until the yes.
 * Turning on needs no question. The yes counts only while the question is open on a switch that is on.
 */
export function stepSwitch(on: boolean, asking: boolean, event: SwitchEvent): { asking: boolean; send: ApprovalSwitchIn | null } {
  if (event === 'keep_on') return { asking: false, send: { on: true, confirmed: false } }
  if (event === 'keep' || event === 'confirm_off' || event === 'not_now') return { asking: false, send: null }
  if (event === 'press') return on ? { asking: true, send: null } : { asking: false, send: { on: true, confirmed: false } }
  return on && asking ? { asking: true, send: { on: false, confirmed: true } } : { asking, send: null }
}

interface PanelProps {
  readonly view: ApprovalSwitchView
  readonly myId?: string | undefined
  readonly asking: boolean
  readonly busy: boolean
  readonly problem: string | undefined
  readonly onEvent: (event: SwitchEvent) => void
}

export function ApprovalPanel({ view, myId, asking, busy, problem, onEvent }: PanelProps) {
  const canChange = view.you_can_change
  const state = view.on ? 'On' : 'Off'
  const waiting = view.on ? view.waiting : null
  return (
    <div className={tab['set']}>
      <div className={tab['row']}>
        <div>
          <h3>{SWITCH_NAME}</h3>
          <p className={styles['small']}>{APPROVAL_WHAT}</p>
          <p className={styles['small']}>{ADMIN_ONLY_WORDS}</p>
        </div>
        {canChange && !waiting ? (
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
      {waiting ? (
        <div className={tab['ask']}>
          <Pill tone="wait">{WAITING_PILL}</Pill>
          <p className={styles['small']}>{offRequestWords(waiting, myId)}</p>
          {waiting.you_can_decide ? (
            <span className={styles['buttons']}>
              <Button loading={busy} onClick={() => onEvent('not_now')}>
                Not now
              </Button>
              <Button variant="approve" loading={busy} onClick={() => onEvent('confirm_off')}>
                Confirm, turn approval off
              </Button>
            </span>
          ) : canChange ? (
            <span className={styles['buttons']}>
              <Button loading={busy} onClick={() => onEvent('keep_on')}>
                Keep approval on
              </Button>
            </span>
          ) : null}
        </div>
      ) : null}
      {canChange && view.on && !waiting && asking ? (
        <div className={tab['ask']}>
          <ConfirmLine
            groupName={ASK_NAME}
            question={
              <>
                <b>{ASK_NAME}</b> {ASK_WORDS}
              </>
            }
            keep="Keep it on"
            yes="Yes, ask"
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

export function ApprovalTab({ myId }: { myId?: string | undefined } = {}) {
  const view = useApprovalSwitch()
  const set = useSetApproval()
  const decide = useDecideConfirmation()
  const words = useSettingsWords()
  const focusLater = useFocusOnNextRender()
  const [asking, setAsking] = useState(false)
  const [problem, setProblem] = useState<string | undefined>()
  const done = {
    onSuccess: () => {
      setAsking(false)
      focusLater(SWITCH_ID)
    },
    onError: (error: unknown) => {
      setAsking(false)
      setProblem(words(error, 'confirmation'))
      focusLater(SWITCH_ID)
    },
  }

  function onEvent(event: SwitchEvent) {
    if (!view.data) return
    const waiting = view.data.waiting
    if ((event === 'confirm_off' || event === 'not_now') && waiting) {
      setProblem(undefined)
      decide.mutate({ confirmationId: waiting.confirmation_id, verdict: event === 'confirm_off' ? 'confirm' : 'not_now', digest: waiting.digest }, done)
      return
    }
    const step = stepSwitch(view.data.on, asking, event)
    setAsking(step.asking)
    if (event === 'keep') focusLater(SWITCH_ID)
    if (!step.send) return
    setProblem(undefined)
    set.mutate(step.send, done)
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
        <ApprovalPanel view={view.data} myId={myId} asking={asking} busy={set.isPending || decide.isPending} problem={problem} onEvent={onEvent} />
      )}
    </section>
  )
}
