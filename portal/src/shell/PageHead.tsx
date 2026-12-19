import type { ReactNode } from 'react'
import styles from './PageHead.module.css'

export function PageHead({ heading, lead, movesFocus = false, action, narrow = false, children }: { heading: string; lead: ReactNode; movesFocus?: boolean; /** A button that shares the heading's row. */ action?: ReactNode; /** The page's column is 840 px wide, as Direction B draws Approvals, Settings and a run. Any other page's is 1050 px. */ narrow?: boolean; children?: ReactNode }) {
  return (
    <div className={styles['head']} data-narrow={narrow || undefined}>
      <div>
        <h1 tabIndex={-1} data-page-moves-focus={movesFocus || undefined}>
          {heading}
        </h1>
        {lead ? <p>{lead}</p> : null}
        {children}
      </div>
      {action}
    </div>
  )
}

/** A short note under the page's lead, such as who may change the page. */
export function PageNote({ children }: { children: ReactNode }) {
  return <p className={styles['note']}>{children}</p>
}
