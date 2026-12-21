import { useEffect } from 'react'
import { queryOptions, skipToken, useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { unwrap, type ApiClient } from './client'
import { pressedAs, useApiClient, useCacheScope } from './context'
import { keys } from './queries'
import type { CreateAgentUseCase, RepublishIn, RunBlocksView, ScheduleIn, UseCaseCreated, UseCaseSimulationView, UseCaseView, VersionView, WatchlistView, WorkflowScheduleSave } from './types'

type Move = 'pause' | 'resume' | 'restore' | 'put-back'

function post(client: ApiClient, move: Move, useCaseId: string) {
  const params = { params: { path: { use_case_id: useCaseId } } }
  switch (move) {
    case 'pause':
      return client.POST('/api/v1/use-cases/{use_case_id}/pause', params)
    case 'resume':
      return client.POST('/api/v1/use-cases/{use_case_id}/resume', params)
    case 'restore':
      return client.POST('/api/v1/use-cases/{use_case_id}/restore', params)
    case 'put-back':
      return client.POST('/api/v1/use-cases/{use_case_id}/put-back', params)
  }
}

const platformOrder = (a: UseCaseView, b: UseCaseView) => b.created_at.localeCompare(a.created_at) || b.use_case_id.localeCompare(a.use_case_id)

export function withView(list: readonly UseCaseView[], view: UseCaseView): UseCaseView[] {
  return [...list.filter((item) => item.use_case_id !== view.use_case_id), view].sort(platformOrder)
}

function changeList(queryClient: QueryClient, user: string, change: (list: UseCaseView[]) => UseCaseView[]): void {
  queryClient.setQueryData<UseCaseView[]>(keys.useCases(user), (list) => (list ? change(list) : list))
}

function rereadWorkflowsAndWatchlist(queryClient: QueryClient): void {
  for (const key of ['use-cases', 'watchlist']) void queryClient.invalidateQueries({ queryKey: [key] })
}

/** The view the platform answered a change with: held for the page, put in the list, and the lists read again. */
export function applySavedView(queryClient: QueryClient, user: string, view: UseCaseView): void {
  queryClient.setQueryData(keys.useCase(user, view.use_case_id), view)
  // A new schedule lays the workflow out again, so its Check reads the new version's try.
  void queryClient.invalidateQueries({ queryKey: keys.useCaseSimulation(user, view.use_case_id) })
  changeList(queryClient, user, (list) => withView(list, view))
  rereadWorkflowsAndWatchlist(queryClient)
}

function markStaleWithoutReading(queryClient: QueryClient, queryKey: readonly unknown[]): void {
  void queryClient.invalidateQueries({ queryKey, refetchType: 'none' })
}

/** The workflow read again for `user`, and the lists for everyone. */
export function rereadWorkflow(queryClient: QueryClient, user: string, useCaseId: string): void {
  void queryClient.invalidateQueries({ queryKey: keys.useCase(user, useCaseId) })
  rereadWorkflowsAndWatchlist(queryClient)
}

export function useRereadWorkflow(): (useCaseId: string) => void {
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return (useCaseId) => rereadWorkflow(queryClient, user, useCaseId)
}

/**
 * The view the platform answered Pause, Resume, Restore or Put back with: held for the page, put in the list, and the lists read again.
 * The sandbox change's words end with what runs meanwhile, which the move changed, so they are read again too.
 */
export function applyMovedView(queryClient: QueryClient, user: string, view: UseCaseView): void {
  queryClient.setQueryData(keys.useCase(user, view.use_case_id), view)
  void queryClient.invalidateQueries({ queryKey: keys.useCaseChange(user, view.use_case_id) })
  changeList(queryClient, user, (list) => withView(list, view))
  rereadWorkflowsAndWatchlist(queryClient)
}

/**
 * Pause, Resume, Restore or Put back. Like every press on a workflow here, what it answered is kept for whoever pressed (`pressedAs`),
 * so an answer or a refusal that lands after a switch of account or Act as never reaches the new identity's cache. A direct call, as
 * in a test, is the press itself.
 */
export function moveWorkflowOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async ({ move, useCaseId }: { move: Move; useCaseId: string }) => unwrap(await post(client, move, useCaseId)),
    ...pressedAs(user),
    onSuccess: (view: UseCaseView, _move?: unknown, pressed: string = user) => applyMovedView(queryClient, pressed, view),
  }
}

