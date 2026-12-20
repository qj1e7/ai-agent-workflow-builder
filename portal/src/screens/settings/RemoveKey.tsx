import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useRemoveSystem } from '../../api/capabilityQueries'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import type { RemoveAsksOut, SystemOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { Names } from './AsksFirst'
import { AlertMark } from './marks'
import { pausesWords } from './signIn'
import { KEY_IN_SETTINGS_WORDS, removeAskWords, removeYesWords, saveFailWords } from './systems'
import styles from './Settings.module.css'
import own from './SystemForm.module.css'

interface AskProps {
  readonly systemName: string
  readonly asks: RemoveAsksOut
  readonly busy: boolean
  readonly onKeep: () => void
  readonly onYes: () => void
}

/** Nothing is removed until the Admin says yes to this list. */
export function RemoveAsk({ systemName, asks, busy, onKeep, onYes }: AskProps) {
  const heading = useRef<HTMLParagraphElement>(null)
  useEffect(() => heading.current?.focus(), [asks.yes])
  return (
    <div role="group" aria-label={removeAskWords(systemName)} className={own['body']}>
      <p className={own['callout']} ref={heading} tabIndex={-1}>
        <AlertMark />
        <span>
          <b>{removeAskWords(systemName)}</b> {pausesWords(asks.pauses.length)}
        </span>
      </p>
      {asks.pauses.length > 0 ? <Names names={asks.pauses} /> : null}
      {asks.notes.map((line) => (
        <p key={line} className={styles['small']}>
          {line}
        </p>
      ))}
      <div className={styles['buttons']}>
        <Button small disabled={busy} onClick={onKeep}>
          Keep the key
        </Button>
        <Button small variant="danger-outline" loading={busy} onClick={onYes}>
          {removeYesWords(systemName)}
        </Button>
      </div>
    </div>
  )
}

interface Props {
  readonly system: SystemOut
  readonly onRemoved: () => void
  /** The buttons in plain sight on the card, which the question takes the place of. */
  readonly children: ReactNode
  /** The buttons folded under Change or remove, before Remove key, which the question takes the place of too. */
  readonly folded?: ReactNode
}

/** The card's buttons for an Admin, with Remove key last (ADR 0080). */
export function WithRemoveKey({ system, onRemoved, children, folded }: Props) {
  const remove = useRemoveSystem(system.system)
  const latch = useLatch()
  const words = useErrorWords()
  const [asks, setAsks] = useState<RemoveAsksOut | null>(null)
  const row = useRef<HTMLDivElement>(null)
  const kept = useRef(false)
  useEffect(() => {
    if (asks !== null || !kept.current) return
    kept.current = false
    const removeButton = row.current?.querySelector('[data-remove-key]')
    if (removeButton instanceof HTMLElement) removeButton.focus()
  }, [asks])
  const press = (yes: string | null) =>
    latch.run((settled) =>
      remove.mutate(yes, {
        onSuccess: (answer) => {
          setAsks(answer.asks)
          if (answer.removed) onRemoved()
        },
        onSettled: settled,
      }),
    )
  const failed = remove.isError ? (
    <p className={styles['error']} role="alert">
      <AlertMark />
      <span>The key was not removed. {saveFailWords(remove.error, words)}</span>
    </p>
  ) : null
  if (asks) {
    return (
      <>
        <RemoveAsk
          systemName={system.name}
          asks={asks}
          busy={remove.isPending}
          onKeep={() => {
            remove.reset()
            kept.current = true
            setAsks(null)
          }}
          onYes={() => press(asks.yes)}
        />
        {failed}
      </>
    )
  }
  return (
    <>
      <div className={styles['buttons']}>{children}</div>
      <details className={styles['fold']}>
        <summary>{system.from_settings ? 'Change' : 'Change or remove'}</summary>
        <div className={styles['buttons']} ref={row}>
          {folded}
          {system.from_settings ? null : (
            <Button variant="light" data-remove-key="" loading={remove.isPending} onClick={() => press(null)}>
              Remove key
              <span className="visually-hidden"> for {system.name}</span>
            </Button>
          )}
        </div>
        {system.from_settings ? <p className={styles['sub']}>{KEY_IN_SETTINGS_WORDS}</p> : null}
      </details>
      {failed}
    </>
  )
}
