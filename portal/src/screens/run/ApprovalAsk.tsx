import type { ApprovalView, GuardedStepView, ReadFieldView, ReadItemView } from '../../api/types'
import { Pill } from '../../ui/Pill'
import { count } from './words'
import styles from './RunDecision.module.css'

/** What a guard says besides its words: its system, unless the words already name it. */
const systemOf = (guard: Pick<GuardedStepView, 'words' | 'system'>) => (guard.system && !guard.words.includes(guard.system) ? guard.system : null)

/** The steps an Ask an Approver step guards, one row each: the block in quotes, its words, its system, and a quiet tag on those that change something. */
export function NextSteps({ guards }: { guards: readonly GuardedStepView[] }) {
  if (guards.length === 0) return null
  return (
    <section className={styles['ask']} aria-labelledby="ask-next-steps">
      <h4 id="ask-next-steps">Next steps</h4>
      <ul className={styles['guards']}>
        {guards.map((guard, index) => (
          <li key={index}>
            <span>
              <b>“{guard.block}”</b> {guard.words}
              {systemOf(guard) ? <span className={styles['system']}> ({systemOf(guard)})</span> : null}
            </span>
            {guard.changes ? <Pill tone="wait">Changes something</Pill> : null}
          </li>
        ))}
      </ul>
    </section>
  )
}

/** What a value is, beside any value that isn't text, so the number 5 never reads as the text "5". Empty stands in for null. */
const KIND_WORDS: Record<ReadFieldView['kind'], string | null> = {
  text: null,
  number: 'Number',
  true_or_false: 'True or false',
  empty: 'Empty',
  list: 'List',
  fields: 'Fields',
}

/** One item the run read, with every field and its whole value. A value wraps and is never cut. The text is data, so it is drawn as plain text only. */
function Item({ item, number }: { item: ReadItemView; number: number }) {
  return (
    <li className={styles['read']}>
      <p className={styles['itemNo']}>Item {number}</p>
      <dl>
        {item.fields.map((field, index) => (
          <div key={index}>
            <dt>{field.name}</dt>
            <dd>
              {field.kind === 'empty' ? null : field.value}
              {KIND_WORDS[field.kind] ? <span className={styles['kind']}> {KIND_WORDS[field.kind]}</span> : null}
            </dd>
          </div>
        ))}
      </dl>
    </li>
  )
}

/** What the run read, in full, with the line that says approving passes it on unchanged. */
export function WhatItRead({ items }: { items: readonly ReadItemView[] }) {
  if (items.length === 0) return null
  return (
    <section className={styles['ask']} aria-labelledby="ask-what-read">
      <h4 id="ask-what-read">What the run read</h4>
      <p>
        {count(items.length, 'item')}. Approving passes these on to the next steps.
      </p>
      <ol className={styles['items']}>
        {items.map((item, index) => (
          <Item key={index} item={item} number={index + 1} />
        ))}
      </ol>
    </section>
  )
}

/** What an Ask an Approver step shows beside any proposal: the steps it guards, then what the run read. Each is empty for a request without them. */
export function AskDetails({ approval }: { approval: Pick<ApprovalView, 'guards' | 'read'> }) {
  return (
    <>
      <NextSteps guards={approval.guards} />
      <WhatItRead items={approval.read} />
    </>
  )
}
