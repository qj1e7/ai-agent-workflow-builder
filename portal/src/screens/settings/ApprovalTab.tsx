import { useState, type ReactNode } from 'react'
import { useApprovalControl, useDecideConfirmation, useSetApproval } from '../../api/settingsQueries'
import type { ApprovalChoice, ApprovalChoiceIn, ApprovalControlView } from '../../api/types'
import { Button } from '../../ui/Button'
import { Pill } from '../../ui/Pill'
import { NobodyAnswers } from './NobodyAnswers'
import { whenWords } from './settings'
import { FieldError, History, Rules, useFocusOnNextRender, useSettingsWords } from './SettingsParts'
import { WhoApprovedWhat } from './WhoApprovedWhat'
import tab from './ApprovalTab.module.css'
import styles from './Settings.module.css'

/** The three choices in the order a person reads them, from the most asked to the least (ADR 0070, section 1). */
export const CHOICES: readonly { readonly id: ApprovalChoice; readonly name: string; readonly does: string }[] = [
  { id: 'always_ask', name: 'Always ask', does: 'An Approver checks every workflow before it goes live.' },
  { id: 'ask_by_risk', name: 'Ask by risk', does: 'A workflow that only reads and reports can go live without an Approver. Any other waits for one.' },
  { id: 'off', name: 'Off', does: 'Workflows go live as soon as an Operator deploys them, and nobody else looks first.' },
]
export const CONTROL_NAME = 'Approval before a workflow goes live'
export const IN_USE = 'In use'
export const APPROVAL_RULES_TITLE = 'Rules for approval'
/** Said to everyone, the Admin who can change it and anyone who can't, in the same words. */
export const APPROVAL_RULES = [
  'A workflow that deletes something or changes access needs two Approvers, unless approval is off.',
  'Moving to Ask by risk or Off needs a second Admin.',
  'A workflow’s own approval step still asks, whatever the choice.',
] as const
export const APPROVAL_HISTORY_TITLE = 'Changes to these settings'
export const DOWNLOADS_TITLE = 'Downloads of who approved what'

/** What each choice asks before anything is sent. Always ask needs no second Admin, so it says only what changes. */
export const ASKS: Readonly<Record<ApprovalChoice, { readonly name: string; readonly words: string; readonly yes: string }>> = {
  always_ask: { name: 'Use Always ask?', words: 'Every workflow then waits for an Approver before it goes live. This happens at once.', yes: 'Use Always ask' },
  ask_by_risk: { name: 'Ask to move to Ask by risk?', words: 'A second Admin must confirm it within 24 hours. The log keeps both names.', yes: 'Ask a second Admin' },
  off: {
    name: 'Ask to turn approval off?',
    words: 'A second Admin must confirm it within 24 hours. The log keeps both names, and everyone sees a banner while it is off.',
    yes: 'Ask a second Admin',
  },
}

const STAYS: Readonly<Record<ApprovalChoice, string>> = { always_ask: 'Approval stays at Always ask', ask_by_risk: 'Approval stays at Ask by risk', off: 'Approval stays off' }

type Ask = NonNullable<ApprovalControlView['waiting']>

export const waitsName = (to: Ask['to']): string => `${to === 'off' ? 'Off' : 'Ask by risk'} waits for a second Admin.`

/** A request for Ask by risk or Off while it waits. The choice in use stays until a second Admin confirms it. */
export function askedWords(waiting: Ask, now: ApprovalChoice, myId: string | undefined): string {
  const who = waiting.asked_by === myId ? 'You' : waiting.asked_by_name
  return `${who} asked for it. ${STAYS[now]} until a second Admin confirms. The request ends ${whenWords(waiting.ends_at)}.`
}

export type ControlEvent = { readonly kind: 'pick'; readonly choice: ApprovalChoice } | { readonly kind: 'cancel' | 'yes' | 'always_ask' }

/**
 * What picking a choice, Cancel, or the yes does. A pick sends nothing: it opens the question. Only the yes sends it, with the confirm a
 * request for Ask by risk or Off needs. Always ask, beside a request that waits, needs no question, as it only adds the check back.
 */
export function stepControl(now: ApprovalChoice, picked: ApprovalChoice | null, event: ControlEvent): { picked: ApprovalChoice | null; send: ApprovalChoiceIn | null } {
  switch (event.kind) {
    case 'pick':
      return { picked: event.choice === now ? null : event.choice, send: null }
    case 'cancel':
      return { picked: null, send: null }
    case 'always_ask':
      return { picked: null, send: { choice: 'always_ask', confirmed: false } }
    case 'yes':
      return { picked, send: picked === null || picked === now ? null : { choice: picked, confirmed: picked !== 'always_ask' } }
  }
}

export const choiceId = (choice: ApprovalChoice): string => `approval-${choice}`

interface PanelProps {
  readonly view: ApprovalControlView
  readonly myId?: string | undefined
  readonly now: Date
  readonly picked: ApprovalChoice | null
  readonly busy: boolean
  readonly problem: string | undefined
  readonly onEvent: (event: ControlEvent) => void
  readonly onDecide: (verdict: 'confirm' | 'not_now') => void
  /** What happens when nobody answers, under the choices (ADR 0076, section 7). */
  readonly children?: ReactNode
}

