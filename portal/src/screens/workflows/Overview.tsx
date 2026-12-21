import { Fragment } from 'react'
import { Link, useSearchParams } from 'react-router'
import type { UseCaseView } from '../../api/types'
import { sentenceOf, whenWords } from './workflow'
import styles from './Workflows.module.css'

type Fact = readonly [label: string, value: string | readonly PlanBlock[]]

type PlanBlock = UseCaseView['plan'][number]

const joined = (names: readonly string[]): string => names.join(', ')

/** What a step that asks an Approver says: how many decide, and when it asks, from the step's own fields. */
function askWords(block: PlanBlock): string {
  const who = block.approvers === 2 ? 'Two Approvers, one after the other' : 'An Approver'
  if (typeof block.asks_above === 'number') return `${who}, above ${String(block.asks_above)} ${block.asks_above === 1 ? 'record' : 'records'}`
  return block.only_when_proposed === true ? `${who}, when it proposes a change` : `${who} every time`
}

/** The safety checker's tag for one of n8n's own blocks it can't describe, which may change something. */
export const UNCLASSED = 'Does something the checker can’t describe'

/** An agent only reads. Another step reads only when the checker's tag says so, so a step it can't describe is never called a read. */
const reads = (block: PlanBlock): boolean => block.kind === 'agent' || (block.kind === 'step' && block.description.startsWith('Reads '))

/** The overview's facts, each only where the page already holds it: when it runs, the steps that read, the steps that then change something, the steps whose effects nobody knows, and who is asked during a run. */
export function overviewFacts(useCase: UseCaseView): readonly Fact[] {
  const { words, small } = whenWords(useCase)
  const facts: Fact[] = [['When', [words, small].filter(Boolean).join(' ')]]
  const plan = useCase.plan ?? []
  const read = plan.filter(reads).map((block) => block.name)
  const then = plan.filter((block) => block.kind === 'write_action').map((block) => block.name)
  const unknown = plan.filter((block) => block.kind === 'step' && block.description === UNCLASSED)
  const other = plan.filter((block) => block.kind === 'step' && !reads(block) && block.description !== UNCLASSED).map((block) => (block.description ? `${block.name} (${block.description})` : block.name))
  const asks = plan.filter((block) => block.kind === 'approval')
  if (read.length > 0) facts.push(['Reads', joined(read)])
  if (then.length > 0) facts.push(['Then', joined(then)])
  if (unknown.length > 0) facts.push(['Effects unknown', unknown])
  if (other.length > 0) facts.push(['Other steps', joined(other)])
  if (asks.length > 0) facts.push(['During a run', asks.map(askWords).join('. ')])
  return facts
}

function UnknownSteps({ blocks, version }: { blocks: readonly PlanBlock[]; version: number }) {
  const [params] = useSearchParams()
  return (
    <>
      {blocks.map((block, index) => {
        const target = new URLSearchParams(params)
        target.set('tab', 'steps')
        target.set('step', block.key)
        target.set('stepVersion', String(version))
        return (
          <Fragment key={block.key}>
            {index > 0 ? ', ' : null}
            <Link to={{ search: target.toString() }}>{block.name}</Link>
          </Fragment>
        )
      })}
      {blocks.length === 1 ? '. The safety checker can’t say what this step changes.' : '. The safety checker can’t say what these steps change.'}
    </>
  )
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
            <dd>{typeof value === 'string' ? value : <UnknownSteps blocks={value} version={useCase.version} />}</dd>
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
