import type { ReactNode } from 'react'
import styles from './RunPage.module.css'

interface RunBodyProps {
  /** The status box and what the person decides or reads under it: the troubleshooter's card on a stop. */
  readonly top: ReactNode
  /** The run's Steps list. It is always drawn, in the same column, right under `top`. */
  readonly steps: ReactNode
  /** The run history, last, in Details and history. */
  readonly rest: ReactNode
}

/**
 * The run page's body, one column in the order Direction B gives it: the status box with the decision or the troubleshooter under it,
 * the Steps list, then the details. The column's shape never depends on the run's state, so a live stop or retry moves only what changed.
 */
export function RunBody({ top, steps, rest }: RunBodyProps) {
  return (
    <div className={styles['body']}>
      {top}
      {steps}
      {rest}
    </div>
  )
}