export function useMoveWorkflow() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(moveWorkflowOptions(client, queryClient, user))
}

export function deleteWorkflowOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async (useCaseId: string) =>
      unwrap(await client.DELETE('/api/v1/use-cases/{use_case_id}', { params: { path: { use_case_id: useCaseId } } })),
    ...pressedAs(user),
    onSuccess: (deleted: { readonly use_case_id: string }, _useCaseId?: unknown, pressed: string = user) => {
      changeList(queryClient, pressed, (list) => list.filter((item) => item.use_case_id !== deleted.use_case_id))
      markStaleWithoutReading(queryClient, keys.useCase(pressed, deleted.use_case_id))
      rereadWorkflowsAndWatchlist(queryClient)
    },
  }
}

export function useDeleteWorkflow() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(deleteWorkflowOptions(client, queryClient, user))
}

/**
 * Saving makes the caller the schedule owner, which lifts a hold, and a new schedule publishes a new version. The view that comes back
 * says both. A save from a version no longer in use is a 409, and nothing is saved.
 */
export function saveScheduleOptions(client: ApiClient, queryClient: QueryClient, user: string, useCaseId: string) {
  return {
    mutationFn: async (body: WorkflowScheduleSave) =>
      unwrap(await client.PUT('/api/v1/use-cases/{use_case_id}/schedule', { params: { path: { use_case_id: useCaseId } }, body: { ...body, via: 'page' } })),
    ...pressedAs(user),
    onSuccess: (view: UseCaseView, _body?: unknown, pressed: string = user) => applySavedView(queryClient, pressed, view),
  }
}

/** The workflow and the list read again, so a card that changed it, or failed to, shows what the platform holds now. */
export function rereadChanged(queryClient: QueryClient, user: string, useCaseId: string): void {
  void queryClient.invalidateQueries({ queryKey: keys.useCase(user, useCaseId) })
  void queryClient.invalidateQueries({ queryKey: keys.useCases(user) })
}

interface ScheduleChange {
  readonly useCaseId: string
  readonly schedule: ScheduleIn
  /** The version the card read, so a save over a teammate's later change is refused. */
  readonly known: number
}

interface WorkflowScheduleChange extends ScheduleChange {
  /** The schedule the card read, sent with its version: a draft keeps its version while its schedule changes. */
  readonly seen: ScheduleIn | null
}

/** What a save from the chat answered: the workflow as it is now, and its newest version, which says who published it. */
export interface ChatSaved {
  readonly view: UseCaseView
  readonly newest: VersionView | undefined
}

/**
 * The edit card's Save: the page's route, marked as a change from the chat. The route answers with the running version even
 * when it published none, so the newest version is read too. A failed read leaves it unknown, and the save still stands.
 */
export function chatScheduleOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async ({ useCaseId, schedule, known, seen }: WorkflowScheduleChange): Promise<ChatSaved> => {
      const path = { params: { path: { use_case_id: useCaseId } } }
      const view = unwrap(await client.PUT('/api/v1/use-cases/{use_case_id}/schedule', { ...path, body: { ...schedule, via: 'chat', expected_version: known, expected_schedule: seen } }))
      const versions = await client.GET('/api/v1/use-cases/{use_case_id}/versions', path).catch(() => null)
      return { view, newest: versions?.data?.versions[0] }
    },
    ...pressedAs(user),
    onSuccess: ({ view }: ChatSaved, _change?: unknown, pressed: string = user) => applySavedView(queryClient, pressed, view),
    onSettled: (_saved: unknown, _error: unknown, { useCaseId }: ScheduleChange, pressed: string = user) => rereadChanged(queryClient, pressed, useCaseId),
  }
}

