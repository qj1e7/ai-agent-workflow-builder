import { type ReactNode, type Ref, useEffect, useId, useRef, useState } from 'react'
import { useSaveSystem, useSystemForm } from '../../api/capabilityQueries'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import type { FieldOut, MoveOut, SystemFormOut, SystemId, SystemOut, SystemSavedOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { AsksFirst, UsedBy } from './AsksFirst'
import { AlertMark, CheckMark } from './marks'
import { SigningIn } from './SigningIn'
import {
  answeredWords,
  askedFields,
  askingWords,
  fillInWords,
  initialValues,
  needsWords,
  nextMissing,
  payloadOf,
  saveFailWords,
  shownFields,
  STOP_ANYTIME_WORDS,
  VAULT_WORDS,
  waysOf,
  whereWords,
  type FieldValue,
  type FieldValues,
} from './systems'
import styles from './Settings.module.css'
import own from './SystemForm.module.css'

export type FormPhase = 'edit' | 'testing' | 'asks' | 'pass'
type Asked = Pick<SystemSavedOut, 'moves' | 'yes'>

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

interface ViewProps {
  readonly form: SystemFormOut
  readonly values: FieldValues
  readonly phase: FormPhase
  readonly problem: string | null
  /** What a test that passed did and did not check, when the platform can say. */
  readonly checked: string | null
  /** The site and the account it found, for a system whose address decides how it connects. */
  readonly found?: Pick<SystemOut, 'address' | 'account'> | null
  /** What a save would pause, which it asks about first. */
  readonly moves?: MoveOut | null
  readonly onKeep?: () => void
  readonly onYes?: () => void
  readonly onChange: (name: string, value: FieldValue) => void
  readonly onTest: () => void
  readonly onDone: () => void
  readonly onCancel: () => void
  readonly onBack: (() => void) | undefined
  readonly firstField: Ref<HTMLDivElement>
  /** True once a person picked signing in over the way that asks for a key. */
  readonly signsIn?: boolean
  readonly onSignsIn?: (signsIn: boolean) => void
  readonly onSignedIn?: (system: SystemOut) => void
}

interface StepProps {
  readonly n: number
  readonly label: string
  readonly done: boolean
  readonly body?: Ref<HTMLDivElement>
  readonly live?: boolean
  readonly children: ReactNode
}

function Step({ n, label, done, body, live = false, children }: StepProps) {
  return (
    <li className={own['step']} data-done={done ? '' : undefined}>
      <span className={own['n']} aria-hidden="true">
        {n}
      </span>
      <div className={own['body']} ref={body} aria-live={live ? 'polite' : undefined}>
        <span className={own['label']}>{label}</span>
        {children}
      </div>
    </li>
  )
}

/** The steps, drawn from what the platform says the system needs. Nothing in it is written for one system. */
export function SystemFormView({ form, values, phase, problem, checked, found = null, moves = null, onKeep, onYes, onChange, onTest, onDone, onCancel, onBack, firstField, signsIn = false, onSignsIn, onSignedIn }: ViewProps) {
  const base = useId()
  const missing = nextMissing(form, values)
  const name = form.name
  const hasWays = form.ways.length > 0
  const ways = hasWays ? waysOf(form, values) : []
  const way = ways.find((one) => (one.signs_in !== null) === signsIn) ?? ways[0] ?? null
  const signingIn = way?.signs_in ?? null
  const asks = (legend: string, fields: readonly FieldOut[]) => (
    <fieldset className={own['fields']} disabled={phase !== 'edit'}>
      <legend className="visually-hidden">{legend}</legend>
      {fields.map((field) => (
        <Field key={field.name} field={field} id={`${base}-${field.name}`} value={values[field.name]} onChange={(value) => onChange(field.name, value)} />
      ))}
    </fieldset>
  )
  const shown = shownFields(form.fields, values)
  const back = onBack ? (
    <button type="button" className={own['link']} onClick={onBack}>
      Pick another system
    </button>
  ) : null
  const test =
    phase === 'testing' ? (
      <span className={own['running']}>{askingWords(name)}</span>
    ) : phase === 'asks' && moves ? (
      <AsksFirst systemName={name} moves={moves} busy={false} onKeep={() => onKeep?.()} onYes={() => onYes?.()} />
    ) : phase === 'pass' ? (
      <>
        <span className={own['ok']}>
          <CheckMark />
          {answeredWords(name)}
        </span>
        {found ? (
          <ul className={`${styles['small']} ${own['notes']}`} aria-label="What the test found">
            <li>Site: {found.address}</li>
            {found.account ? <li>Account: {found.account}</li> : null}
            {checked ? <li>{checked}</li> : null}
          </ul>
        ) : checked ? (
          <span className={styles['small']}>{checked}</span>
        ) : null}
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
    )
  return (
    <div className={own['form']} role="group" aria-label={`Add or fix ${name}`}>
      <Notes lines={form.notes} />
      <UsedBy systemName={name} names={form.used_by} />
      <ol className={own['steps']}>
        {hasWays ? (
          <>
            <Step n={1} label={whereWords(name)} done={way !== null} body={firstField}>
              {asks(whereWords(name), shown)}
              {back}
            </Step>
            <Step n={2} label="How it connects" done={signingIn !== null || missing === undefined}>
              {way ? (
                <>
                  {ways.length > 1 ? (
                    <fieldset className={`${own['fields']} ${own['ways']}`} disabled={phase !== 'edit'}>
                      <legend className="visually-hidden">How it connects</legend>
                      {ways.map((one) => (
                        <label key={one.label} className={own['check']}>
                          <input type="radio" name={`${base}-way`} checked={one === way} onChange={() => onSignsIn?.(one.signs_in !== null)} />
                          <span>{one.label}</span>
                        </label>
                      ))}
                    </fieldset>
                  ) : way.label ? (
                    <b>{way.label}</b>
                  ) : null}
                  {way.about ? <span className={styles['small']}>{way.about}</span> : null}
                  <Notes lines={way.notes} />
                  {way.fields.length > 0 ? asks('How it connects', shownFields(way.fields, values)) : null}
                </>
              ) : (
                <span className={own['need']}>{form.fields[0] ? fillInWords(form.fields[0]) : null}</span>
              )}
            </Step>
          </>
        ) : (
          <Step n={1} label={`Fill in what ${name} needs`} done={missing === undefined} body={firstField}>
            <span className={styles['small']}>{needsWords(name, shown.length, form.ours_only)}</span>
            {asks(`What ${name} needs`, shown)}
            {back}
          </Step>
        )}
        <Step n={hasWays ? 3 : 2} label={signingIn ? 'Sign in' : 'Test connection'} done={phase === 'pass'} live>
          {signingIn && phase !== 'pass' ? (
            <SigningIn key={String(values[form.fields[0]?.name ?? ''])} way={signingIn} systemName={name} address={String(values[form.fields[0]?.name ?? ''])} onSaved={(system) => onSignedIn?.(system)} />
          ) : (
            test
          )}
        </Step>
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
  const [asks, setAsks] = useState<Asked>({ moves: null, yes: null })
  const [signsIn, setSignsIn] = useState(false)
  const save = useSaveSystem(form.system)
  const latch = useLatch()
  const words = useErrorWords()
  const top = useRef<HTMLDivElement>(null)
  useEffect(() => {
    top.current?.querySelector<HTMLElement>('input, select')?.focus()
  }, [])

  const test = (yes: string | null = null) => {
    const asked = askedFields(form, values)
    setProblem(null)
    setPhase('testing')
    latch.run((settled) =>
      save.mutate({ fields: payloadOf(asked, values), yes }, {
        onSuccess: ({ system, test, ...asksFirst }) => {
          if (system === null || test === null) {
            setAsks(asksFirst)
            setPhase('asks')
            return
          }
          const result = { system, test }
          if (test === 'not_available') {
            onDone(result)
            return
          }
          setValues((held) => Object.fromEntries(Object.entries(held).map(([name, value]) => [name, asked.find((f) => f.name === name)?.kind === 'secret' ? '' : value])))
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
      found={form.ways.length > 0 ? (saved?.system ?? null) : null}
      onChange={(name, value) => setValues((held) => ({ ...held, [name]: value }))}
      moves={asks.moves}
      onKeep={() => setPhase('edit')}
      onYes={() => test(asks.yes)}
      onTest={() => test()}
      onDone={() => {
        if (saved) onDone(saved)
      }}
      onCancel={onCancel}
      onBack={onBack}
      firstField={top}
      signsIn={signsIn}
      onSignsIn={setSignsIn}
      onSignedIn={(system) => {
        setSaved({ system, test: 'passed' })
        setPhase('pass')
      }}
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
