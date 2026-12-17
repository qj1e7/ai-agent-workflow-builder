import { useId, type ReactNode } from 'react'
import { ApiError } from '../../api/client'
import { useWhatChanged } from '../../api/queries'
import type { WhatChangedView } from '../../api/types'
import panels from './panels.module.css'
import styles from './WhatChanged.module.css'

export const WHAT_CHANGED = 'What changed since it last worked'
export const CHECKING = 'Checking what changed.'
export const COULD_NOT_READ = 'We couldn’t check what changed. Reload the page to try again.'
export const ABOUT_THE_VERSION = 'More about this version'
export const NOT_CHECKED = 'What we couldn’t check'

/**
 * Under a stop's answers and buttons, what the platform's own records say changed since the workflow last worked, so the person knows
 * where to look. It comes last, so nothing a person might press moves when it is read. The words are the platform's, from its records.
 */
export function WhatChanged({ runId, attempt }: { runId: string; attempt: number }) {
  const read = useWhatChanged(runId, attempt)
  if (read.data) {
    return (
      <Block>
        <Found found={read.data} />
      </Block>
    )
  }
  if (read.error instanceof ApiError && read.error.status < 500) return null
  return (
    <Block>
      <p className="muted" role="status">
        {read.error ? COULD_NOT_READ : CHECKING}
      </p>
    </Block>
  )
}

function Block({ children }: { children: ReactNode }) {
  const heading = useId()
  return (
    <section className={styles['block']} aria-labelledby={heading}>
      <h2 id={heading}>{WHAT_CHANGED}</h2>
      {children}
    </section>
  )
}

function Found({ found }: { found: WhatChangedView }) {
  const notChecked = found.not_checked.length > 0 ? <Lines lines={found.not_checked} /> : null
  return (
    <>
      {found.changes.length > 0 ? (
        <ul>
          {found.changes.map((change) => (
            <li key={change.words}>{change.words}</li>
          ))}
        </ul>
      ) : null}
      {found.changes
        .filter((change) => change.details.length > 0)
        .map((change) => (
          <Fold key={change.words} name={ABOUT_THE_VERSION}>
            <Lines lines={change.details} />
          </Fold>
        ))}
      <p className={found.state === 'changed' ? styles['small'] : undefined}>{found.words}</p>
      {found.state === 'unknown' || notChecked === null ? notChecked : <Fold name={NOT_CHECKED}>{notChecked}</Fold>}
    </>
  )
}

function Fold({ name, children }: { name: string; children: ReactNode }) {
  return (
    <details className={panels['details']}>
      <summary>{name}</summary>
      {children}
    </details>
  )
}

function Lines({ lines }: { lines: readonly string[] }) {
  return (
    <ul className={styles['small']}>
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  )
}
