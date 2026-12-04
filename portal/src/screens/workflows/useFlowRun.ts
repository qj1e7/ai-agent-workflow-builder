import { useQuery } from '@tanstack/react-query'
import { useApiClient, useCacheScope } from '../../api/context'
import type { RunView } from '../../api/types'
import { useRunBlocks } from '../../api/workflowQueries'
import { isFinished } from '../run/runModel'
import { runStepsOptions } from '../run/useRunSteps'
import type { FlowRun } from './flow'
import { runAt, stageOfRun } from './workflow'

const NO_RUN = { runId: '', version: 0 }

/**
 * The latest run's events for the flow diagram, from the one per-run read, at the run's last event. One observer reads it, so while a
 * live run moves on its states stay on the page, and another run's never do. For a workflow of n8n blocks, which of them ran, so a
 * block n8n never ran never reads Done. Null while there is no run, or until its events are read: the diagram then draws the steps
 * without states.
 */
export function useFlowRun(run: RunView | undefined, blocks: boolean): FlowRun | null {
  const client = useApiClient()
  const user = useCacheScope()
  const read = useQuery({ ...runStepsOptions(client, user, run ? { runId: run.run_id, version: run.last_seq } : NO_RUN), enabled: run !== undefined })
  const ran = useRunBlocks(run && blocks ? { runId: run.run_id, seq: run.last_seq, ended: isFinished(run) } : null).data ?? null
  return run && read.data ? { runId: run.run_id, events: read.data, startedAt: runAt(run), stage: stageOfRun(run), ran } : null
}
