import type { UseQueryResult } from '@tanstack/react-query'
import type { UseCaseN8nView, UseCaseView } from '../../api/types'
import { useSweepOnOpen } from '../../api/workflowQueries'
import { Button } from '../../ui/Button'
import { Canvas } from '../../ui/Canvas'
import { MakeASandboxCopy } from './Change'
import { inUseLine, NOT_LOADED, NOT_OWN, EVERY_BLOCK_WORKS } from './n8nChange'
import { isOff } from './workflow'
import type { Sandbox } from './sandboxChange'
import styles from './Workflows.module.css'

interface PaneProps {
  readonly useCase: UseCaseView
  readonly inN8n: UseQueryResult<UseCaseN8nView>
  readonly now: Date
  readonly sandbox: Sandbox
  /** The change's main button, when it has one: then the sandbox copy button is a plain one. */
  readonly leadsWith: 'change' | null
}

/**
 * The workflow page's In n8n tab, as the sketch draws it: the version in use and who published it, the canvas, and Make a sandbox
 * copy to change where a sandbox n8n is linked. It asks the platform to look in n8n as it opens, so a change made there shows at once.
 */
export function WorkflowInN8n({ useCase, inN8n, now, sandbox, leadsWith }: PaneProps) {
  useSweepOnOpen(useCase.use_case_id)
  const view = inN8n.data
  const blocks = useCase.blocks ?? []
  // Blocks are empty for a workflow that runs on the shared n8n workflow, which n8n holds nothing of its own for, so nothing is asked.
  if (!view && blocks.length === 0) return <p>{NOT_OWN}</p>
  if (!view) {
    return inN8n.isError ? (
      <p>
        {NOT_LOADED} <Button onClick={() => void inN8n.refetch()}>Try again</Button>
      </p>
    ) : (
      <p className="muted" role="status">
        Loading the workflow in n8n
      </p>
    )
  }
  return (
    <div className={styles['inN8n']}>
      <div className={styles['cvMeta']}>
        <b>{inUseLine(view, useCase.state === 'draft', now)}</b>
        <span className={styles['small']}>{EVERY_BLOCK_WORKS}</span>
      </div>
      {blocks.length > 0 ? <Canvas blocks={blocks} name={useCase.name} /> : <p>{NOT_OWN}</p>}
      {sandbox.kind === 'offered' ? (
        <div className={styles['actions']}>
          <MakeASandboxCopy useCaseId={useCase.use_case_id} offer={sandbox.offer} leads={leadsWith === null} running={!isOff(useCase.state)} draft={useCase.state === 'draft'} />
        </div>
      ) : null}
    </div>
  )
}
