import { useId, useState, type ReactNode } from 'react'
import { tourMark } from '../../tour/mark'
import { ProtoIcon } from './ProtoIcon'
import { Link } from '../../ui/Link'
import { Segmented } from '../../ui/Segmented'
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

/** The tab the rows are filtered by. With one row or none the tabs are gone, so a tab chosen before can't keep hiding that row. */
export const activeTab = (chosen: NeedTab, rows: number): NeedTab => (rows > 1 ? chosen : 'All')

/**
 * Home's Needs you (Direction B): its heading with the one count, filter tabs over the rows already loaded, then plain rows. "View all" goes
 * to Approvals, and only while the Approvals tab is shown, because that page lists exactly those rows.
 */
export function NeedsBlock({ needs, total, more, now, operator }: NeedsBlockProps) {
  const headingId = useId()
  const [chosen, setTab] = useState<NeedTab>('All')
  const tab = activeTab(chosen, needs.length)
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
            <ProtoIcon name="arrow" size={16} />
            View all
          </Link>
        ) : null}
      </div>
      {needs.length > 1 ? (
        <Segmented label={FILTER_LABEL} options={NEED_TABS.map((name) => ({ value: name, label: name }))} value={tab} onChange={setTab} />
      ) : null}
      {shown.length > 0 ? <NeedRows needs={shown} now={now} plain more={more} /> : <p className={`muted ${styles['emptyTab']}`}>{NOTHING_IN_TAB}</p>}
      {shown.length === 0 ? more : null}
    </section>
  )
}
