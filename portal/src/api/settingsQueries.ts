import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { unwrap, type ApiClient } from './client'
import { pressedAs, useApiClient, useCacheScope } from './context'
import { useCapabilities } from './plannerQueries'
import type { AddPersonIn, ApprovalChoiceIn, ConfirmationDecisionIn, ChangeableDefault, RemindAfter, TeamDefaultsOut } from './types'

export const settingsKeys = {
  people: (user: string) => ['people', user] as const,
  confirmations: (user: string) => ['confirmations', user] as const,
  myN8n: (user: string) => ['my-n8n', user] as const,
  n8nLogin: (user: string) => ['n8n-login', user] as const,
  history: (user: string) => ['settings-history', user] as const,
  approval: (user: string) => ['approval-control', user] as const,
  nobodyAnswers: (user: string) => ['nobody-answers', user] as const,
  teamDefaults: (user: string) => ['team-defaults', user] as const,
  aiUsage: (user: string, month: string | null) => ['ai-usage', user, month] as const,
}

export function usePeopleList(options?: { readonly staleTime?: number; readonly enabled?: boolean }) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: settingsKeys.people(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/people')).people,
    staleTime: options?.staleTime ?? 0,
    enabled: options?.enabled ?? true,
  })
}

export function useConfirmations() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: settingsKeys.confirmations(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/confirmations')).confirmations,
  })
}

export function useSettingsHistory() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: settingsKeys.history(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/settings/history')).changes,
  })
}

function refreshPeople(queryClient: QueryClient): Promise<unknown> {
  return Promise.all(
    ['people', 'confirmations', 'settings-history', 'me', 'approval-control', 'nobody-answers', 'model-settings', 'home'].map((key) =>
      queryClient.invalidateQueries({ queryKey: [key] }),
    ),
  )
}

export function useAddPerson() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: AddPersonIn) => unwrap(await client.POST('/api/v1/people', { body })),
    onSettled: () => refreshPeople(queryClient),
  })
}

interface OperatorChange {
  personId: string
  operator: boolean
}

export function useSetOperator() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ personId, operator }: OperatorChange) =>
      unwrap(
        await client.PUT('/api/v1/people/{person_id}/operator', {
          params: { path: { person_id: personId } },
          body: { operator },
        }),
      ),
    onSettled: () => refreshPeople(queryClient),
  })
}

export async function sendN8nAccess(client: ApiClient, personId: string, n8nAccess: boolean) {
  return unwrap(
    await client.PUT('/api/v1/people/{person_id}/n8n-access', {
      params: { path: { person_id: personId } },
      body: { n8n_access: n8nAccess },
    }),
  )
}

export function useSetN8nAccess() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ personId, n8nAccess }: { personId: string; n8nAccess: boolean }) => sendN8nAccess(client, personId, n8nAccess),
    onSettled: () => refreshPeople(queryClient),
  })
}

export function useMyN8n(enabled: boolean) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: settingsKeys.myN8n(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/me/n8n')),
    enabled,
    staleTime: 0,
    gcTime: 0,
  })
}

const N8N_LOGIN_FRESH_MS = 60_000

/**
 * The n8n login under an Open in n8n button, from the n8n-only `/me/n8n`, so no other page waits on n8n. It has its own short
 * freshness, unlike `useMyN8n`, which Settings reads again each time. Many buttons on a page share one request, and a read that
 * fails or is still on its way gives no login, so the line is simply not drawn.
 */
export function useN8nLogin() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: settingsKeys.n8nLogin(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/me/n8n')).login,
    staleTime: N8N_LOGIN_FRESH_MS,
    retry: false,
    refetchOnWindowFocus: false,
  }).data
}

interface RoleChange {
  personId: string
  role: 'approver' | 'admin'
  on: boolean
}

/**
 * Gives or ends someone's Approver or Admin role. Giving one, and any change to your own roles, waits for a second Admin,
 * so the person comes back with the change in `pending_roles` (ADR 0069, section 3).
 */
export function useChangeRole() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ personId, role, on }: RoleChange) => {
      const params = { path: { person_id: personId } }
      if (role === 'approver') {
        return unwrap(on ? await client.POST('/api/v1/people/{person_id}/approver', { params }) : await client.DELETE('/api/v1/people/{person_id}/approver', { params }))
      }
      return unwrap(on ? await client.POST('/api/v1/people/{person_id}/admin', { params }) : await client.DELETE('/api/v1/people/{person_id}/admin', { params }))
    },
    onSettled: () => refreshPeople(queryClient),
  })
}

interface ConfirmationDecision extends ConfirmationDecisionIn {
  confirmationId: string
}

export function useDecideConfirmation() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ confirmationId, verdict, digest }: ConfirmationDecision) =>
      unwrap(
        await client.POST('/api/v1/confirmations/{confirmation_id}/decisions', {
          params: { path: { confirmation_id: confirmationId } },
          body: { verdict, digest },
        }),
      ),
    onSettled: () => refreshPeople(queryClient),
  })
}

