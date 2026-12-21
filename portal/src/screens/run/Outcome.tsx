import { useId, type ReactNode } from 'react'
import { useJiraStatus, useUseCase } from '../../api/queries'
import type { TroubleshootingOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { useShownInPanel } from '../../ui/sidePanel'
import { RetryButton, TestAgainButton } from '../home/HomeItem'
import { stoppedActions } from '../home/home'
import { ChangeIt, CHANGE_IT } from './ChangeIt'
import { ReportToSupport } from './Report'
import type { Phase, RunModel } from './runModel'
import type { Answer } from './stageAnswers'
import { failureLine, failureText } from './support'
import { TEST_AGAIN } from './testAgain'
import { withCurrentNames, type NameOf } from './words'
import styles from './panels.module.css'

/**
 * What stays on a finished run's page past its settled line: what the run didn’t check and the questions, read only (spec 10.4),
 * and what happens next after a decline. The ticket and the decline reason are in the settled line, so they are not said again here.
 */
export function Outcome({ declinedNext = null, testAgain = null, record = null }: { declinedNext?: string | null; testAgain?: string | null; record?: ReactNode }) {
  if (declinedNext === null && record === null) return null
  return (
    <div className={styles['panel']}>
      {declinedNext ? <DeclinedNext words={declinedNext} testAgain={testAgain} /> : null}
      {record}
    </div>
  )
}

/** What happens after a decline, and for a declined test run the way to do it: Do a test run again, one step from wherever the run is open. */
export function DeclinedNext({ words, testAgain }: { words: string; testAgain: string | null }) {
  const id = useId()
  return (
    <>
      <p id={id}>{words}</p>
      {testAgain ? (
        <div className={styles['buttons']}>
          <TestAgainButton useCaseId={testAgain} label={TEST_AGAIN} primary describedBy={id} />
        </div>
      ) : null}
    </>
  )
}

type Failed = Extract<Phase, { state: 'failed' }>

export const OPERATORS_RETRY = 'An Operator can retry the run.'
export const OPERATORS_REPORT = 'An Operator can report this to support.'
export const OPERATORS_TEST_AGAIN = 'An Operator can check it again.'
export { CHANGE_IT }
export const OPERATORS_CHANGE = 'An Operator can change it.'

/** Safe to retry while no AI model is connected: a retry would fail again, so the platform's Yes is not yet true (spec 5.4). */
export const N8N_STILL_RUNS = 'Retry shows here once n8n ends the run.'
export const NOT_YET_NO_MODEL = 'Not yet. A retry would stop in the same place until an AI model is connected.'

export interface TroubleshootingProps {
  readonly runId: string
  /** The run's workflow, for a next step there: Do a test run again, or Change it on its page. Without it, the step is Report to support. */
  readonly useCaseId?: string | undefined
  readonly failure: Failed
  readonly advice: TroubleshootingOut | undefined
  readonly loading: boolean
  readonly me: { readonly id: string; readonly name: string; readonly operator: boolean } | undefined
  readonly reports: RunModel['reports']
  readonly nameOf: NameOf
  /** No working AI model: a retry would fail again, so the run waits (spec 5.4). */
  readonly modelOff?: boolean
  /** The page already has its main button, so none here is primary. */
  readonly quiet?: boolean
}

function Qa({ name, id, children }: { name: string; id?: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd id={id}>{children}</dd>
    </div>
  )
}

/** The troubleshooter's rows as the sketch's `dt`/`dd` list. */
export function AnswerList({ answers, children }: { answers: readonly Answer[]; children?: ReactNode }) {
  return (
    <dl className={styles['answers']}>
      {answers.map((answer) => (
        <Qa key={answer.label} name={answer.label}>
          {answer.text}
        </Qa>
      ))}
      {children}
    </dl>
  )
}

/**
 * The AI troubleshooter's answer says one thing: one sentence on the cause, then one on what to do, as Safe to retry answers it.
 * An unconfirmed write keeps its impact visible. Other impact and the likely cause wait behind Details. Until it answers, there is no answer
 * to give, only the note and the failure text. `named` is for a card that already says AI troubleshooter. Someone who isn't an
 * Operator reads the answer, and a note where the buttons are.
 */
export function StopAnswers({ failure, advice, loading, modelOff = false, safeId, named = false, happenedInBox = false }: Pick<TroubleshootingProps, 'failure' | 'advice' | 'loading' | 'modelOff'> & { safeId: string; named?: boolean; happenedInBox?: boolean }) {
  const cause = advice ? withCurrentNames(advice.advice.likely_cause) : ''
  const waitsForModel = advice?.answers.retry.possible === true && modelOff
  const uncertain = failure.reason === 'WriteUnconfirmed'
  const details = [uncertain ? '' : advice?.answers.what_affected ?? '', cause, failureLine(failure.message)].filter((part) => part !== '')
  return (
    <>
      {advice ? (
        <div className={styles['answer']}>
          {happenedInBox ? null : <p>{withCurrentNames(advice.answers.what_happened)}</p>}
          {uncertain ? <p>{withCurrentNames(advice.answers.what_affected)}</p> : null}
          <p id={safeId}>{waitsForModel ? NOT_YET_NO_MODEL : withCurrentNames(advice.answers.safe_to_retry)}</p>
        </div>
      ) : (
        <p className={styles['note']} role="status">
          {loading ? `${named ? 'Looking' : 'The AI troubleshooter is looking'} at what happened.` : `${named ? 'Could' : 'The AI troubleshooter could'} not explain this one.`}
        </p>
      )}
      {details.length > 0 ? (
        <details className={styles['details']}>
          <summary>Details</summary>
          {details.map((part) => (
            <p key={part}>{part}</p>
          ))}
        </details>
      ) : null}
    </>
  )
}

/**
 * Under the answers, the one next step: Retry when the platform's check says the press would retry the run, the step the platform names
 * when a retry would stop the same way (Do a test run again, or Change it on the workflow's page), a note while n8n still runs the run,
 * whose answers are read again until it ends, nothing once a later run finished, or Report to support. Retry asks
 * stoppedActions, the same rule Home uses, with the check's answer, never the stop's own flag. A stop that allows a retry waits for that
 * answer. With no AI model a retry would fail again, so there is none. While the side panel shows the run, the chat's copy has none,
 * because the panel has them (a flow shows once).
 */
export function StopNext({ runId, useCaseId, failure, advice, loading = false, me, reports, nameOf, modelOff = false, quiet = false, safeId }: TroubleshootingProps & { safeId: string }) {
  const beside = useShownInPanel({ kind: 'run', id: runId })
  const possible = advice?.answers.retry.possible === true
  const [first] = stoppedActions(runId, possible, modelOff)
  const retry = first?.kind === 'retry'
  const waitsForModel = possible && modelOff
  const found = [advice ? withCurrentNames(advice.answers.what_happened) : '', failureText(failure.message)].filter((part) => part !== '').join(' ')
  const next = advice?.answers.next
  const checking = advice === undefined && loading && failure.retryable
  if (waitsForModel || beside || checking) return null
  if (retry) {
    if (failure.reason === 'WriteUnconfirmed') {
      return me?.operator
        ? <CheckJira key={runId + failure.message} runId={runId} safeId={safeId} />
        : <p className={styles['note']}>An Operator can check Jira and continue the run.</p>
    }
    // With a fix leading the page, the Operator's ordinary Retry waits in More.
    if (quiet && me?.operator) return null
    return me?.operator ? <RetryButton runId={runId} label="Retry" primary={!quiet} describedBy={safeId} /> : <p className={styles['note']}>{OPERATORS_RETRY}</p>
  }
  if (next === 'wait') return <p className={styles['note']}>{N8N_STILL_RUNS}</p>
  if (next === 'none') return null
  if (useCaseId && next === 'test_again' && !modelOff) {
    return <TestAgainStep useCaseId={useCaseId} operator={me?.operator === true} primary={!quiet} describedBy={safeId} />
  }
  if (useCaseId && next === 'change') {
    const support = <ReportToSupport runId={runId} found={found} me={me?.id} meName={me?.name ?? 'A teammate'} reports={reports} nameOf={nameOf} quiet={quiet} />
    return me?.operator ? (
      <ChangeIt useCaseId={useCaseId} primary={!quiet} orElse={support} />
    ) : (
      <p className={styles['note']}>{OPERATORS_CHANGE}</p>
    )
  }
  return me?.operator || reports.length > 0 ? (
    <ReportToSupport runId={runId} found={found} me={me?.id} meName={me?.name ?? 'A teammate'} reports={reports} nameOf={nameOf} quiet={quiet} />
  ) : (
    <p className={styles['note']}>{OPERATORS_REPORT}</p>
  )
}

/** Checking has no side effects. Continuing uses the normal retry gate, which verifies the ticket again. */
function CheckJira({ runId, safeId }: { runId: string; safeId: string }) {
  const check = useJiraStatus(runId)
  const reference = check.data?.reference
  if (reference) {
    return (
      <>
        <p role="status">Found {reference}. The run is still stopped.</p>
        <RetryButton runId={runId} label="Continue run" primary describedBy={safeId} />
      </>
    )
  }
  return (
    <>
      <Button variant="primary" onClick={() => check.mutate()} loading={check.isPending} aria-describedby={safeId}>
        {check.isPending ? 'Checking Jira' : 'Check Jira'}
      </Button>
      {check.isError ? <p className={styles['error']} role="alert">Could not verify the ticket. The run is still stopped. Check Jira or contact support.</p> : null}
      {check.isSuccess ? <p className={styles['note']} role="status">No verified ticket yet. Jira may still be updating. Wait a moment and check again.</p> : null}
    </>
  )
}

/**
 * Do a test run again, only once the platform has said a new test run of the workflow would start (`test_run_refused`). When it says
 * the start would make no run, as for a draft whose deploy's test run failed over 7 days ago, its words say why in place of the button,
 * and they name Deploy to live as the step (ADR 0061, amended 6 Dec 2026). Nothing while the platform hasn't answered.
 */
function TestAgainStep({ useCaseId, operator, primary, describedBy }: { useCaseId: string; operator: boolean; primary: boolean; describedBy: string }) {
  const useCase = useUseCase(useCaseId).data
  if (useCase === undefined) return null
  const refused = useCase.test_run_refused ?? null
  if (refused !== null) return <p className={styles['note']}>{refused}</p>
  return operator ? <TestAgainButton useCaseId={useCaseId} label={TEST_AGAIN} primary={primary} describedBy={describedBy} /> : <p className={styles['note']}>{OPERATORS_TEST_AGAIN}</p>
}

/** The answers with the next step under them, for the run page and the side panel. `bare` leaves out the box, for a place that draws its own. */
export function Troubleshooting(props: TroubleshootingProps & { readonly bare?: boolean }) {
  const safeId = useId()
  return (
    <div className={props.bare ? styles['bare'] : styles['panel']}>
      <StopAnswers {...props} safeId={safeId} />
      <div className={styles['buttons']}>
        <StopNext {...props} safeId={safeId} />
      </div>
    </div>
  )
}
