import { useId, useState, type ReactNode } from 'react'
import { tourMark } from '../../tour/mark'
import { ArrowRight } from './ToolIcon'
import { Link } from '../../ui/Link'
import type { Need } from './home'
import { inTab, NEED_TABS, NOTHING_IN_TAB, type NeedTab } from './needTabs'
import { NeedRows } from './NeedsSection'
import styles from './Home.module.css'

export const NOTHING_NEEDS_YOU = 'Nothing needs you.'
export const FILTER_LABEL = 'Show in Needs you'

interface NeedsBlockProps {
  readonly needs: readonly Need[]
  readonly total: number
  /** What follows Needs you's rows: Show more for the rest. */
  readonly more: ReactNode
  readonly now: Date
  /** An Approver's heading already counts what needs them, so Needs you carries no second count, and no line says nothing needs them. */
  readonly operator: boolean
}

/**
 * Home's Needs you (Direction B): its heading with the one count, filter tabs over the rows already loaded, then plain rows. "View all" goes
 * to Approvals, and only while the Approvals tab is shown, because that page lists exactly those rows.
 */
export function NeedsBlock({ needs, total, more, now, operator }: NeedsBlockProps) {
  const headingId = useId()
  const [tab, setTab] = useState<NeedTab>('All')
  if (needs.length === 0) return operator ? <p className={`muted ${styles['nothing']}`}>{NOTHING_NEEDS_YOU}</p> : null
  const shown = needs.filter((need) => inTab(need, tab))
  return (
    <section className={styles['block']} aria-labelledby={headingId} {...tourMark('needs-you')}>
      <div className={styles['blockTop']}>
        <h2 id={headingId} className={styles['blockHead']}>
          Needs you {operator ? <span className={styles['blockCount']}>{total}</span> : null}
        </h2>
        {tab === 'Approvals' ? (
          <Link to="/approvals" className={styles['viewAll']}>
            View all
            <ArrowRight />
          </Link>
        ) : null}
      </div>
      {needs.length > 1 ? (
        <div className={styles['tabs']} role="group" aria-label={FILTER_LABEL}>
          {NEED_TABS.map((name) => (
            <button key={name} type="button" className={styles['tab']} aria-pressed={tab === name} onClick={() => setTab(name)}>
              {name}
            </button>
          ))}
        </div>
      ) : null}
      {shown.length > 0 ? <NeedRows needs={shown} now={now} plain more={more} /> : <p className={`muted ${styles['emptyTab']}`}>{NOTHING_IN_TAB}</p>}
      {shown.length === 0 ? more : null}
    </section>
  )
}
