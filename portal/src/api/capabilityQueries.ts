import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { unwrap } from './client'
import { useApiClient, useCacheScope } from './context'
import type { ConnectionId, SystemId } from './types'

export const capabilitiesKey = (user: string) => ['capabilities', user] as const
export const systemsKey = (user: string) => ['systems', user] as const
export const connectionsKey = (user: string) => ['connections', user] as const

/** The one registry of what the platform can do. Every screen reads each capability's state from here. */
export function useCapabilities() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: capabilitiesKey(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/capabilities')),
  })
}

export function useConnections() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: connectionsKey(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/settings/connections')),
  })
}

/** A check only reads the system. What it found changes the connection, what depends on it, and Home's Needs you, so all are read again. */
export function useCheckConnection(connectionId: ConnectionId) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async () =>
      unwrap(await client.POST('/api/v1/settings/connections/{connection}/check', { params: { path: { connection: connectionId } } })),
    onSettled: () => Promise.all(['connections', 'capabilities', 'home'].map((key) => queryClient.invalidateQueries({ queryKey: [key] }))),
  })
}

export function useSystems() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: systemsKey(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/settings/systems')),
  })
}

/** What n8n says the system needs. Read when the form opens, so a changed n8n shows up, and never kept for later. */
export function useSystemForm(system: SystemId) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: ['system-form', user, system],
    queryFn: async () => unwrap(await client.GET('/api/v1/settings/systems/{system}/form', { params: { path: { system } } })),
    retry: false,
  })
}

const settle = (queryClient: ReturnType<typeof useQueryClient>) => () =>
  Promise.all(['systems', 'home'].map((key) => queryClient.invalidateQueries({ queryKey: [key] })))

/** The one save. n8n tests the key first, so a save that comes back saved has passed, or n8n has no test for the system. */
export function useSaveSystem(system: SystemId) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (fields: Record<string, string | number | boolean>) =>
      unwrap(await client.PUT('/api/v1/settings/systems/{system}', { params: { path: { system } }, body: { fields } })),
    onSettled: settle(queryClient),
  })
}

export function useCheckSystem(system: SystemId) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async () => unwrap(await client.POST('/api/v1/settings/systems/{system}/check', { params: { path: { system } } })),
    onSettled: settle(queryClient),
  })
}
