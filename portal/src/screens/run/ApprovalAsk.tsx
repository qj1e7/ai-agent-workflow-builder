import type { ApprovalView, GuardedStepView, ReadFieldView, ReadItemView, ReadRowView } from '../../api/types'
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

/** Past this many characters a text value folds behind Show all, so one long summary doesn't push the rest of the page away. */
const LONG = 400
/** How much of a folded value shows: whole words up to about this many characters. */
const PREVIEW = 240

/** Markdown's bold marks, which an agent's summary may carry. The words are drawn without them, and nothing else changes. */
const withoutBold = (value: string) => value.replace(/(\*\*|__)(?=\S)([\s\S]+?)(?<=\S)\1/g, '$2')

/** A text value as plain text, whole. A long one folds behind Show all, with its opening words above it. */
function TextValue({ value }: { value: string }) {
  const plain = withoutBold(value)
  if (plain.length <= LONG) return plain
  const preview = plain.slice(0, plain.lastIndexOf(' ', PREVIEW) > 0 ? plain.lastIndexOf(' ', PREVIEW) : PREVIEW)
  return (
    <details className={styles['long']}>
      <summary>
        <span className={styles['preview']}>{preview}… </span>
        <span className={styles['toggle']}>
          <span className={styles['showAll']}>Show all</span>
          <span className={styles['showLess']}>Show less</span>
        </span>
      </summary>
      {plain}
    </details>
  )
}

/**
 * A field's own name, one hover away from its plain label, so a label always leads back to its field. None where the label is
 * the name: the platform shows two names that would read the same as they are, so no two labels on an item match.
 */
const ownName = ({ label, name }: { label: string | null; name: string | null }) => (name !== null && name !== label ? name : undefined)

/** A value as it is, with what it is beside any value that isn't text. */
function Value({ value, kind }: Pick<ReadRowView, 'value' | 'kind'>) {
  return (
    <>
      {kind === 'empty' ? null : kind === 'text' ? <TextValue value={value} /> : value}
      {KIND_WORDS[kind] ? <span className={styles['kind']}> {KIND_WORDS[kind]}</span> : null}
    </>
  )
}

/**
 * A list or fields with something in them, as rows to read in place of their JSON (team lead, 11 Dec): one group per entry,
 * each field under its plain label, or a lone value on its own line. The platform makes the rows from the whole value, so every
 * field is there and every value is exact. A list or fields inside a row stays compact.
 */
function Parts({ parts }: { parts: readonly (readonly ReadRowView[])[] }) {
  return (
    <ol className={styles['parts']}>
      {parts.map((rows, index) => (
        <li key={index} className={styles['part']} data-read-part>
          {rows.every((row) => row.label !== null) ? (
            <dl className={styles['rows']}>
              {rows.map((row, at) => (
                <div key={at}>
                  <dt title={ownName(row)}>{row.label}</dt>
                  <dd>
                    <Value value={row.value} kind={row.kind} />
                  </dd>
                </div>
              ))}
            </dl>
          ) : (
            rows.map((row, at) => (
              <p key={at} className={styles['lone']}>
                <Value value={row.value} kind={row.kind} />
              </p>
            ))
          )}
        </li>
      ))}
    </ol>
  )
}

/** One item the run read, with every field under its plain label and its whole value. A value wraps and is never cut, though a long one folds. The text is data, so it is drawn as plain text only. */
function Item({ item, number }: { item: ReadItemView; number: number }) {
  return (
    <li className={styles['read']}>
      <p className={styles['itemNo']}>Item {number}</p>
      <dl>
        {item.fields.map((field, index) => (
          <div key={index} className={field.parts.length > 0 ? styles['nested'] : undefined}>
            <dt title={ownName(field)}>{field.label}</dt>
            <dd>{field.parts.length > 0 ? <Parts parts={field.parts} /> : <Value value={field.value} kind={field.kind} />}</dd>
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
