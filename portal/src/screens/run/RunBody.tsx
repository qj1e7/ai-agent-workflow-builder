import type { ReactNode } from 'react'
import styles from './RunPage.module.css'

interface RunBodyProps {
  /** The status box and what the person decides or reads under it. */
  readonly top: ReactNode
  /** The live step diagram. It is always drawn, in the same column, right under `top`. */
  readonly stage: ReactNode
  /** What sits right under the stage, in its column: the AI troubleshooter's card on a stop. Null otherwise. */
  readonly below: ReactNode
  /** The run history, last. */
  readonly rest: ReactNode
}

/**
 * The run page's body, one column in the order Direction B gives it: the status box and the decision, the live step diagram right under
 * them, then the troubleshooter's card after a stop and the history. The column's shape never depends on the run's state, and the
 * stage is always the same width, so a live stop or retry moves only what changed (the sketch's motion rule).
 */
export function RunBody({ top, stage, below, rest }: RunBodyProps) {
  return (
    <div className={styles['body']}>
      {top}
      <div className={styles['stageCol']}>
        {stage}
        {below}
      </div>
      {rest}
    </div>
  )
}
