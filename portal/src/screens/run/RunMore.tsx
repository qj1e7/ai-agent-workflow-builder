import { useRef } from 'react'
import { useErrorWords } from '../../api/context'
import { useWorkflowChange } from '../../api/changeQueries'
import { useLatch } from '../../api/latch'
import { RetriedFirst, useRetry } from '../../api/queries'
import { ActionMenu, type MenuItem } from '../../ui/ActionMenu'
import { IconExternal } from '../../ui/icons'
import { useShownInPanel } from '../../ui/sidePanel'
import { useRetryAfter } from '../home/HomeItem'
import { retryProblem } from '../home/home'
import { useOpenSandbox } from '../workflows/Change'
import { sandboxOf } from '../workflows/sandboxChange'
import { SetN8nPasswordAfter } from '../workflows/N8nLoginHint'
import styles from './RunPage.module.css'

export const OPEN_IN_N8N = 'Open in n8n'

interface RunMoreProps {
  readonly runId: string
  readonly useCaseId: string
  /** The stop's own Retry is not the page's one button, so it waits here. */
  readonly retry: boolean
  /** The person may open n8n. */
  readonly n8n: boolean
}

/**
 * The run page's one More menu: what the page offers beyond its one button. Retry waits here when a fix leads, and Open in n8n is the
 * run page's only way into n8n, for people with n8n access, through the workflow's own change (the page's Change it does the same).
 */
export function RunMore({ runId, useCaseId, retry, n8n }: RunMoreProps) {
  const button = useRef<HTMLButtonElement>(null)
  const sandbox = sandboxOf(useWorkflowChange(useCaseId))
  const open = useOpenSandbox(useCaseId)
  const retried = useRetry(runId, useRetryAfter(runId))
  const latch = useLatch()
  const words = useErrorWords()
  const inPanel = useShownInPanel({ kind: 'run', id: runId })
  const items: MenuItem[] = []
  if (retry && !inPanel) {
    items.push({ key: 'retry', label: 'Retry', onSelect: () => latch.run((settled) => retried.mutate(undefined, { onSettled: settled })) })
  }
  if (n8n && sandbox.kind === 'offered' && sandbox.offer.can_change) {
    items.push({ key: 'n8n', label: OPEN_IN_N8N, icon: IconExternal, onSelect: () => open.press() })
  }
  const problem = open.problem ?? (retried.isError && !(retried.error instanceof RetriedFirst) ? retryProblem(retried.error, words) : null)
  if (items.length === 0 && problem === null) return null
  return (
    <div className={styles['more']}>
      {items.length > 0 ? <ActionMenu label="More" items={items} buttonRef={button} busy={retried.isPending || open.pending} /> : null}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
          <SetN8nPasswordAfter problem={problem} />
        </p>
      ) : null}
    </div>
  )
}
