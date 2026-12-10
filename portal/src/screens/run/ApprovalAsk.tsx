import { useState } from 'react'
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

/**
 * A text value as plain text, whole and exact: every mark stays, since taking ** or __ out changes what the run read (the Fable
 * review of the rows, major 1). A long one folds behind Show all, with its opening words above it.
 */
function TextValue({ value: plain }: { value: string }) {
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
 * A field's own name, for Show field names, so a label always leads back to its field. None where the label is the name, or the
 * name as written: the platform shows names that would look alike that way, so no two labels on an item look the same.
 */
const ownName = ({ label, name, as_written }: Pick<ReadRowView, 'label' | 'name' | 'as_written'>) => (name !== null && name !== label && !as_written ? name : null)

/** Whether any field or row the run read has a name its label doesn't show, so Show field names has something to show. */
const anyOwnName = (items: readonly ReadItemView[]) =>
  items.some((item) => item.fields.some((field) => ownName(field) !== null || field.parts.some((rows) => rows.some((row) => ownName(row) !== null))))

/** A label, with the field's own name under it, small, once Show field names is pressed, and what it is beside it if it reads as rows. */
function Label({ field, names, kind }: { field: Pick<ReadRowView, 'label' | 'name' | 'as_written'>; names: boolean; kind?: string | null }) {
  const name = names ? ownName(field) : null
  return (
    <dt>
      {field.label}
      {kind ? <span className={styles['kind']}> {kind}</span> : null}
      {name !== null ? <span className={styles['name']}>{name}</span> : null}
    </dt>
  )
}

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
function Parts({ parts, names }: { parts: readonly (readonly ReadRowView[])[]; names: boolean }) {
  return (
    <ol className={styles['parts']}>
      {parts.map((rows, index) => (
        <li key={index} className={styles['part']} data-read-part>
          {rows.every((row) => row.label !== null) ? (
            <dl className={styles['rows']}>
              {rows.map((row, at) => (
                <div key={at}>
                  <Label field={row} names={names} />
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

/**
 * One item the run read, with every field under its plain label and its whole value. A value wraps and is never cut, though a long
 * one folds. The text is data, so it is drawn as plain text only. A value drawn as rows keeps List or Fields beside its label, so
 * fields and a list of them never draw the same (the Fable review of the rows, major 2).
 */
function Item({ item, number, names }: { item: ReadItemView; number: number; names: boolean }) {
  return (
    <li className={styles['read']}>
      <p className={styles['itemNo']}>Item {number}</p>
      <dl>
        {item.fields.map((field, index) => (
          <div key={index} className={field.parts.length > 0 ? styles['nested'] : undefined}>
            <Label field={field} names={names} kind={field.parts.length > 0 ? KIND_WORDS[field.kind] : null} />
            <dd>{field.parts.length > 0 ? <Parts parts={field.parts} names={names} /> : <Value value={field.value} kind={field.kind} />}</dd>
          </div>
        ))}
      </dl>
    </li>
  )
}

/**
 * What the run read, in full, with the line that says approving passes it on unchanged. Show field names puts each field's own
 * name under its plain label, a press away for the keyboard and touch as well as the mouse (the Fable review of the rows, minor 5).
 * `namesShown` is where it starts.
 */
export function WhatItRead({ items, namesShown = false }: { items: readonly ReadItemView[]; namesShown?: boolean }) {
  const [names, setNames] = useState(namesShown)
  if (items.length === 0) return null
  return (
    <section className={styles['ask']} aria-labelledby="ask-what-read">
      <h4 id="ask-what-read">What the run read</h4>
      <p>
        {count(items.length, 'item')}. Approving passes these on to the next steps.
        {anyOwnName(items) ? (
          <>
            {' '}
            <button type="button" className={styles['names']} onClick={() => setNames((shown) => !shown)}>
              {names ? 'Hide field names' : 'Show field names'}
            </button>
          </>
        ) : null}
      </p>
      <ol className={styles['items']}>
        {items.map((item, index) => (
          <Item key={index} item={item} number={index + 1} names={names} />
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