/** The registry's one answer on whether the approval control is built. The tab and the banner both ask it, so neither shows what is not there. */
export const approvalControlReady = (capabilities: readonly { readonly id: string; readonly state: string }[] | undefined) =>
  capabilities?.some((capability) => capability.id === 'approval.switch' && capability.state === 'ready') === true

export function useApprovalControlReady({ enabled = true }: { enabled?: boolean } = {}): boolean {
  return approvalControlReady(useCapabilities({ enabled }).data?.capabilities)
}

/**
 * The same answer, with not known yet as its own state: null while the registry is being read or its read failed, so a page waits or
 * offers Try again instead of acting as if the control were missing (review F02).
 */
export function useApprovalControlKnown(): { readonly ready: boolean | null; readonly failed: boolean; readonly error: unknown; readonly retry: () => void } {
  const read = useCapabilities()
  const ready = read.data === undefined ? null : approvalControlReady(read.data.capabilities)
  return { ready, failed: read.data === undefined && read.isError, error: read.error, retry: () => void read.refetch() }
}

export function useApprovalControl() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: settingsKeys.approval(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/settings/approval')),
    staleTime: 0,
  })
}

export async function sendApproval(client: ApiClient, body: ApprovalChoiceIn) {
  return unwrap(await client.PUT('/api/v1/settings/approval', { body }))
}

export function useSetApproval() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ApprovalChoiceIn) => sendApproval(client, body),
    onSuccess: () =>
      Promise.all(['approval-control', 'settings-history', 'me', 'confirmations', 'home'].map((key) => queryClient.invalidateQueries({ queryKey: [key] }))),
  })
}

export function useNobodyAnswers() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: settingsKeys.nobodyAnswers(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/settings/unanswered')),
    staleTime: 0,
  })
}

const refreshNobodyAnswers = (queryClient: QueryClient): Promise<unknown> =>
  Promise.all(['nobody-answers', 'settings-history'].map((key) => queryClient.invalidateQueries({ queryKey: [key] })))

export function useSetRemindAfter() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (to: RemindAfter) => unwrap(await client.PUT('/api/v1/settings/unanswered/remind-after', { body: { remind_after: to } })),
    onSettled: () => refreshNobodyAnswers(queryClient),
  })
}

export function useSetBackup() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ personId, on }: { personId: string; on: boolean }) =>
      unwrap(await client.PUT('/api/v1/settings/unanswered/backups/{person_id}', { params: { path: { person_id: personId } }, body: { backup: on } })),
    onSettled: () => refreshNobodyAnswers(queryClient),
  })
}

const USAGE_FRESH_MS = 60_000

/**
 * The AI calls of a month, "2026-12", or of the month now. Only an Admin may ask. The platform reads Langfuse at most once a minute, so
 * the page asks no more often.
 */
export function useAiUsage(month: string | null) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: settingsKeys.aiUsage(user, month),
    queryFn: async () => unwrap(await client.GET('/api/v1/settings/ai-usage', { params: { query: month === null ? {} : { month } } })),
    // A month Langfuse didn't give is asked for again at the next visit.
    staleTime: (query) => (query.state.data?.state === 'counted' ? USAGE_FRESH_MS : 0),
    retry: false,
    refetchOnWindowFocus: false,
  })
}

export interface Days {
  readonly from: string
  readonly to: string
}

export async function fetchDecisionFile(client: ApiClient, days: Days): Promise<{ readonly name: string; readonly blob: Blob }> {
  const answered = await client.GET('/api/v1/settings/approval/records', { params: { query: { ...days } }, parseAs: 'blob' })
  const blob = unwrap(answered)
  const named = /filename="([^"]+)"/.exec(answered.response.headers.get('Content-Disposition') ?? '')?.[1]
  return { name: named ?? 'who-approved-what.csv', blob }
}

/** The browser saves the file under the platform's name for it, which the mutation answers with. */
export function useDownloadDecisions() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (days: Days) => {
      const { name, blob } = await fetchDecisionFile(client, days)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = name
      link.click()
      setTimeout(() => URL.revokeObjectURL(url))
      return name
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['settings-history'] }),
  })
}

export function useTeamDefaults() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: settingsKeys.teamDefaults(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/settings/team-defaults')),
    staleTime: 0,
  })
}

export async function sendTeamDefault(client: ApiClient, key: ChangeableDefault, value: string | null) {
  return unwrap(await client.PUT('/api/v1/settings/team-defaults/{key}', { params: { path: { key } }, body: { value } }))
}

/**
 * A new default is what the Planner fills in on the next draft, so the answer is the list now. It is kept for whoever pressed
 * (`pressedAs`), so an answer that lands after a switch of account or Act as never reaches the new identity's cache.
 */
export function setTeamDefaultOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: ({ key, value }: { key: ChangeableDefault; value: string | null }) => sendTeamDefault(client, key, value),
    ...pressedAs(user),
    onSuccess: (view: TeamDefaultsOut, _variables?: unknown, pressed: string = user) => queryClient.setQueryData(settingsKeys.teamDefaults(pressed), view),
  }
}

export function useSetTeamDefault() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(setTeamDefaultOptions(client, queryClient, user))
}