export function ApprovalPanel({ view, myId, now: today, picked, busy, problem, onEvent, onDecide, children }: PanelProps) {
  const { choice: now, waiting } = view
  const canPick = view.you_can_change && !waiting
  const asking = canPick && picked !== null && picked !== now ? picked : null
  const inUse = <Pill tone={now === 'off' ? 'off' : 'on'}>{IN_USE}</Pill>
  return (
    <div className={tab['set']}>
      <fieldset className={tab['choices']}>
        <legend className="visually-hidden">{CONTROL_NAME}</legend>
        {CHOICES.filter((choice) => canPick || choice.id === now).map((choice) => {
          const words = (
            <span className={tab['words']}>
              <span className={tab['name']}>
                <b>{choice.name}</b>
                {choice.id === now ? inUse : null}
              </span>
              <span className={styles['small']}>{choice.does}</span>
            </span>
          )
          return canPick ? (
            <label key={choice.id} className={tab['choice']}>
              <input
                type="radio"
                name="approval"
                id={choiceId(choice.id)}
                value={choice.id}
                checked={(picked ?? now) === choice.id}
                disabled={busy}
                onChange={() => onEvent({ kind: 'pick', choice: choice.id })}
              />
              {words}
            </label>
          ) : (
            <div key={choice.id} id={choiceId(choice.id)} tabIndex={-1} className={tab['choice']} data-in-use="">
              {words}
            </div>
          )
        })}
      </fieldset>
      {/* The focus stays on the choices, so the arrow keys can move past one. The words are read out as they appear. */}
      <div aria-live="polite">
        {asking !== null ? (
          <div className={tab['ask']} role="group" aria-label={ASKS[asking].name}>
            <p>
              <b>{ASKS[asking].name}</b> {ASKS[asking].words}
            </p>
            <span className={styles['buttons']}>
              <Button onClick={() => onEvent({ kind: 'cancel' })}>Cancel</Button>
              <Button variant="primary" loading={busy} onClick={() => onEvent({ kind: 'yes' })}>
                {ASKS[asking].yes}
              </Button>
            </span>
          </div>
        ) : null}
      </div>
      {waiting ? (
        <div className={tab['ask']} role="group" aria-label="Waiting for a second Admin">
          <p>
            <b>{waitsName(waiting.to)}</b> {askedWords(waiting, now, myId)}
          </p>
          {view.you_can_change ? (
            <span className={styles['buttons']}>
              {waiting.you_can_decide ? (
                <>
                  <Button loading={busy} onClick={() => onDecide('not_now')}>
                    Not now
                  </Button>
                  <Button variant="approve" loading={busy} onClick={() => onDecide('confirm')}>
                    {waiting.to === 'off' ? 'Confirm, turn approval off' : 'Confirm, use Ask by risk'}
                  </Button>
                </>
              ) : (
                <Button loading={busy} onClick={() => onEvent({ kind: 'always_ask' })}>
                  {now === 'always_ask' ? 'Keep Always ask' : 'Use Always ask now'}
                </Button>
              )}
            </span>
          ) : null}
        </div>
      ) : null}
      <FieldError id="approval-problem" words={problem} />
      {children}
      <Rules title={APPROVAL_RULES_TITLE} rules={APPROVAL_RULES} />
      {view.you_can_change ? <WhoApprovedWhat now={today} /> : null}
      <History area="approval" title={APPROVAL_HISTORY_TITLE} />
      <History area="downloads" title={DOWNLOADS_TITLE} none="No downloads yet." />
    </div>
  )
}

export function ApprovalTab({ myId, now }: { myId?: string | undefined; now: Date }) {
  const view = useApprovalControl()
  const set = useSetApproval()
  const decide = useDecideConfirmation()
  const words = useSettingsWords()
  const focusLater = useFocusOnNextRender()
  const [picked, setPicked] = useState<ApprovalChoice | null>(null)
  const [problem, setProblem] = useState<string | undefined>()
  // The button pressed goes with its question, so the focus lands on the choice then in use.
  const back = (inUse: ApprovalChoice) => {
    setPicked(null)
    focusLater(choiceId(inUse))
  }
  const doneOn = (before: ApprovalChoice, after: ApprovalChoice) => ({
    onSuccess: () => back(after),
    onError: (error: unknown) => {
      back(before)
      setProblem(words(error, 'confirmation'))
    },
  })

  function onEvent(event: ControlEvent) {
    if (!view.data) return
    const now = view.data.choice
    const step = stepControl(now, picked, event)
    setProblem(undefined)
    if (event.kind === 'cancel') back(now)
    else setPicked(step.picked)
    if (step.send) set.mutate(step.send, doneOn(now, step.send.choice === 'always_ask' ? 'always_ask' : now))
  }

  function onDecide(verdict: 'confirm' | 'not_now') {
    if (!view.data?.waiting) return
    const { choice: now, waiting } = view.data
    setProblem(undefined)
    decide.mutate({ confirmationId: waiting.confirmation_id, verdict, digest: waiting.digest }, doneOn(now, verdict === 'confirm' ? waiting.to : now))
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
        <ApprovalPanel view={view.data} myId={myId} now={now} picked={picked} busy={set.isPending || decide.isPending} problem={problem} onEvent={onEvent} onDecide={onDecide}>
          <NobodyAnswers />
        </ApprovalPanel>
      )}
    </section>
  )
}
