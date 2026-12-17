import { type Ref, useEffect, useId, useRef, useState } from 'react'
import { useSaveSystem, useSystemForm } from '../../api/capabilityQueries'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import type { FieldOut, SystemFormOut, SystemId, SystemOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { AlertMark, CheckMark } from './marks'
import {
  answeredWords,
  askingWords,
  firstMissing,
  fillInWords,
  initialValues,
  needsWords,
  payloadOf,
  saveFailWords,
  shownFields,
  STOP_ANYTIME_WORDS,
  VAULT_WORDS,
  type FieldValue,
  type FieldValues,
} from './systems'
import styles from './Settings.module.css'
import own from './SystemForm.module.css'

export type FormPhase = 'edit' | 'testing' | 'pass'

export interface SavedSystem {
  readonly system: SystemOut
  readonly test: 'passed' | 'not_available'
}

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

interface FieldProps {
  readonly field: FieldOut
  readonly id: string
  readonly value: FieldValue | undefined
  readonly onChange: (value: FieldValue) => void
}

function Field({ field, id, value, onChange }: FieldProps) {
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
          type={field.kind === 'number' ? 'number' : 'text'}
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

interface ViewProps {
  readonly form: SystemFormOut
  readonly values: FieldValues
  readonly phase: FormPhase
  readonly problem: string | null
  /** What a test that passed did and did not check, when the platform can say. */
  readonly checked: string | null
  readonly onChange: (name: string, value: FieldValue) => void
  readonly onTest: () => void
  readonly onDone: () => void
  readonly onCancel: () => void
  readonly onBack: (() => void) | undefined
  readonly firstField: Ref<HTMLDivElement>
}

/** The two steps, drawn from what n8n says the system needs. Nothing in it is written for one system. */
export function SystemFormView({ form, values, phase, problem, checked, onChange, onTest, onDone, onCancel, onBack, firstField }: ViewProps) {
  const base = useId()
  const shown = shownFields(form.fields, values)
  const missing = firstMissing(form.fields, values)
  const name = form.name
  return (
    <div className={own['form']} role="group" aria-label={`Add or fix ${name}`}>
      <Notes lines={form.notes} />
      <ol className={own['steps']}>
        <li className={own['step']} data-done={missing === undefined ? '' : undefined}>
          <span className={own['n']} aria-hidden="true">
            1
          </span>
          <div className={own['body']} ref={firstField}>
            <span className={own['label']}>Fill in what {name} needs</span>
            <span className={styles['small']}>{needsWords(name, shown.length, form.ours_only)}</span>
            <fieldset className={own['fields']} disabled={phase !== 'edit'}>
              <legend className="visually-hidden">What {name} needs</legend>
              {shown.map((field) => (
                <Field key={field.name} field={field} id={`${base}-${field.name}`} value={values[field.name]} onChange={(value) => onChange(field.name, value)} />
              ))}
            </fieldset>
            {onBack ? (
              <button type="button" className={own['link']} onClick={onBack}>
                Pick another system
              </button>
            ) : null}
          </div>
        </li>
        <li className={own['step']} data-done={phase === 'pass' ? '' : undefined}>
          <span className={own['n']} aria-hidden="true">
            2
          </span>
          <div className={own['body']} aria-live="polite">
            <span className={own['label']}>Test connection</span>
            {phase === 'testing' ? (
              <span className={own['running']}>{askingWords(name)}</span>
            ) : phase === 'pass' ? (
              <>
                <span className={own['ok']}>
                  <CheckMark />
                  {answeredWords(name)}
                </span>
                {checked ? <span className={styles['small']}>{checked}</span> : null}
                <div className={styles['buttons']}>
                  <Button small variant="primary" onClick={onDone}>
                    Done
                  </Button>
                </div>
              </>
            ) : (
              <>
                {problem ? (
                  <p className={own['callout']} role="alert">
                    <AlertMark />
                    <span>{problem}</span>
                  </p>
                ) : null}
                {missing ? (
                  <span className={own['need']}>{fillInWords(missing)}</span>
                ) : (
                  <div className={styles['buttons']}>
                    <Button small variant="primary" onClick={onTest}>
                      Test connection
                    </Button>
                  </div>
                )}
              </>
            )}
          </div>
        </li>
      </ol>
      <div className={own['foot']}>
        <span>{STOP_ANYTIME_WORDS}</span>
        {phase === 'pass' ? null : (
          <Button small onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </div>
  )
}

interface LoadedProps {
  readonly form: SystemFormOut
  readonly onDone: (saved: SavedSystem) => void
  readonly onCancel: () => void
  readonly onBack: (() => void) | undefined
}

function Loaded({ form, onDone, onCancel, onBack }: LoadedProps) {
  const [values, setValues] = useState<FieldValues>(() => initialValues(form.fields))
  const [phase, setPhase] = useState<FormPhase>('edit')
  const [problem, setProblem] = useState<string | null>(null)
  const [saved, setSaved] = useState<SavedSystem | null>(null)
  const save = useSaveSystem(form.system)
  const latch = useLatch()
  const words = useErrorWords()
  const top = useRef<HTMLDivElement>(null)
  useEffect(() => {
    top.current?.querySelector<HTMLElement>('input, select')?.focus()
  }, [])

  const test = () => {
    setProblem(null)
    setPhase('testing')
    latch.run((settled) =>
      save.mutate(payloadOf(form.fields, values), {
        onSuccess: (result) => {
          if (result.test === 'not_available') {
            onDone(result)
            return
          }
          setValues((held) => Object.fromEntries(Object.entries(held).map(([name, value]) => [name, form.fields.find((f) => f.name === name)?.kind === 'secret' ? '' : value])))
          setSaved(result)
          setPhase('pass')
        },
        onError: (error) => {
          setProblem(saveFailWords(error, words))
          setPhase('edit')
        },
        onSettled: settled,
      }),
    )
  }

  return (
    <SystemFormView
      form={form}
      values={values}
      phase={phase}
      problem={problem}
      checked={saved?.system.state_words ?? null}
      onChange={(name, value) => setValues((held) => ({ ...held, [name]: value }))}
      onTest={test}
      onDone={() => {
        if (saved) onDone(saved)
      }}
      onCancel={onCancel}
      onBack={onBack}
      firstField={top}
    />
  )
}

interface FormProps {
  readonly system: SystemId
  readonly onDone: (saved: SavedSystem) => void
  readonly onCancel: () => void
  /** The way back to the list of systems, when the person picked this one from it. */
  readonly onBack?: () => void
  /** False inside a system's card, which says what to know about the key already. */
  readonly withNotes?: boolean
}

/** Adds, updates or fixes one system. It holds no idea of which system, only what n8n says it needs. */
export function SystemForm({ system, onDone, onCancel, onBack, withNotes = true }: FormProps) {
  const form = useSystemForm(system)
  const words = useErrorWords()
  if (form.isPending) {
    return (
      <p className="muted" role="status">
        Asking n8n what it needs
      </p>
    )
  }
  if (form.isError) {
    return (
      <div className={own['form']}>
        <p className={own['callout']} role="alert">
          <AlertMark />
          <span>{saveFailWords(form.error, words)}</span>
        </p>
        <div className={styles['buttons']}>
          {onBack ? (
            <Button onClick={onBack}>Pick another system</Button>
          ) : (
            <Button onClick={() => void form.refetch()}>Try again</Button>
          )}
          <Button onClick={onCancel}>Cancel</Button>
        </div>
      </div>
    )
  }
  return <Loaded form={withNotes ? form.data : { ...form.data, notes: [] }} onDone={onDone} onCancel={onCancel} onBack={onBack} />
}
