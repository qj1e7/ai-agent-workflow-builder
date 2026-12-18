import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo } from 'react'
import type { SignInCalls } from '../screens/settings/signIn'
import { unwrap } from './client'
import { useApiClient, useCacheScope } from './context'
import type { ConnectionId, SystemId, SystemIn } from './types'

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

/** The one save. The key is tested first, so a save that comes back saved has passed, or nothing could test it. */
export function useSaveSystem(system: SystemId) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: SystemIn) => unwrap(await client.PUT('/api/v1/settings/systems/{system}', { params: { path: { system } }, body })),
    onSettled: settle(queryClient),
  })
}

/** Removes the system's key (ADR 0080). It asks first: nothing is removed until it is called again with the yes of that answer. */
export function useRemoveSystem(system: SystemId) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (yes: string | null) => unwrap(await client.POST('/api/v1/settings/systems/{system}/remove', { params: { path: { system } }, body: { yes } })),
    // Not waited for, so the card that asked says it is removed before the new list takes the card away.
    onSuccess: ({ removed }) => {
      if (removed) void settle(queryClient)()
    },
  })
}

/** The calls of one sign-in (ADR 0071). Each answer may have changed the system, so the lists are read again. */
export function useSignInCalls(provider: string): SignInCalls {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMemo(() => {
    const params = { path: { provider } }
    const settled = <T>(answer: Promise<T>) => answer.finally(() => void settle(queryClient)())
    return {
      setApp: async (clientId, clientSecret) => {
        const set = unwrap(await client.PUT('/api/v1/settings/sign-in/{provider}/app', { params, body: { client_id: clientId, client_secret: clientSecret } }))
        await queryClient.invalidateQueries({ queryKey: ['system-form'] })
        return set
      },
      start: async (address, access) => unwrap(await client.POST('/api/v1/settings/sign-in/{provider}/start', { params, body: { address, access } })).address,
      finish: (state, code) => settled(client.POST('/api/v1/settings/sign-in/{provider}/finish', { params, body: { state, code } }).then(unwrap)),
      move: (state) => settled(client.POST('/api/v1/settings/sign-in/{provider}/move', { params, body: { state } }).then(unwrap)),
      cancel: async (state) => {
        await client.POST('/api/v1/settings/sign-in/{provider}/cancel', { params, body: { state } })
      },
    }
  }, [client, provider, queryClient])
}

export function useCheckSystem(system: SystemId) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async () => unwrap(await client.POST('/api/v1/settings/systems/{system}/check', { params: { path: { system } } })),
    onSettled: settle(queryClient),
  })
}
