import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { ApiError, unwrap } from './client'
import { pressedAs, useApiClient, useCacheScope } from './context'
import type { ReplyIn, TeamRequestView } from './types'

export const requestKey = (user: string, requestId: string) => ['team-request', user, requestId] as const

export const teamRequestsKey = (user: string) => ['team-requests', user] as const

/** Every request for the team, the newest first, as any Operator or Approver may read them. */
export function useTeamRequests() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: teamRequestsKey(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/team-requests')).requests,
  })
}

export function useTeamRequest(requestId: string) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: requestKey(user, requestId),
    queryFn: async () => unwrap(await client.GET('/api/v1/team-requests/{request_id}', { params: { path: { request_id: requestId } } })),
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 2,
  })
}

/**
 * What a reply or a mark as read answered is the request now, kept for whoever pressed (`pressedAs`), so an answer that lands after a
 * switch of account or Act as never reaches the new identity's cache. Home and the list are read again with it.
 */
export function keepRequestOptions(queryClient: QueryClient, user: string, requestId: string) {
  return {
    ...pressedAs(user),
    onSuccess: (view: TeamRequestView, _variables?: unknown, pressed: string = user) => queryClient.setQueryData(requestKey(pressed, requestId), view),
    onSettled: () => Promise.all(['home', 'team-requests'].map((key) => queryClient.invalidateQueries({ queryKey: [key] }))),
  }
}

/** A reply changes Following up, Team requests and, for the asker, Needs you, so Home and the list are read again with the request. */
export function useReplyToRequest(requestId: string) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation({
    mutationFn: async (reply: ReplyIn) =>
      unwrap(await client.POST('/api/v1/team-requests/{request_id}/replies', { params: { path: { request_id: requestId } }, body: reply })),
    ...keepRequestOptions(queryClient, user, requestId),
  })
}

/** The asker has read the replies up to `through`. Home is read again so the request leaves Needs you and the count drops. */
export function useMarkRequestSeen(requestId: string) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation({
    mutationFn: async (through: string) =>
      unwrap(await client.POST('/api/v1/team-requests/{request_id}/seen', { params: { path: { request_id: requestId } }, body: { through } })),
    ...keepRequestOptions(queryClient, user, requestId),
  })
}
