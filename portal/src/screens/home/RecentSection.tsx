import { useId } from 'react'
import { useDisplayName } from '../../api/people'
import { useUseCases } from '../../api/queries'
import { Link } from '../../ui/Link'
import { IconChevronRight } from '../../ui/icons'
import { recentWorkflows } from '../../shell/recentWorkflows'
import { WorkflowsIcon } from '../../shell/icons'
import { NO_RUNS, lastRunParts, workflowPath } from '../workflows/workflow'
import { ArrowRight } from './ToolIcon'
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
          View all
          <ArrowRight />
        </Link>
      </div>
      <ul className={styles['recentList']} aria-label="Recent workflows">
        {recent.map((one) => {
          const useCase = byId.get(one.id)
          const last = useCase ? lastRunParts(useCase, now, nameOf) : null
          return (
            <li key={one.id} data-recent={one.id}>
              <Link to={useCase ? workflowPath(useCase) : `/workflows/${encodeURIComponent(one.id)}`} className={styles['recentRow']}>
                <span className={styles['markTile']} data-mark="plain" aria-hidden="true">
                  <WorkflowsIcon size={18} />
                </span>
                <span className={styles['needText']}>
                  <b className={styles['needTitle']}>{one.name}</b> <span className={styles['needSub']}>{last ? last.line : NO_RUNS}</span>
                </span>
                <IconChevronRight size={16} aria-hidden="true" />
              </Link>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
