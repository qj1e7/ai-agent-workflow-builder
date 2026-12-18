import type { MoveOut } from '../../api/types'
import { Button } from '../../ui/Button'
import { AlertMark } from './marks'
import { movesWords, pausesWords, usedWords } from './signIn'
import styles from './Settings.module.css'
import own from './SystemForm.module.css'

export function Names({ names }: { names: readonly string[] }) {
  return (
    <ul className={`${styles['small']} ${own['notes']}`}>
      {names.map((name, n) => (
        <li key={`${name} ${String(n)}`}>{name}</li>
      ))}
    </ul>
  )
}

/** The live workflows a change to the system's key touches, before anything is filled in. */
export function UsedBy({ systemName, names }: { systemName: string; names: readonly string[] }) {
  if (names.length === 0) return null
  const { heading, then } = usedWords(systemName, names.length)
  return (
    <div role="group" aria-label={heading} className={own['body']}>
      <b>{heading}</b>
      <Names names={names} />
      <span className={styles['small']}>{then}</span>
    </div>
  )
}

interface Props {
  readonly systemName: string
  readonly moves: MoveOut
  readonly busy: boolean
  readonly onKeep: () => void
  readonly onYes: () => void
}

/** The test passed, and nothing is saved until the Admin says yes to what it changes. */
export function AsksFirst({ systemName, moves, busy, onKeep, onYes }: Props) {
  return (
    <div role="group" aria-label={`Change what ${systemName} uses`} className={own['body']}>
      <p className={own['callout']}>
        <AlertMark />
        <span>
          {movesWords(moves)} {pausesWords(moves.pauses.length)}
        </span>
      </p>
      {moves.pauses.length > 0 ? <Names names={moves.pauses} /> : null}
      <div className={styles['buttons']}>
        <Button small onClick={onKeep}>
          Keep the old one
        </Button>
        <Button small variant="primary" loading={busy} onClick={onYes}>
          Use {moves.account ?? 'the new one'}
        </Button>
      </div>
    </div>
  )
}
