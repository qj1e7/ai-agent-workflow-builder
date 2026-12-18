import type { FieldOut } from '../../api/types'
import { VAULT_WORDS, type FieldValue } from './systems'
import styles from './Settings.module.css'
import own from './SystemForm.module.css'

/** What to know about a system's key before giving it. */
export function Notes({ lines }: { lines: readonly string[] }) {
  const [only, ...more] = lines
  if (only === undefined) return null
  if (more.length === 0) return <p className={styles['small']}>{only}</p>
  return (
    <ul className={`${styles['small']} ${own['notes']}`}>
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  )
}

export interface FieldProps {
  readonly field: FieldOut
  readonly id: string
  readonly value: FieldValue | undefined
  readonly onChange: (value: FieldValue) => void
}

/** One thing a form asks for, drawn from what the platform says it is. */
export function Field({ field, id, value, onChange }: FieldProps) {
  const label = (
    <>
      {field.label}
      {field.required ? <span aria-hidden="true"> *</span> : null}
    </>
  )
  if (field.kind === 'switch') {
    return (
      <label className={own['check']}>
        <input type="checkbox" checked={value === true} onChange={(event) => onChange(event.target.checked)} />
        <span>{field.label}</span>
      </label>
    )
  }
  const text = typeof value === 'string' ? value : ''
  const common = { id, 'aria-required': field.required || undefined, className: styles['input'] }
  return (
    <div className={styles['field']}>
      <label htmlFor={id}>{label}</label>
      {field.kind === 'choice' ? (
        <select id={id} aria-required={field.required || undefined} className={styles['select']} value={text} onChange={(event) => onChange(event.target.value)}>
          {field.required && field.default !== null ? null : <option value="">Pick one</option>}
          {field.choices.map((choice) => (
            <option key={choice.value} value={choice.value}>
              {choice.label}
            </option>
          ))}
        </select>
      ) : field.kind === 'secret' ? (
        <>
          <input {...common} type="password" autoComplete="new-password" spellCheck={false} placeholder={field.placeholder ?? 'Paste it here'} value={text} onChange={(event) => onChange(event.target.value)} />
          <span className={styles['help']}>{VAULT_WORDS}</span>
        </>
      ) : (
        <input
          {...common}
          type={field.kind === 'number' || field.kind === 'date' ? field.kind : 'text'}
          inputMode={field.kind === 'number' ? 'decimal' : undefined}
          autoComplete="off"
          spellCheck={false}
          placeholder={field.placeholder ?? undefined}
          value={text}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </div>
  )
}
