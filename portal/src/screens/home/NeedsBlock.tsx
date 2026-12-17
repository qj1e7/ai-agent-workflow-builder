import { useId, type ReactNode } from 'react'
import { tourMark } from '../../tour/mark'
import type { Need } from './home'
import { NeedRows } from './NeedsSection'
import styles from './Home.module.css'

export const NOTHING_NEEDS_YOU = 'Nothing needs you.'

interface NeedsBlockProps {
  readonly needs: readonly Need[]
  readonly total: number
  /** What follows Needs you's tiles: the link to the rest, or Show more. */
  readonly more: ReactNode
  readonly now: Date
  /** An Approver's heading already counts what needs them, so Needs you carries no second count, and no line says nothing needs them. */
  readonly operator: boolean
}

/** Home's Needs you: one list of bright tiles with its count in the heading, or the one line that says nothing needs the person. */
export function NeedsBlock({ needs, total, more, now, operator }: NeedsBlockProps) {
  const headingId = useId()
  if (needs.length === 0) return operator ? <p className={`muted ${styles['nothing']}`}>{NOTHING_NEEDS_YOU}</p> : null
  return (
    <section className={styles['block']} aria-labelledby={headingId} {...tourMark('needs-you')}>
      <h2 id={headingId} className={styles['blockHead']}>
        Needs you {operator ? <span className={styles['blockCount']}>{total}</span> : null}
      </h2>
      <NeedRows needs={needs} now={now} tiles more={more} />
    </section>
  )
}