/** The edit card's Save for the Software watchlist, through the watchlist's own route, which keeps no versions. */
export function chatWatchlistOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async ({ schedule, known }: ScheduleChange) => unwrap(await client.PUT('/api/v1/watchlist/schedule', { body: { ...schedule, expected_version: known } })),
    ...pressedAs(user),
    onSuccess: (view: WatchlistView, _change?: unknown, pressed: string = user) => queryClient.setQueryData(keys.watchlist(pressed), view),
    onSettled: (_saved: unknown, _error: unknown, { useCaseId }: ScheduleChange, pressed: string = user) => rereadChanged(queryClient, pressed, useCaseId),
  }
}

/** The edit card's Undo: publishes the schedule from before `version` again. A later version makes it a 409, and nothing is published. */
export function undoOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async ({ useCaseId, version }: { useCaseId: string; version: number }) =>
      unwrap(await client.POST('/api/v1/use-cases/{use_case_id}/versions/{version}/undo', { params: { path: { use_case_id: useCaseId, version } }, body: { via: 'chat' } })),
    ...pressedAs(user),
    onSuccess: (view: UseCaseView, _undo?: unknown, pressed: string = user) => applySavedView(queryClient, pressed, view),
    onSettled: (_view: unknown, _error: unknown, { useCaseId }: { useCaseId: string }, pressed: string = user) => rereadChanged(queryClient, pressed, useCaseId),
  }
}

/** What a roll back or a put-back of the yes asks: who saw which version in use, and where in the Portal it was pressed. */
export interface Republish {
  readonly useCaseId: string
  readonly inUse: number
  readonly via: RepublishIn['via']
}

/** The workflow, its versions and Home read again, so every place that says what is in use says the new version. */
function rereadAfterRepublish(queryClient: QueryClient, user: string, useCaseId: string): void {
  void queryClient.invalidateQueries({ queryKey: keys.useCase(user, useCaseId) })
  void queryClient.invalidateQueries({ queryKey: ['versions', user, useCaseId] })
  void queryClient.invalidateQueries({ queryKey: ['home'] })
  void queryClient.invalidateQueries({ queryKey: keys.useCases(user) })
}

/** Rolls back to `version`: the platform publishes it again as a new version, and answers 409 when another version is in use by now. */
export function rollbackOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async ({ useCaseId, version, inUse, via }: Republish & { version: number }) =>
      unwrap(await client.POST('/api/v1/use-cases/{use_case_id}/versions/{version}/rollback', { params: { path: { use_case_id: useCaseId, version } }, body: { via, in_use: inUse } })),
    ...pressedAs(user),
    onSuccess: (view: UseCaseView, _republish?: unknown, pressed: string = user) => applySavedView(queryClient, pressed, view),
    onSettled: (_view: unknown, _error: unknown, { useCaseId }: Republish, pressed: string = user) => rereadAfterRepublish(queryClient, pressed, useCaseId),
  }
}

export function useRollback() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(rollbackOptions(client, queryClient, user))
}

/** Asks the platform to look in n8n now. The answer is never shown: a failure only means the minute's own sweep finds it. */
export async function sweepNow(client: ApiClient, queryClient: QueryClient, useCaseId?: string): Promise<void> {
  try {
    await client.POST('/api/v1/n8n/sweep', useCaseId === undefined ? {} : { params: { query: { use_case_id: useCaseId } } })
    void queryClient.invalidateQueries({ queryKey: ['home'] })
    if (useCaseId !== undefined) void queryClient.invalidateQueries({ queryKey: ['use-case'] })
  } catch {
    // The sweep runs every minute on its own.
  }
}

/**
 * For an Operator, looks in n8n when the window regains focus or the tab becomes visible, so a workflow changed outside the platform
 * shows as turned off without the minute's wait (ADR 0058, decision 5). The platform looks at most once every few seconds, so a burst
 * of focus events costs one look.
 */
