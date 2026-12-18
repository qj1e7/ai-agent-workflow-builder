import { useEffect, useId, useRef, useState } from 'react'
import { useSignInCalls } from '../../api/capabilityQueries'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import type { FieldOut, MoveOut, SignInAppIn, SignsInOut, SystemOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { openPendingTab } from '../../ui/newTab'
import { AsksFirst } from './AsksFirst'
import { AlertMark } from './marks'
import { type Access, saidNoWords, signIn, TOO_LATE_WORDS } from './signIn'
import { Field } from './SystemField'
import { askingWords, fillInWords, type FieldValues, firstMissing, initialValues, saveFailWords, shownFields, sketchWhen } from './systems'
import styles from './Settings.module.css'
import own from './SystemForm.module.css'

export type SignInStep =
  | { readonly at: 'app'; readonly busy: boolean }
  | { readonly at: 'ready' }
  | { readonly at: 'waiting'; readonly page: string | null }
  | { readonly at: 'finishing' }
  | { readonly at: 'asks'; readonly state: string; readonly moves: MoveOut; readonly busy: boolean }

interface ViewProps {
  readonly way: SignsInOut
  readonly systemName: string
  readonly step: SignInStep
  readonly problem: string | null
  readonly now: Date
  readonly access: Access
  readonly onAccess: (access: Access) => void
  readonly onSaveApp: (app: SignInAppIn) => void
  readonly onChangeApp: () => void
  readonly onStart: () => void
  readonly onStop: () => void
  readonly onKeep: () => void
  readonly onMove: () => void
}

const asked = (name: string, label: string, kind: FieldOut['kind'], more: Partial<FieldOut> = {}): FieldOut => ({ name, label, kind, required: true, default: null, placeholder: null, choices: [], shown_when: [], ...more })
const THE_APP = [asked('clientId', 'Client ID', 'text'), asked('clientSecret', 'Client secret', 'secret', { placeholder: '' })]
const ITS_END = [
  asked('secretEnds', 'Secret end date', 'choice', {
    choices: [
      { value: 'day', label: 'Pick a day' },
      { value: 'unknown', label: 'I don’t know' },
    ],
  }),
  asked('secretEndsOn', 'Day it ends', 'date', { shown_when: [{ field: 'secretEnds', values: ['day'] }] }),
]

function AppForm({ way, busy, onSave }: { way: SignsInOut; busy: boolean; onSave: (app: SignInAppIn) => void }) {
  const base = useId()
  const fields = way.app_secret_ends ? [...THE_APP, ...ITS_END] : THE_APP
  const [values, setValues] = useState<FieldValues>(() => initialValues(fields))
  const missing = firstMissing(fields, values)
  const held = (name: string) => String(values[name] ?? '')
  const save = () => {
    const ends = held('secretEnds')
    onSave({
      client_id: held('clientId'),
      client_secret: held('clientSecret'),
      secret_ends: ends === 'day' || ends === 'unknown' ? ends : null,
      secret_ends_on: ends === 'day' ? held('secretEndsOn') : null,
    })
  }
  return (
    <>
      {way.app_steps.length > 0 ? (
        <ol className={`${styles['small']} ${own['notes']} ${own['appSteps']}`} aria-label={`Set up the app at ${way.name}`}>
          {way.app_steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      ) : (
        <span className={styles['small']}>Make an app at {way.name} once, give it this address, then copy its client ID and secret here.</span>
      )}
      <code className={own['address']}>{way.returns_to}</code>
      <fieldset className={own['fields']} disabled={busy}>
        <legend className="visually-hidden">The app at {way.name}</legend>
        {shownFields(fields, values).map((field) => (
          <Field key={field.name} field={field} id={`${base}-${field.name}`} value={values[field.name]} onChange={(value) => setValues((was) => ({ ...was, [field.name]: value }))} />
        ))}
      </fieldset>
      {missing ? (
        <span className={own['need']}>{fillInWords(missing)}</span>
      ) : (
        <div className={styles['buttons']}>
          <Button small variant="primary" loading={busy} onClick={save}>
            Save the app
          </Button>
        </div>
      )}
    </>
  )
}

const ACCESS: readonly { readonly access: Access; readonly label: string; readonly about: 'reads' | 'changes' }[] = [
  { access: 'read', label: 'Read', about: 'reads' },
  { access: 'read_and_change', label: 'Read and change', about: 'changes' },
]

function AccessChoice({ way, access, onAccess }: Pick<ViewProps, 'way' | 'access' | 'onAccess'>) {
  const base = useId()
  return (
    <fieldset className={`${own['fields']} ${own['ways']}`}>
      <legend>What workflows may do</legend>
      {ACCESS.map((one) => (
        <label key={one.access} className={own['check']}>
          <input type="radio" name={base} checked={one.access === access} onChange={() => onAccess(one.access)} />
          <span>
            {one.label} <span className={styles['small']}>{way[one.about]}</span>
          </span>
        </label>
      ))}
    </fieldset>
  )
}

export function SigningInView({ way, systemName, step, problem, now, access, onAccess, onSaveApp, onChangeApp, onStart, onStop, onKeep, onMove }: ViewProps) {
  const said = problem ? (
    <p className={own['callout']} role="alert">
      <AlertMark />
      <span>{problem}</span>
    </p>
  ) : null
  switch (step.at) {
    case 'app':
      return (
        <>
          {said}
          <AppForm way={way} busy={step.busy} onSave={onSaveApp} />
        </>
      )
    case 'ready':
      return (
        <>
          {said}
          <AccessChoice way={way} access={access} onAccess={onAccess} />
          <div className={styles['buttons']}>
            <Button small variant="primary" onClick={onStart}>
              Sign in with {way.name}
            </Button>
          </div>
          <span className={styles['small']}>
            A new tab opens.{way.app_set_by && way.app_set_at ? ` The app was set up by ${way.app_set_by}, ${sketchWhen(way.app_set_at, now)}.` : ''}
          </span>
          <button type="button" className={own['link']} onClick={onChangeApp}>
            Change the app
          </button>
        </>
      )
    case 'waiting':
      return (
        <>
          <span className={own['running']}>Waiting for you to sign in, in the other tab.</span>
          {step.page ? (
            <a className={own['link']} href={step.page} target="_blank" rel="noopener noreferrer">
              Open the sign-in page again
            </a>
          ) : null}
          <div className={styles['buttons']}>
            <Button small onClick={onStop}>
              Stop waiting
            </Button>
          </div>
        </>
      )
    case 'finishing':
      return <span className={own['running']}>{askingWords(systemName)}</span>
    case 'asks':
      return (
        <>
          {said}
          <AsksFirst systemName={systemName} moves={step.moves} busy={step.busy} onKeep={onKeep} onYes={onMove} />
        </>
      )
  }
}

interface Props {
  readonly way: SignsInOut
  readonly systemName: string
  readonly address: string
  readonly onSaved: (system: SystemOut) => void
}

/** Signing in to a system in a second tab, so the draft or the form behind this one keeps its place (ADR 0071, section 4). */
export function SigningIn({ way, systemName, address, onSaved }: Props) {
  const calls = useSignInCalls(way.provider)
  const words = useErrorWords()
  const latch = useLatch()
  const [step, setStep] = useState<SignInStep>(way.app_set_by ? { at: 'ready' } : { at: 'app', busy: false })
  const [problem, setProblem] = useState<string | null>(null)
  const [access, setAccess] = useState<Access>(way.may_change ? 'read_and_change' : 'read')
  const ending = useRef<() => void>(() => undefined)
  useEffect(() => () => ending.current(), [])

  const back = (why: string | null) => {
    setProblem(why)
    setStep({ at: 'ready' })
  }
  const fail = (error: unknown) => back(saveFailWords(error, words))
  const found = (state: string, { system, moves }: { system: SystemOut | null; moves: MoveOut | null }) => {
    ending.current = () => undefined
    if (system) onSaved(system)
    else if (moves) {
      ending.current = () => void calls.cancel(state).catch(() => undefined)
      setStep({ at: 'asks', state, moves, busy: false })
    }
  }

  const saveApp = (app: SignInAppIn) => {
    setProblem(null)
    setStep({ at: 'app', busy: true })
    latch.run((settled) =>
      void calls
        .setApp(app)
        .then(() => back(null))
        .catch((error: unknown) => {
          setProblem(saveFailWords(error, words))
          setStep({ at: 'app', busy: false })
        })
        .finally(settled),
    )
  }
  const start = () =>
    latch.run((settled) => {
      const stop = new AbortController()
      ending.current = () => stop.abort()
      setProblem(null)
      setStep({ at: 'waiting', page: null })
      void signIn({
        calls,
        provider: way.provider,
        address,
        access,
        tab: openPendingTab(),
        stop: stop.signal,
        onWaiting: (page) => setStep({ at: 'waiting', page }),
        onFinishing: () => setStep({ at: 'finishing' }),
      })
        .then((ended) => {
          if (ended.kind === 'finished') found(ended.state, ended.found)
          else back(ended.kind === 'said no' ? saidNoWords(way.name) : ended.kind === 'too late' ? TOO_LATE_WORDS : null)
        })
        .catch(fail)
        .finally(settled)
    })
  const keep = () => {
    ending.current()
    ending.current = () => undefined
    back(null)
  }
  const move = () => {
    if (step.at !== 'asks') return
    const { state } = step
    setStep({ ...step, busy: true })
    latch.run((settled) => void calls.move(state).then((answer) => found(state, answer)).catch(fail).finally(settled))
  }

  return (
    <SigningInView
      way={way}
      systemName={systemName}
      step={step}
      problem={problem}
      now={new Date()}
      access={access}
      onAccess={setAccess}
      onSaveApp={saveApp}
      onChangeApp={() => setStep({ at: 'app', busy: false })}
      onStart={start}
      onStop={() => ending.current()}
      onKeep={keep}
      onMove={move}
    />
  )
}
