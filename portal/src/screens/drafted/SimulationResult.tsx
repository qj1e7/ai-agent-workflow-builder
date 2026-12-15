import { useState } from 'react'
import { useErrorWords } from '../../api/context'
import { pressOnce, useLatch, type Outcome } from '../../api/latch'
import type { SimulatedCaseView, SimulationView } from '../../api/types'
import { Button } from '../../ui/Button'
import { CardFold } from '../../ui/Card'
import { IconCheck, IconX } from '../../ui/icons'
import { AI_NOTE, allClear, caseLimitWords, casesInOrder, EXPECTED, HAPPENED, KIND_WORDS, NOT_AVAILABLE, NOT_FINISHED, PASSED_BUT_UNPROVEN, NOT_RUN, NOT_STARTED, practiceResult, SIMULATING, STILL_TESTS_DEPLOY, TESTED_ONCE_APPROVED, VERDICT_WORDS, WAITING, YOU_DECIDE_DEPLOY } from './simulation'
import styles from './Drafted.module.css'

function Mark({ verdict }: { verdict: SimulatedCaseView['verdict'] }) {
  if (verdict === 'passed') return <IconCheck className={styles['passed']} />
  if (verdict === 'failed') return <IconX className={styles['failed']} />
  return (
    <span className={styles['untried']} aria-hidden="true">
      –
    </span>
  )
}

/** One case: its verdict and kind. A failure adds code's grade, then the AI's note, which only helps. */
function Case({ found, unproven }: { found: SimulatedCaseView; unproven: boolean }) {
  return (
    <li className={styles['case']}>
      <span className={styles['caseHead']}>
        <Mark verdict={found.verdict} />
        <b>{VERDICT_WORDS[found.verdict]}</b> {KIND_WORDS[found.kind]}
      </span>
      {found.verdict === 'failed' ? (
        <>
          <span className={styles['note']}>
            {EXPECTED} {found.expected}
          </span>
          <span className={styles['said']}>
            {HAPPENED} {found.happened}
          </span>
          {found.note ? (
            <CardFold summary="Details">
              <span className={styles['note']}>
                {AI_NOTE} {found.note}
              </span>
            </CardFold>
          ) : null}
        </>
      ) : null}
      {found.verdict === 'not_tried' ? <span className={styles['note']}>{found.happened}</span> : null}
      {found.verdict === 'passed' && unproven ? <span className={styles['note']}>{PASSED_BUT_UNPROVEN}</span> : null}
    </li>
  )
}

/** The cases in order. Folded, the ones that passed open on request and any other stays in view. */
function Cases({ cases, fold, unproven }: { cases: readonly SimulatedCaseView[]; fold: boolean; unproven: boolean }) {
  const list = (items: readonly SimulatedCaseView[]) => (
    <ul className={styles['cases']}>
      {items.map((found) => (
        <Case key={found.kind} found={found} unproven={unproven} />
      ))}
    </ul>
  )
  const passed = cases.filter((found) => found.verdict === 'passed')
  if (!fold || passed.length === 0) return list(cases)
  const others = cases.filter((found) => found.verdict !== 'passed')
  return (
    <>
      {others.length > 0 ? list(others) : null}
      <CardFold summary="Show cases">{list(passed)}</CardFold>
    </>
  )
}

/** Starts the version's try again, wherever its Check is: a drafted revision's, or a workflow's current version. */
export interface TryAgain {
  readonly pending: boolean
  readonly press: (outcome: Outcome<unknown>) => void
}

/** For a page where nobody can start the try again here, as an approval page's, or a change's finished result. */
export const NO_TRY_AGAIN: TryAgain = { pending: false, press: () => undefined }

export function TryAgainButton({ tryAgain, label }: { tryAgain: TryAgain; label: string }) {
  const words = useErrorWords()
  const latch = useLatch()
  const [problem, setProblem] = useState<string | null>(null)
  return (
    <>
      <p>
        <Button loading={tryAgain.pending} onClick={() => pressOnce(latch, tryAgain.press, { onSuccess: () => setProblem(null), onError: (error) => setProblem(words(error)) })}>
          {label}
        </Button>
      </p>
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </>
  )
}

