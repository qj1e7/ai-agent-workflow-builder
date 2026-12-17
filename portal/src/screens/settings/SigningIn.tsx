import { useEffect, useId, useRef, useState } from 'react'
import { useSignInCalls } from '../../api/capabilityQueries'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import type { MoveOut, SignsInOut, SystemOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { openPendingTab } from '../../ui/newTab'
import { AsksFirst } from './AsksFirst'
import { AlertMark } from './marks'
import { type Access, saidNoWords, signIn, TOO_LATE_WORDS } from './signIn'
import { askingWords, saveFailWords, sketchWhen, VAULT_WORDS } from './systems'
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
  readonly onSaveApp: (clientId: string, clientSecret: string) => void
  readonly onChangeApp: () => void
  readonly onStart: () => void
  readonly onStop: () => void
  readonly onKeep: () => void
  readonly onMove: () => void
}

function AppForm({ way, busy, onSave }: { way: SignsInOut; busy: boolean; onSave: (clientId: string, clientSecret: string) => void }) {
  const base = useId()
  const [clientId, setClientId] = useState('')
  const [clientSecret, setClientSecret] = useState('')
  const missing = clientId.trim() === '' ? 'Client ID' : clientSecret.trim() === '' ? 'Client secret' : null
  return (
    <>
      <span className={styles['small']}>Make an app at {way.name} once, give it this address, then copy its client ID and secret here.</span>
      <code className={own['address']}>{way.returns_to}</code>
      <fieldset className={own['fields']} disabled={busy}>
        <legend className="visually-hidden">The app at {way.name}</legend>
        <div className={styles['field']}>
          <label htmlFor={`${base}-id`}>Client ID</label>
          <input id={`${base}-id`} className={styles['input']} autoComplete="off" spellCheck={false} value={clientId} onChange={(event) => setClientId(event.target.value)} />
        </div>
        <div className={styles['field']}>
          <label htmlFor={`${base}-secret`}>Client secret</label>
          <input id={`${base}-secret`} className={styles['input']} type="password" autoComplete="new-password" spellCheck={false} value={clientSecret} onChange={(event) => setClientSecret(event.target.value)} />
          <span className={styles['help']}>{VAULT_WORDS}</span>
        </div>
      </fieldset>
      {missing ? (
        <span className={own['need']}>Fill in {missing} first</span>
      ) : (
        <div className={styles['buttons']}>
          <Button small variant="primary" loading={busy} onClick={() => onSave(clientId, clientSecret)}>
            Save the app
          </Button>
        </div>
      )}
    </>
  )
}

const ACCESS: readonly { readonly access: Access; readonly label: string; readonly about: string }[] = [
  { access: 'read', label: 'Read', about: 'Read pages and spaces.' },
  { access: 'read_and_change', label: 'Read and change', about: 'Also add and edit pages.' },
]

function AccessChoice({ access, onAccess }: Pick<ViewProps, 'access' | 'onAccess'>) {
  const base = useId()
  return (
    <fieldset className={`${own['fields']} ${own['ways']}`}>
      <legend>What workflows may do</legend>
      {ACCESS.map((one) => (
        <label key={one.access} className={own['check']}>
          <input type="radio" name={base} checked={one.access === access} onChange={() => onAccess(one.access)} />
          <span>
            {one.label} <span className={styles['small']}>{one.about}</span>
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
          <AccessChoice access={access} onAccess={onAccess} />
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

  const saveApp = (clientId: string, clientSecret: string) => {
    setProblem(null)
    setStep({ at: 'app', busy: true })
    latch.run((settled) =>
      void calls
        .setApp(clientId, clientSecret)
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
