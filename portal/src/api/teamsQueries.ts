import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { unwrap } from './client'
import { useApiClient, useCacheScope } from './context'
import type { PostsKind, TeamsPostIn } from './types'

export const teamsPostsKey = (user: string) => ['teams-posts', user] as const

/** Where approval requests, Tell posts and team requests go (ADR 0063). It never holds an address. */
export function useTeamsPosts() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: teamsPostsKey(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/settings/teams')),
  })
}

/** A save or Disconnect changes where cards go, Teams health, the workflows a new Tell flow paused, and Home's Needs you. */
const settle = (queryClient: QueryClient) => () =>
  Promise.all(['teams-posts', 'connections', 'capabilities', 'home', 'use-cases'].map((key) => queryClient.invalidateQueries({ queryKey: [key] })))

export function useSaveTeamsPost(kind: PostsKind) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: TeamsPostIn) => unwrap(await client.PUT('/api/v1/settings/teams/{kind}', { params: { path: { kind } }, body })),
    onSettled: settle(queryClient),
  })
}

export function useDisconnectTeamsPost(kind: PostsKind) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async () => unwrap(await client.DELETE('/api/v1/settings/teams/{kind}', { params: { path: { kind } } })),
    onSettled: settle(queryClient),
  })
}
