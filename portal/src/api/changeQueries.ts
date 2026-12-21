import { queryOptions, useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { unwrap, type ApiClient } from './client'
import { pressedAs, useApiClient, useCacheScope } from './context'
import { keys } from './queries'
import type { ChangeView, WorkflowChangeOut } from './types'
import { VERSIONS_REFRESH_MS } from './workflowQueries'

export const CHANGE_POLL_MS = 3000

/**
 * True while the platform moves a change on its own: its copy is read back and tried, Fix it for me works on its checked candidate, or
 * it waits for an Approver, or it is going live. A fix stops counting once the change was sent, since it can't be kept then.
 */
export const changeMoving = (change: Pick<ChangeView, 'state' | 'refinement'> | null | undefined): boolean =>
  change !== null &&
  change !== undefined &&
  (['read_back', 'sent', 'approved', 'tried'].includes(change.state) || (change.state === 'checked' && change.refinement?.state === 'refining'))

/**
 * Whether the person can make a sandbox copy of the workflow to change it, and its newest change. Read again every few seconds while
 * that change moves, else as often as the versions list, so a change another person deploys, discards or opens shows without a reload.
 */
export function changeQuery(client: ApiClient, user: string, useCaseId: string, enabled: boolean) {
  return queryOptions({
    enabled,
    queryKey: keys.useCaseChange(user, useCaseId),
    queryFn: async () => unwrap(await client.GET('/api/v1/use-cases/{use_case_id}/change', { params: { path: { use_case_id: useCaseId } } })),
    refetchInterval: (query) => (changeMoving(query.state.data?.change) ? CHANGE_POLL_MS : VERSIONS_REFRESH_MS),
    retry: false,
  })
}

export function useWorkflowChange(useCaseId: string, { enabled = true }: { readonly enabled?: boolean } = {}) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery(changeQuery(client, user, useCaseId, enabled))
}

/** What a change answered is the workflow's newest change now, so the page shows it before the next read, kept for whoever pressed (`pressedAs`). */
export function keepChangeOptions(queryClient: QueryClient, user: string, useCaseId: string) {
  return {
    ...pressedAs(user),
    onSuccess: (change: ChangeView, _variables?: unknown, pressed: string = user) => {
      queryClient.setQueryData<WorkflowChangeOut>(keys.useCaseChange(pressed, useCaseId), (before) => (before ? { ...before, change } : before))
      for (const key of ['use-case', 'use-cases', 'setup-approval', 'home']) void queryClient.invalidateQueries({ queryKey: [key] })
    },
  }
}

function useKeepChange(useCaseId: string) {
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return keepChangeOptions(queryClient, user, useCaseId)
}

/**
 * A press on a change keeps what it answered as any change does. A press the platform refuses may be one the change ended under, such
 * as a copy n8n no longer has. The page reads it again at once, so the panel never stays beside "the change was dropped" until a
 * reload (walk, 12 Dec 2026). It is read again for whoever pressed, never for an identity they switched to since.
 */
export function keepChangePressOptions(queryClient: QueryClient, user: string, useCaseId: string) {
  return {
    ...keepChangeOptions(queryClient, user, useCaseId),
    onError: (_error?: unknown, _press?: unknown, pressed: string = user) => void queryClient.invalidateQueries({ queryKey: keys.useCaseChange(pressed, useCaseId) }),
  }
}

/** Make a sandbox copy to change: opens the change, or opens the person's own again. */
export function useOpenChange(useCaseId: string) {
  const client = useApiClient()
  const keep = useKeepChange(useCaseId)
  return useMutation({
    mutationFn: async () => unwrap(await client.POST('/api/v1/use-cases/{use_case_id}/changes', { params: { path: { use_case_id: useCaseId } } })),
    ...keep,
  })
}

/** Roll back to a version that needs two Approvers (ADR 0070): opens a change that holds that version, which goes live only through Deploy to live. */
export function useGoBack(useCaseId: string) {
  const client = useApiClient()
  const keep = useKeepChange(useCaseId)
  return useMutation({
    mutationFn: async (version: number) =>
      unwrap(await client.POST('/api/v1/use-cases/{use_case_id}/versions/{version}/change', { params: { path: { use_case_id: useCaseId, version } } })),
    ...keep,
  })
}

/** Use react/react (ADR 0065, amended 18 Dec 2026): opens a change that reads each moved repository by its new name, which goes live only through Deploy to live. */
export function useNewNames(useCaseId: string) {
  const client = useApiClient()
  const keep = useKeepChange(useCaseId)
  return useMutation({
    mutationFn: async () => unwrap(await client.POST('/api/v1/use-cases/{use_case_id}/repository-renames', { params: { path: { use_case_id: useCaseId } } })),
    ...keep,
  })
}

type Press = 'done' | 'deploy' | 'discard' | 'fix' | 'practice'

/** Done, Deploy to live, Discard, Fix it for me and Try again on practice systems on one change. */
export function useChangePress(useCaseId: string, changeId: string) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation({
    mutationFn: async (press: Press) => {
      const params = { params: { path: { change_id: changeId } } }
      switch (press) {
        case 'done':
          return unwrap(await client.POST('/api/v1/changes/{change_id}/done', params))
        case 'deploy':
          return unwrap(await client.POST('/api/v1/changes/{change_id}/deploy', params))
        case 'discard':
          return unwrap(await client.POST('/api/v1/changes/{change_id}/discard', params))
        case 'fix':
          return unwrap(await client.POST('/api/v1/changes/{change_id}/refinements', params))
        case 'practice':
          return unwrap(await client.POST('/api/v1/changes/{change_id}/simulation', params))
      }
    },
    ...keepChangePressOptions(queryClient, user, useCaseId),
  })
}