export function useSweepOnFocus(enabled: boolean, useCaseId?: string): void {
  const client = useApiClient()
  const queryClient = useQueryClient()
  useEffect(() => {
    if (!enabled) return
    const look = () => {
      if (document.visibilityState === 'visible') void sweepNow(client, queryClient, useCaseId)
    }
    window.addEventListener('focus', look)
    document.addEventListener('visibilitychange', look)
    return () => {
      window.removeEventListener('focus', look)
      document.removeEventListener('visibilitychange', look)
    }
  }, [enabled, client, queryClient, useCaseId])
}

export function useChatScheduleChange() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(chatScheduleOptions(client, queryClient, user))
}

export function useChatWatchlistSchedule() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(chatWatchlistOptions(client, queryClient, user))
}

export function useUndoVersion() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(undoOptions(client, queryClient, user))
}

export function useSaveWorkflowSchedule(useCaseId: string) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(saveScheduleOptions(client, queryClient, user, useCaseId))
}

/** How often an open page reads the versions again, as often as its Recent runs, so a change that goes live shows as the one in use without a reload. */
export const VERSIONS_REFRESH_MS = 15_000

/** The versions list's query: it reads again on its own while a page shows it, and at once when the workflow's version moves. */
export function versionsQuery(client: ApiClient, user: string, useCaseId: string, version: number) {
  return queryOptions({
    queryKey: keys.versions(user, useCaseId, version),
    queryFn: async () =>
      unwrap(await client.GET('/api/v1/use-cases/{use_case_id}/versions', { params: { path: { use_case_id: useCaseId } } })).versions,
    enabled: version > 1,
    refetchInterval: VERSIONS_REFRESH_MS,
    placeholderData: (before: VersionView[] | undefined) => before,
  })
}

/** The versions of the workflow as it is at `version`. A workflow at version 1 has no list to show, so nothing is read. */
export function useVersions(useCaseId: string, version: number) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery(versionsQuery(client, user, useCaseId, version))
}

/**
 * What Set up made, held for the set-up card and the build panel: the platform's answer with its build log, blocks and Approval steps,
 * and when it came, which the log's replay counts from. Only the card writes it. The panel reads it.
 */
export interface SetUp {
  readonly created: UseCaseCreated
  readonly at: number
}

export function holdSetUp(queryClient: QueryClient, user: string, created: UseCaseCreated, at: number): void {
  queryClient.setQueryData<SetUp>(keys.setUp(user, created.use_case_id), { created, at })
}

/** What one press of Set up came to: the workflow it made as a draft, or why the platform refused it. */
export type Made =
  | { readonly kind: 'built'; readonly useCaseId: string; readonly draftKept: boolean; readonly newAgents: readonly string[] }
  | { readonly kind: 'refused'; readonly said: readonly string[] }

/** Kept under the press's own key, so a card drawn again while the platform answered still settles. */
export function madeBySetUp(queryClient: QueryClient, user: string, press: string, made: Made): void {
  queryClient.setQueryData<Made>(keys.made(user, press), made)
}

export function useMadeBySetUp(press: string | null): { readonly made: Made | undefined; readonly keep: (press: string, made: Made) => void } {
  const queryClient = useQueryClient()
  const user = useCacheScope()
  const made = useQuery<Made>({ queryKey: keys.made(user, press ?? ''), queryFn: skipToken, staleTime: Infinity, gcTime: Infinity, enabled: press !== null }).data
  return { made: press === null ? undefined : made, keep: (key, value) => madeBySetUp(queryClient, user, key, value) }
}

/** Set up makes a Draft the platform keeps, with nothing in its n8n yet: only Deploy to live puts it there (ADR 0061). */
export function setUpOffOptions(client: ApiClient, queryClient: QueryClient, user: string, now: () => number = Date.now) {
  return {
    mutationFn: async (body: CreateAgentUseCase) => unwrap(await client.POST('/api/v1/agent-use-cases', { body })),
    ...pressedAs(user),
    onSuccess: (created: UseCaseCreated, _body?: unknown, pressed: string = user) => {
      holdSetUp(queryClient, pressed, created, now())
      rereadWorkflowsAndWatchlist(queryClient)
    },
  }
}

export function useSetUpOff() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(setUpOffOptions(client, queryClient, user))
}

