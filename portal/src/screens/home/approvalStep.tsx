import type { ReactNode } from 'react'
import { stepRemoved, stepRemovedByWords, type Form } from './card'
import type { Part } from './PartsList'
import styles from './SetupCard.module.css'

export const STEP_LABEL = 'Approval step'
export const STEP_CHIP = 'Ask an Approver'
export const REMOVE_THE_STEP = 'Remove the step'
export const PUT_IT_BACK = 'Put it back'
/** Said on a step the person's own words asked for, so it never reads as the Planner's guess. */
export const FROM_YOUR_WORDS = 'From your words'
/** What a set-up card says of the step it lays out before each ticket. */
export const STEP_KEPT_WORDS = 'It waits for an Approver on each run, before each ticket is made.'
export const STEP_REMOVED_WORDS = 'None. You removed it, so nothing waits for an Approver on each run.'
export const STEP_ASKED_NONE_WORDS = 'None. You asked for no approval, so nothing waits for an Approver on each run.'

/** The step row's words on a set-up card, in the person's terms: kept, left out by their own words, or removed with the button. */
export const stepWords = (form: Form): string => (!stepRemoved(form) ? STEP_KEPT_WORDS : stepRemovedByWords(form) ? STEP_ASKED_NONE_WORDS : STEP_REMOVED_WORDS)
/** The risk note a removed step leaves. It stops nothing: it says what the person chose. */
export const NO_APPROVAL_RISK = 'Creates each ticket with no approval on each run'
export const NO_APPROVAL_WHY = 'Without “Ask an Approver”, nobody sees a ticket before it is made.'

export interface StepRow {
  readonly key: string
  /** The Ask an Approver step stands before the write. */
  readonly kept: boolean
  readonly words: string
  readonly fromWords?: boolean
  /** Remove the step or Put it back, or nothing where this person can't change it (no dead button). */
  readonly action?: ReactNode
}

/**
 * One Approval step row for each write. A removed step reads as a risk note, marked with a "!" and said in words, with the
 * note row under it, so the state is never colour alone.
 */
export function approvalStepParts(rows: readonly StepRow[]): Part[] {
  return rows.flatMap((row): Part[] => {
    const key = `approval-step-${row.key}`
    if (row.kept) {
      return [
        {
          key,
          mark: 'ok',
          label: STEP_LABEL,
          body: (
            <>
              <span className={styles['chip']} data-state="understood" data-static>
                {STEP_CHIP}
              </span>
              <span>{row.words}</span>
              {row.fromWords ? <span className={styles['note']}>{FROM_YOUR_WORDS}</span> : null}
              {row.action}
            </>
          ),
        },
      ]
    }
    return [
      {
        key,
        mark: 'note',
        label: STEP_LABEL,
        body: (
          <>
            <span>{row.words}</span>
            {row.fromWords ? <span className={styles['note']}>{FROM_YOUR_WORDS}</span> : null}
            {row.action}
          </>
        ),
      },
      { key: `${key}-risk`, mark: 'note', wide: true, label: NO_APPROVAL_RISK, body: <span>{NO_APPROVAL_WHY}</span> },
    ]
  })
}
