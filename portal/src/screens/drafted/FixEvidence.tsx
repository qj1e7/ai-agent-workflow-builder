import type { FixEvidenceView } from '../../api/types'
import { failureLine } from '../run/support'
import styles from './Drafted.module.css'
import { KIND_WORDS } from './simulation'

type Fix = FixEvidenceView

const VERDICT: Readonly<Record<Fix['scenarios'][number]['verdict'], string>> = { passed: 'Passed', failed: 'Failed', not_tried: 'Not tried' }
export const CHECKS_ARE_CODES = 'These come from the platform’s own checks, never from an AI’s summary.'
export const NO_CHECKS = 'The platform has no checks to show for this fix.'
/** The coordinator's own replay of the stop has a name made for code. Say it in plain words. */
const REPLAY_THE_STOP = 'Replay the stop'

const namedByKind = (name: string): name is keyof typeof KIND_WORDS => Object.hasOwn(KIND_WORDS, name)

/** A case of code's own is named by its kind, so it reads as the Check card names that kind. A name the Scenario writer gave is its own. */
const caseName = (name: string): string => (name === 'replay_the_stop' ? REPLAY_THE_STOP : namedByKind(name) ? KIND_WORDS[name] : name)

function ListHead({ children }: { children: string }) {
  return <h2 className={styles['kind']}>{children}</h2>
}

/**
 * A fix's evidence, all of it the platform's own: n8n's words for the stop, each scenario and its verdict, and each check. The card
 * says the cause and what the fix changes, so this doesn't say them again. Nothing here is the AI's summary, and the page says so.
 */
export function FixEvidence({ fix }: { fix: Fix }) {
  const failed = failureLine(fix.failure_text)
  // Each scenario shows its own verdict above, so the check that all of them passed is not said a second time.
  const checks = fix.checks.filter((check) => !(check.check === 'every_scenario_passed' && fix.scenarios.length > 0))
  return (
    <>
      <section className={styles['more']} aria-label="Why it stopped">
        <ListHead>Why it stopped</ListHead>
        {fix.cause === null ? <p>The platform could not confirm the cause.</p> : null}
        {failed ? <p>{failed}</p> : null}
        {fix.of_a_change ? <p className="muted">It fixes {fix.of_a_change.made_by}’s change.</p> : null}
      </section>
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
