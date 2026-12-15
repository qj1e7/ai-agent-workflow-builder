import { useUseCaseSimulation } from '../../api/workflowQueries'
import { SimulationResult } from '../drafted/SimulationResult'

/**
 * The Check of a workflow the Planner built from our blocks: its current version tried on practice copies, as a drafted card shows
 * its revision (ADR 0054). It shows nothing before the platform answers, and nothing when the version has nothing to try. The draft's one button tries it again, so there is no second one here.
 */
export function UseCaseSimulation({ useCaseId, onWorkflowPage = false, testLineShown = false, closing }: { useCaseId: string; onWorkflowPage?: boolean; testLineShown?: boolean; closing?: 'none' | 'deploy' }) {
  const tried = useUseCaseSimulation(useCaseId).data
  if (!tried?.simulation) return null
  // The Approver's page says a draft hasn't been tried yet, so the draft's own page doesn't.
  if (onWorkflowPage && tried.simulation.state === 'not_started') return null
  return <SimulationResult simulation={tried.simulation} onWorkflowPage={onWorkflowPage} testLineShown={testLineShown} {...(closing === undefined ? {} : { closing })} />
}
