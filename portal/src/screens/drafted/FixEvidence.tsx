import type { FixEvidenceView } from '../../api/types'
import { failureLine } from '../run/support'
import styles from './Drafted.module.css'
import { KIND_WORDS } from './simulation'

type Fix = FixEvidenceView

const VERDICT: Readonly<Record<Fix['scenarios'][number]['verdict'], string>> = { passed: 'Passed', failed: 'Failed', not_tried: 'Not tried' }
export const CHECKS_ARE_CODES = 'These come from the platform’s own checks, never from an AI’s summary.'
export const NO_CHECKS = 'The platform has no checks to show for this fix.'
/** An Ask an Approver step's count has a row of its own, before the data rows: a fix may raise it and never lowers it. */
const APPROVERS_IT_ASKS = 'Approvers it asks'

const records = (above: number): string => `only above ${String(above)} ${above === 1 ? 'record' : 'records'}`

/** When a step asks, from the number the platform sends before and after (ADR 0070, section 5). Nothing for a step that never had one. */
function asksWords(step: Fix['approvers'][number]): string | null {
  const before = step.above_before ?? null
  const after = step.above_after ?? null
  if (before === null && after === null) return null
  if (before === after) return `Asks ${records(after ?? 0)}`
  return `Asks ${before === null ? 'every time' : records(before)} → ${after === null ? 'every time' : records(after)}`
}

/** ADR 0055, amended 6 Dec 2026: a fix of a change is decided on everything that differs from the version in use, the change first. */
const WHAT_DIFFERS = 'What differs from the version in use'
const THE_FIX_S_PART = 'The fix’s part'

/** The coordinator's own replay of the stop has a name made for code. Say it in plain words. */
const REPLAY_THE_STOP = 'Replay the stop'

const namedByKind = (name: string): name is keyof typeof KIND_WORDS => Object.hasOwn(KIND_WORDS, name)

/** A case of code's own is named by its kind, so it reads as the Check card names that kind. A name the Scenario writer gave is its own. */
const caseName = (name: string): string => (name === 'replay_the_stop' ? REPLAY_THE_STOP : namedByKind(name) ? KIND_WORDS[name] : name)

function ListHead({ children }: { children: string }) {
  return <h2 className={styles['kind']}>{children}</h2>
}

/**
 * What the fix itself changes, in the words a change approval uses. The read list counts what the version adds against the version in
 * use, so for a fix of a change it counts the change's reads too and is shown with the section, not here.
 */
function FixPart({ fix, readList = true }: { fix: Fix; readList?: boolean }) {
  return (
    <>
      {fix.changes.length > 0 || fix.approvers.length > 0 ? (
        <ul className={styles['rows']}>
          {fix.approvers.map((step) => (
            <li key={`approvers:${step.step}`}>
              <b>{step.step}</b> <span className="muted">{APPROVERS_IT_ASKS}</span> <s>{step.before}</s> <span aria-hidden="true">→</span> <b>{step.after}</b>
              {asksWords(step) ? <span className="muted"> {asksWords(step)}</span> : null}
            </li>
          ))}
          {fix.changes.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      ) : (
        <p>No value changed.</p>
      )}
      {fix.made_by === 'person' ? <p>{fix.answered_by ?? 'A person'} answered the question, and the platform made the change from the answer.</p> : null}
      {readList && fix.read_list ? <p>{fix.read_list}</p> : null}
    </>
  )
}

/**
 * What an Approver decides on for a fix, all of it the platform's own: the cause with n8n's words for the stop, what changed in the
 * words a change approval uses, each scenario and its verdict, and each check. Nothing here is the AI's summary, and the page says so.
 * A fix of a change whose test run failed leads with what differs from the version in use: the change's lines, then the fix's part.
 */
export function FixEvidence({ fix }: { fix: Fix }) {
  const failed = failureLine(fix.failure_text)
  // Each scenario shows its own verdict above, so the check that all of them passed is not said a second time.
  const checks = fix.checks.filter((check) => !(check.check === 'every_scenario_passed' && fix.scenarios.length > 0))
  const change = fix.of_a_change
  return (
    <>
      {change ? (
        <section className={styles['more']} aria-label={WHAT_DIFFERS}>
          <ListHead>{WHAT_DIFFERS}</ListHead>
          <p>{change.words}</p>
          {fix.read_list ? <p>{fix.read_list}</p> : null}
          <p className="muted">From {change.made_by}’s change</p>
          <ul className={styles['rows']}>
            {change.changes.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <p className="muted">{THE_FIX_S_PART}</p>
          <FixPart fix={fix} readList={false} />
        </section>
      ) : null}
      <section className={styles['more']} aria-label="The cause">
        <ListHead>The cause</ListHead>
        <p>{fix.cause ?? 'The platform could not confirm the cause.'}</p>
        {failed ? <p>{failed}</p> : null}
      </section>
      {change ? null : (
        <section className={styles['more']} aria-label="What it changes">
          <ListHead>What it changes</ListHead>
          <FixPart fix={fix} />
        </section>
      )}
      <section className={styles['more']} aria-label="Scenarios">
        <ListHead>Scenarios, on practice copies</ListHead>
        <ul className={styles['rows']}>
          {fix.scenarios.map((scenario) => (
            <li key={scenario.name}>
              <span>{caseName(scenario.name)}</span> <b>{VERDICT[scenario.verdict]}</b>
              {scenario.why ? <span className="muted"> {scenario.why}</span> : null}
            </li>
          ))}
        </ul>
      </section>
      <section className={styles['more']} aria-label="What the platform checked">
        <ListHead>What the platform checked</ListHead>
        {checks.length > 0 ? (
          <ul className={styles['rows']}>
            {checks.map((check) => (
              <li key={check.check}>
                <b>{check.passed ? 'Passed' : 'Did not pass'}</b> <span>{check.words}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p>{NO_CHECKS}</p>
        )}
        <p className="muted">{CHECKS_ARE_CODES}</p>
      </section>
    </>
  )
}
