import type { UseCaseView } from '../api/types'
import { statusOf } from '../screens/workflows/workflow'

/** How many workflows the rail lists under Recent workflows (ADR 0081, point 2). */
export const RECENT_COUNT = 4

export interface Recent {
  readonly id: string
  readonly name: string
}

type Listed = Pick<UseCaseView, 'use_case_id' | 'name' | 'state' | 'created_at' | 'last_run' | 'deploy_waiting'>

const time = (iso: string): number => {
  const at = Date.parse(iso)
  return Number.isNaN(at) ? 0 : at
}

/**
 * The workflows the rail lists: only Live ones, the newest run first, then the newest made among those that have not run. A workflow
 * that is a draft, waiting for approval or paused is never listed. The platform keeps no time a workflow was last changed, so its
 * runs stand in (ADR 0081). A tie goes to the lower id, so the order never flickers between two reads.
 */
export function recentWorkflows(useCases: readonly Listed[], count: number = RECENT_COUNT): readonly Recent[] {
  const live = useCases.filter((useCase) => statusOf(useCase).state === 'live')
  const byId = (a: Listed, b: Listed) => (a.use_case_id < b.use_case_id ? -1 : a.use_case_id > b.use_case_id ? 1 : 0)
  const ran = live.filter((useCase) => useCase.last_run !== null).sort((a, b) => time(b.last_run!.at) - time(a.last_run!.at) || byId(a, b))
  const fresh = live.filter((useCase) => useCase.last_run === null).sort((a, b) => time(b.created_at) - time(a.created_at) || byId(a, b))
  return [...ran, ...fresh].slice(0, count).map((useCase) => ({ id: useCase.use_case_id, name: useCase.name }))
}