/**
 * A version tried on practice copies (ADR 0054): a drafted revision, or a workflow the Planner built from our blocks. The result
 * leads, then what failed and why. A failed case never blocks Turn on, and a pass never stands in for the real test run Turn on
 * starts. `closing: 'none'` leaves that last line out, for a page where Deploy to live is not the next step. `'deploy'` says it for Deploy to live, a drafted workflow's one button. `'approval'` says it for a deploy approval that waits, where Deploy to live was pressed already, and says "You decide." about a failed case only to the person who decides (walk, 12 Dec 2026). It never claims a result it doesn't have. On a workflow's page, and on the draft's card in the chat, the cases that passed fold under the result, a failed one
 * stays in view, and the draft's own line already says a test run still comes first, so this one does not say it again. `line` is an
 * approval page, a deploy's or a change's: one line, "Checked on practice copies: all 4 cases passed.", with a tick and the cases on request. Any
 * other result, a failed case, one not tried or a step practice never ran, shows the line plainly with the whole list open. Every
 * place says the result in the one wording `practiceResult` makes.
 */
export function SimulationResult({ simulation, tryAgain = null, onWorkflowPage = false, fold = onWorkflowPage, testLineShown = false, closing, decides = true, line = false }: { simulation: SimulationView; tryAgain?: TryAgain | null; onWorkflowPage?: boolean; fold?: boolean; testLineShown?: boolean; closing?: 'none' | 'deploy' | 'approval'; decides?: boolean; line?: boolean }) {
  // A draft's one button tries it again (ADR 0066), so only a page that passes `tryAgain` has a second one here.
  const again = (label: string) => (simulation.can_try_again && tryAgain ? <TryAgainButton tryAgain={tryAgain} label={label} /> : null)
  const lastTest = closing === 'approval' ? TESTED_ONCE_APPROVED : STILL_TESTS_DEPLOY
  switch (simulation.state) {
    case 'unavailable':
      return (
        <p className={styles['note']} data-simulation>
          {closing === 'none' ? NOT_AVAILABLE : `${NOT_AVAILABLE} ${lastTest}`}
        </p>
      )
    case 'waiting':
      return (
        <p className={styles['note']} data-simulation>
          {WAITING}
        </p>
      )
    case 'not_started':
      return (
        <div className={styles['simulation']} data-simulation>
          {line ? (
            <p className={styles['untriedLine']}>
              <svg className={styles['openCircle']} viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">
                <circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
              </svg>
              {NOT_STARTED}
            </p>
          ) : (
            <p className={styles['said']}>{NOT_STARTED}</p>
          )}
          {again('Try it now')}
        </div>
      )
    case 'running':
      return (
        <p className={styles['note']} role="status" data-simulation>
          {SIMULATING} {caseLimitWords(simulation.case_seconds)}
        </p>
      )
    case 'not_run':
    case 'not_finished':
      return (
        <div className={styles['simulation']} data-simulation>
          <p className={styles['said']}>{simulation.state === 'not_run' ? simulation.said : NOT_FINISHED}</p>
          {again('Try again')}
        </div>
      )
    case 'done': {
      const failed = simulation.cases.some((c) => c.verdict === 'failed')
      const cases = casesInOrder(simulation.cases)
      // The tick means all clear: every case tried and passed (#418 review), and every step run (walk 12 Dec).
      const onRequest = line && allClear(simulation)
      return (
        <section className={styles['simulation']} aria-label="Practice copies" data-simulation>
          {onRequest ? (
            <CardFold
              summary={
                <>
                  <span className={styles['tick']}>
                    <IconCheck aria-hidden="true" />
                    {practiceResult(simulation)}
                  </span>{' '}
                  <span className={styles['note']}>See cases</span>
                </>
              }
            >
              <Cases cases={cases} fold={false} unproven={simulation.not_tried.length > 0} />
            </CardFold>
          ) : (
            <>
              <p className={styles['said']}>
                <b>{practiceResult(simulation)}</b>
              </p>
              {simulation.cases.length > 0 ? <Cases cases={cases} fold={line ? false : fold} unproven={simulation.not_tried.length > 0} /> : null}
            </>
          )}
          {simulation.not_tried.map((block) => (
            <p key={block.block} className={styles['note']}>
              {`${NOT_RUN(block.block)} ${block.why}`}
            </p>
          ))}
          {closing === 'none' ? null : (
            <p className={styles['note']}>
              {failed && decides ? `${YOU_DECIDE_DEPLOY} ` : ''}
              {testLineShown ? '' : lastTest}
            </p>
          )}
        </section>
      )
    }
  }
}