/** The set-up as the card holds it. Nothing is read from the platform: the build log comes only with Set up's answer. */
export function useSetUp(useCaseId: string): SetUp | undefined {
  const user = useCacheScope()
  return useQuery<SetUp>({ queryKey: keys.setUp(user, useCaseId), queryFn: skipToken, staleTime: Infinity, gcTime: Infinity }).data
}

/** The workflow as n8n holds the version in use. Only people with n8n access may read it. */
export function useUseCaseInN8n(useCaseId: string, { enabled, poll }: { readonly enabled: boolean; readonly poll?: number }) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.useCaseInN8n(user, useCaseId),
    queryFn: async () => unwrap(await client.GET('/api/v1/use-cases/{use_case_id}/n8n', { params: { path: { use_case_id: useCaseId } } })),
    enabled,
    refetchInterval: poll ?? false,
  })
}

/** n8n's own record of an ended run can come a moment after the run's last event, so it is asked for a few times more. */
const RECORD_TRIES = 5
const RECORD_EVERY_MS = 3_000

/**
 * Which of a run's blocks ran, for the steps everyone reads, at the run's last event. Once the run ended it is read again a few times
 * until n8n's own record is in. Off for a run on the shared run workflow, whose steps are its agents.
 */
export function runBlocksOptions(client: ApiClient, user: string, run: BlocksRead | null) {
  return queryOptions({
    queryKey: keys.runBlocks(user, run?.runId ?? '', run?.seq ?? 0),
    queryFn: run ? async () => unwrap(await client.GET('/api/v1/runs/{run_id}/blocks', { params: { path: { run_id: run.runId } } })) : skipToken,
    placeholderData: (before: RunBlocksView | undefined) => before,
    refetchInterval: (query) => (run?.ended && query.state.data?.from_n8n === false && query.state.dataUpdateCount < RECORD_TRIES ? RECORD_EVERY_MS : false),
    retry: false,
  })
}

/** Which run to read the blocks of, and at which event: a new event the page reads at is a new read. */
export interface BlocksRead {
  readonly runId: string
  readonly seq: number
  readonly ended: boolean
}

export function useRunBlocks(run: BlocksRead | null) {
  return useQuery(runBlocksOptions(useApiClient(), useCacheScope(), run))
}

/** Asks the platform to look in n8n for this workflow now, once, as its In n8n tab opens (ENGINE-PLAN section 1, row 5). */
export function useSweepOnOpen(useCaseId: string): void {
  const client = useApiClient()
  const queryClient = useQueryClient()
  useEffect(() => {
    void sweepNow(client, queryClient, useCaseId)
  }, [client, queryClient, useCaseId])
}

const SIMULATION_POLL_MS = 2000

/**
 * The Check of a workflow the Planner built from our blocks: its current version tried on practice systems (ADR 0054). The try
 * starts where the safety checker grades the version, never on this read, and it is read again every couple of seconds while it runs.
 */
export function useUseCaseSimulation(useCaseId: string) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.useCaseSimulation(user, useCaseId),
    queryFn: async () => unwrap(await client.GET('/api/v1/use-cases/{use_case_id}/simulation', { params: { path: { use_case_id: useCaseId } } })),
    refetchInterval: (query) => (query.state.data?.simulation?.state === 'running' ? SIMULATION_POLL_MS : false),
    enabled: useCaseId !== '',
  })
}

/** Tries the current version on practice systems again, once it was never tried, its last try wasn't run or it didn't finish. */
export function simulateAgainOptions(client: ApiClient, queryClient: QueryClient, user: string, useCaseId: string) {
  return {
    mutationFn: async (version: number) =>
      unwrap(await client.POST('/api/v1/use-cases/{use_case_id}/simulation', { params: { path: { use_case_id: useCaseId } }, body: { version } })),
    ...pressedAs(user),
    onSuccess: (view: UseCaseSimulationView, _version?: unknown, pressed: string = user) => queryClient.setQueryData(keys.useCaseSimulation(pressed, useCaseId), view),
  }
}

export function useUseCaseSimulateAgain(useCaseId: string) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(simulateAgainOptions(client, queryClient, user, useCaseId))
}
