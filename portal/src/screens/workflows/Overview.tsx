import type { UseCaseView } from '../../api/types'
import { sentenceOf, whenWords } from './workflow'
import styles from './Workflows.module.css'

type Fact = readonly [label: string, value: string]

const joined = (names: readonly string[]): string => names.join(', ')

/** What a step that asks an Approver says: how many decide, and when it asks, from the step's own fields. */
function askWords(block: UseCaseView['plan'][number]): string {
  const who = block.approvers === 2 ? 'Two Approvers, one after the other' : 'An Approver'
  if (typeof block.asks_above === 'number') return `${who}, above ${String(block.asks_above)} ${block.asks_above === 1 ? 'record' : 'records'}`
  return block.only_when_proposed === true ? `${who}, when it proposes a change` : `${who} every time`
}

/** The overview's facts, each only where the page already holds it: when it runs, the steps that read, the steps that then change something, and who is asked during a run. */
export function overviewFacts(useCase: UseCaseView): readonly Fact[] {
  const { words, small } = whenWords(useCase)
  const facts: Fact[] = [['When', [words, small].filter(Boolean).join(' ')]]
  const plan = useCase.plan ?? []
  const reads = plan.filter((block) => block.kind === 'agent' || block.kind === 'step').map((block) => block.name)
  const then = plan.filter((block) => block.kind === 'write_action').map((block) => block.name)
  const asks = plan.filter((block) => block.kind === 'approval')
  if (reads.length > 0) facts.push(['Reads', joined(reads)])
  if (then.length > 0) facts.push(['Then', joined(then)])
  if (asks.length > 0) facts.push(['During a run', asks.map(askWords).join('. ')])
  return facts
}

/** The grade's words, as the safety checker states them (ADR 0061, section 5). */
const GRADE_WORDS = { cant_run: 'It has a stop, so each run stops at its first block.', can_run: 'Nothing stops it from running as written.' } as const

/** A workflow's Overview: the sentence that says what it does, a table of its facts and the safety checker's findings folded under them. */
export function Overview({ useCase }: { useCase: UseCaseView }) {
  const facts = overviewFacts(useCase)
  const findings = useCase.findings ?? []
  const grade = useCase.grade ?? null
  return (
    <div className={styles['overview']}>
      <p className={styles['sentence']}>{sentenceOf(useCase)}</p>
      <dl className={styles['facts']}>
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {grade || findings.length > 0 ? (
        <details className={styles['safety']}>
          <summary>Safety check</summary>
          {grade ? <p>{GRADE_WORDS[grade]}</p> : null}
          {findings.length > 0 ? (
            <ul>
              {findings.map((finding) => (
                <li key={finding}>{finding}</li>
              ))}
            </ul>
          ) : null}
        </details>
      ) : null}
    </div>
  )
}
