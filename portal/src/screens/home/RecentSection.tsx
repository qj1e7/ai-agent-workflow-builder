import { useId } from 'react'
import { useDisplayName } from '../../api/people'
import { useUseCases } from '../../api/queries'
import { Link } from '../../ui/Link'
import { Pill } from '../../ui/Pill'
import { Tile } from '../../ui/Tile'
import { statusPill } from '../workflows/Status'
import { recentWorkflows } from '../../shell/recentWorkflows'
import { NO_RUNS, lastRunParts, workflowPath } from '../workflows/workflow'
import { ProtoIcon } from './ProtoIcon'
import styles from './Home.module.css'

/**
 * Recent workflows on Home (ADR 0081): the same live ones the rail lists, from the same function, so the two never disagree.
 * "View all" opens Workflows. Nothing is drawn until there is a live workflow.
 */
export function RecentSection({ now }: { now: Date }) {
  const headingId = useId()
  const useCases = useUseCases()
  const nameOf = useDisplayName()
  const recent = recentWorkflows(useCases.data ?? [])
  if (recent.length === 0) return null
  const byId = new Map((useCases.data ?? []).map((useCase) => [useCase.use_case_id, useCase]))
  return (
    <section className={styles['block']} aria-labelledby={headingId}>
      <div className={styles['blockTop']}>
        <h2 id={headingId} className={styles['blockHead']}>
          Recent workflows
        </h2>
        <Link to="/workflows" className={styles['viewAll']}>
          <ProtoIcon name="arrow" size={16} />
          View all
        </Link>
      </div>
      <ul className={styles['recentList']} aria-label="Recent workflows">
        {recent.map((one) => {
          const useCase = byId.get(one.id)
          const last = useCase ? lastRunParts(useCase, now, nameOf) : null
          return (
            <li key={one.id} data-recent={one.id}>
              <Link to={useCase ? workflowPath(useCase) : `/workflows/${encodeURIComponent(one.id)}`} className={styles['recentRow']}>
                <Tile>
                  <ProtoIcon name="flow" size={21} />
                </Tile>
                <span className={styles['recentCopy']}>
                  <b>{one.name}</b>{' '}
                  <span className={styles['recentSub']}>{last ? last.line : NO_RUNS}</span>
                </span>
                {useCase ? <RecentPill useCase={useCase} /> : null}
                <span className={styles['arr']} aria-hidden="true">
                  <ProtoIcon name="right" size={17} />
                </span>
              </Link>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function RecentPill({ useCase }: { useCase: Parameters<typeof statusPill>[0] }) {
  const { label, tone } = statusPill(useCase)
  return <Pill tone={tone}>{label}</Pill>
}
