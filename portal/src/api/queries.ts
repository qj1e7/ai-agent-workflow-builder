import { keepPreviousData, queryOptions, useMutation, useQueries, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { ApiError, unwrap, type ApiClient } from './client'
import { pressedAs, useApiClient, useCacheScope } from './context'
import type {
  AddSoftware,
  AddressDecisionIn,
  ApprovalView,
  CardDefinition,
  ConnectIn,
  CreateAgentUseCase,
  CreateUseCase,
  DecisionIn,
  EventPage,
  QuestionView,
  RefusalOut,
  RunState,
  RunView,
  SaveIn,
  ScheduleSaveIn,
  ToolList,
  TroubleshootingOut,
  WatchlistView,
} from './types'

export const POLL_MS = 3000

export const keys = {
  devUsers: () => ['dev-users'] as const,
  me: (user: string) => ['me', user] as const,
  /** Every run is under ['runs', user], so invalidating that reads each filtered list again too. */
  runs: (user: string, useCaseId?: string, states?: readonly string[]) => ['runs', user, useCaseId ?? null, states ?? null] as const,
  runsPage: (user: string, limit: number) => ['runs', user, 'page', limit] as const,
  run: (user: string, runId: string) => ['run', user, runId] as const,
  useCases: (user: string) => ['use-cases', user] as const,
  /** A run's events read as steps, for the board, the slim list and the workflow page. Under the run's own key, and per version (a state or the run's last event), so a run that moves on is read again. */
  runSteps: (user: string, runId: string, version: string | number) => ['run', user, runId, 'steps', version] as const,
  useCase: (user: string, useCaseId: string) => ['use-case', user, useCaseId] as const,
  /** Under the workflow's own key, so whatever reads the workflow again reads this again too. */
  useCaseInN8n: (user: string, useCaseId: string) => ['use-case', user, useCaseId, 'n8n'] as const,
  /** Under the workflow's own key, so whatever reads the workflow again reads its sandbox change again too. */
  useCaseChange: (user: string, useCaseId: string) => ['use-case', user, useCaseId, 'change'] as const,
  /** Under the workflow's own key, so a workflow read again, as after a new schedule, reads its Check's try again too. */
  useCaseSimulation: (user: string, useCaseId: string) => ['use-case', user, useCaseId, 'simulation'] as const,
  /** One per event of the run, so each new event reads the blocks' states again. */
  runBlocks: (user: string, runId: string, seq: number) => ['run', user, runId, 'blocks', seq] as const,
  versions: (user: string, useCaseId: string, version: number) => ['versions', user, useCaseId, version] as const,
  setUp: (user: string, useCaseId: string) => ['set-up', user, useCaseId] as const,
  made: (user: string, press: string) => ['set-up-made', user, press] as const,
  templates: () => ['templates'] as const,
  tools: () => ['tools'] as const,
  softwareFind: (user: string, name: string) => ['software-find', user, name] as const,
  placeChoices: (user: string, kind: string) => ['place-choices', user, kind] as const,
  agentCards: (user: string) => ['agent-cards', user] as const,
  approval: (user: string, approvalId: string) => ['approval', user, approvalId] as const,
  troubleshoot: (user: string, runId: string, attempt: number) => ['troubleshoot', user, runId, attempt] as const,
  whatChanged: (user: string, runId: string, attempt: number) => ['what-changed', user, runId, attempt] as const,
  teamsMessages: (user: string) => ['teams-messages', user] as const,
  jiraTickets: (user: string) => ['jira-tickets', user] as const,
  modelSettings: (user: string) => ['model-settings', user] as const,
  watchlist: (user: string) => ['watchlist', user] as const,
}

interface QueryOptions {
  /** true polls every POLL_MS; a number polls that often. */
  poll?: boolean | number
  enabled?: boolean
  /** How long a read stays fresh, so a window focus does not read it again. */
  staleTime?: number
}

function pollEvery(options: QueryOptions | undefined): number | false {
  if (typeof options?.poll === 'number') return options.poll
  return options?.poll ? POLL_MS : false
}

/** How often the shell reads who is signed in again, so a fact on it that another person changes (the approval control) shows without a reload. */
export const ME_REFRESH_MS = 15_000

export function useMe(enabled = true, refreshMs?: number) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.me(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/me')),
    staleTime: 60_000,
    refetchInterval: refreshMs ?? false,
    enabled,
  })
}

interface RunsOptions {
  /** true polls every POLL_MS; a number polls that often; a function picks the time from the runs last read. */
  poll?: boolean | number | ((runs: readonly RunView[] | undefined) => number | false)
  enabled?: boolean
  /** Only this workflow's runs. The API filters, so a page that needs a few runs doesn't read every run there is. */
  useCaseId?: string
  /** Only runs in these states. */
  states?: readonly RunState[]
}

/** GET /api/v1/runs, with only the filters given, so no filter reads every run. */
export async function fetchRuns(client: ApiClient, useCaseId?: string, states?: readonly RunState[]): Promise<RunView[]> {
  const query = { ...(useCaseId === undefined ? {} : { use_case_id: useCaseId }), ...(states === undefined ? {} : { state: [...states] }) }
  return unwrap(await client.GET('/api/v1/runs', { params: { query } })).runs
}

export function useRuns(options?: RunsOptions) {
  const client = useApiClient()
  const user = useCacheScope()
  const useCaseId = options?.useCaseId
  const states = options?.states === undefined ? undefined : [...options.states].sort()
  const poll = options?.poll
  return useQuery({
    queryKey: keys.runs(user, useCaseId, states),
    queryFn: () => fetchRuns(client, useCaseId, states),
    refetchInterval: typeof poll === 'function' ? (query) => poll(query.state.data) : pollEvery(poll === undefined ? undefined : { poll }),
    enabled: options?.enabled ?? true,
  })
}

export interface RunsPage {
  readonly runs: RunView[]
  /** Where the next, older page starts. Null when there is none. */
  readonly next: string | null
}

/** One page of GET /api/v1/runs, newest first: the first page, or the one after `before`. */
export async function fetchRunsPage(client: ApiClient, limit: number, before?: string): Promise<RunsPage> {
  const query = { limit, ...(before === undefined ? {} : { before }) }
  const page = unwrap(await client.GET('/api/v1/runs', { params: { query } }))
  return { runs: page.runs, next: page.next_cursor ?? null }
}

/** The newest page of every run. Its poll reads only that page, so an open Activity costs the same however long the history is. */
export function useNewestRuns(limit: number, poll: (runs: readonly RunView[] | undefined) => number | false) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.runsPage(user, limit),
    queryFn: () => fetchRunsPage(client, limit),
    refetchInterval: (query) => poll(query.state.data?.runs),
  })
}

export function useRun(runId: string, options?: QueryOptions) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.run(user, runId),
    queryFn: async () => unwrap(await client.GET('/api/v1/runs/{run_id}', { params: { path: { run_id: runId } } })),
    refetchInterval: pollEvery(options),
    enabled: runId !== '',
  })
}

export function useUseCases(options?: QueryOptions) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.useCases(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/use-cases')).use_cases,
    refetchInterval: pollEvery(options),
    enabled: options?.enabled ?? true,
  })
}

/**
 * Whether a read is still waiting for its first answer. A read that failed starts again each time another part of the page asks for it,
 * and `isLoading` says so every time. A page that goes back to Loading for that takes the part away and then brings it back, which asks
 * again, and so on without end.
 */
export const awaitsFirstAnswer = (query: { readonly isLoading: boolean; readonly isFetched: boolean }): boolean => query.isLoading && !query.isFetched

export function useUseCase(useCaseId: string, enabled = true, options?: Pick<QueryOptions, 'poll'>) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.useCase(user, useCaseId),
    queryFn: async () =>
      unwrap(await client.GET('/api/v1/use-cases/{use_case_id}', { params: { path: { use_case_id: useCaseId } } })),
    enabled: enabled && useCaseId !== '',
    refetchInterval: pollEvery(options),
  })
}

export function useTemplates() {
  const client = useApiClient()
  return useQuery({
    queryKey: keys.templates(),
    queryFn: async () => unwrap(await client.GET('/api/v1/templates')).templates,
    staleTime: Infinity,
  })
}

function useToolList<T>(select: (list: ToolList) => T) {
  const client = useApiClient()
  return useQuery({
    queryKey: keys.tools(),
    queryFn: async () => unwrap(await client.GET('/api/v1/tools')),
    staleTime: Infinity,
    select,
  })
}

export const useTools = () => useToolList((list) => list.tools)

/** The Jira projects the platform may write in, for the card's "Which Jira project should the ticket go in?". */
export const useJiraProjects = () => useToolList((list) => list.jira_projects)

export function useAgentCards() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.agentCards(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/agent-cards')).cards,
  })
}

/** The Planner's plan for a task. The platform answers 409 until an AI model is connected. */
export function usePlan() {
  const client = useApiClient()
  return useMutation({
    mutationFn: async (task: string) => unwrap(await client.POST('/api/v1/builder/plan', { body: { task } })),
  })
}

/** Checks a card as it is written. The key is the card itself, so the same card is never checked twice. */
export function useCheckCard(card: CardDefinition | null) {
  const client = useApiClient()
  return useQuery({
    queryKey: ['card-check', card] as const,
    queryFn: async () => unwrap(await client.POST('/api/v1/agent-cards/check', { body: card as CardDefinition })),
    enabled: card !== null,
    staleTime: Infinity,
    placeholderData: keepPreviousData,
  })
}

interface SaveCardInput {
  /** The card to write a next version of, or null for a new card. */
  cardId: string | null
  card: CardDefinition
}

export function useSaveCard() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ cardId, card }: SaveCardInput) =>
      cardId === null
        ? unwrap(await client.POST('/api/v1/agent-cards', { body: card }))
        : unwrap(await client.PUT('/api/v1/agent-cards/{card_id}', { params: { path: { card_id: cardId } }, body: card })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['agent-cards'] }),
  })
}

export function useCreateAgentUseCase() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: CreateAgentUseCase) => unwrap(await client.POST('/api/v1/agent-use-cases', { body })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['use-cases'] }),
  })
}

export function useCreateUseCase() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: CreateUseCase) => unwrap(await client.POST('/api/v1/use-cases', { body })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['use-cases'] }),
  })
}

interface StartRunInput {
  useCaseId: string
  idempotencyKey: string
  /** Only Do a test run sends it. */
  test?: boolean
}

export function useStartRun() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ useCaseId, idempotencyKey, test }: StartRunInput) =>
      unwrap(
        await client.POST('/api/v1/use-cases/{use_case_id}/runs', {
          params: { path: { use_case_id: useCaseId }, header: { 'Idempotency-Key': idempotencyKey } },
          ...(test ? { body: { test } } : {}),
        }),
      ),
    onSuccess: () => Promise.all(['runs', 'watchlist'].map((key) => queryClient.invalidateQueries({ queryKey: [key] }))),
  })
}

function decided(approval: ApprovalView | undefined): boolean {
  return approval !== undefined && approval.steps.every((step) => step.status === 'approved' || step.status === 'declined')
}

export function approvalQuery(client: ApiClient, user: string, approvalId: string, options?: QueryOptions) {
  return queryOptions({
    queryKey: keys.approval(user, approvalId),
    queryFn: async () =>
      unwrap(await client.GET('/api/v1/approvals/{approval_id}', { params: { path: { approval_id: approvalId } } })),
    refetchInterval: (query) => (decided(query.state.data) ? false : pollEvery(options)),
    enabled: options?.enabled ?? true,
  })
}

export function useApproval(approvalId: string, options?: QueryOptions) {
  return useQuery(approvalQuery(useApiClient(), useCacheScope(), approvalId, options))
}

/** The same cache entries as useApproval, one per id. */
export function useApprovals(approvalIds: readonly string[], options?: QueryOptions) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQueries({ queries: approvalIds.map((approvalId) => approvalQuery(client, user, approvalId, options)) })
}

function refreshAfterChange(queryClient: QueryClient): Promise<unknown> {
  return Promise.all(
    ['approval', 'run', 'runs', 'home', 'teams-messages', 'jira-tickets', 'watchlist'].map((key) =>
      queryClient.invalidateQueries({ queryKey: [key] }),
    ),
  )
}

export function useDecide(approvalId: string) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: DecisionIn) =>
      unwrap(
        await client.POST('/api/v1/approvals/{approval_id}/decisions', {
          params: { path: { approval_id: approvalId } },
          body,
        }),
      ),
    onSettled: () => refreshAfterChange(queryClient),
  })
}

/** The approval with this question in its place, so the thread shows it before the next read. */
export function withQuestion(approval: ApprovalView, question: QuestionView): ApprovalView {
  const known = approval.questions.some((kept) => kept.question_id === question.question_id)
  const questions = known ? approval.questions.map((kept) => (kept.question_id === question.question_id ? question : kept)) : [...approval.questions, question]
  return { ...approval, questions }
}

/** The question a press answered with goes in the thread of whoever pressed (`pressedAs`), so a switch of account or Act as never sees it. */
export function keepQuestionOptions(queryClient: QueryClient, user: string, approvalId: string) {
  return {
    ...pressedAs(user),
    onSuccess: (question: QuestionView, _input?: unknown, pressed: string = user) =>
      queryClient.setQueryData<ApprovalView>(keys.approval(pressed, approvalId), (old) => (old ? withQuestion(old, question) : old)),
    onSettled: () => Promise.all(['approval', 'home'].map((key) => queryClient.invalidateQueries({ queryKey: [key] }))),
  }
}

function useKeepQuestion(approvalId: string) {
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return keepQuestionOptions(queryClient, user, approvalId)
}

export interface AskInput {
  readonly text: string
  readonly idempotencyKey: string
}

export function useAskQuestion(approvalId: string) {
  const client = useApiClient()
  return useMutation({
    mutationFn: async ({ text, idempotencyKey }: AskInput) =>
      unwrap(
        await client.POST('/api/v1/approvals/{approval_id}/questions', {
          params: { path: { approval_id: approvalId }, header: { 'Idempotency-Key': idempotencyKey } },
          body: { text },
        }),
      ),
    ...useKeepQuestion(approvalId),
  })
}

export interface AnswerInput {
  readonly questionId: string
  readonly text: string
}

export function useAnswerQuestion(approvalId: string) {
  const client = useApiClient()
  return useMutation({
    mutationFn: async ({ questionId, text }: AnswerInput) =>
      unwrap(
        await client.POST('/api/v1/approvals/{approval_id}/questions/{question_id}/answer', {
          params: { path: { approval_id: approvalId, question_id: questionId } },
          body: { text },
        }),
      ),
    ...useKeepQuestion(approvalId),
  })
}

/** The platform refused a Retry because the run had already left its stop: someone retried it first. */
export class RetriedFirst extends Error {
  /** Whose retry came after the run's newest stop, or null when the run names nobody, as when a retry started in n8n took it on. */
  readonly by: string | null

  constructor(by: string | null) {
    super('Someone retried the run first.')
    this.by = by
  }
}

/** Only check on a person's request. Never reuse another run's answer or poll Jira in the background. */
export function useJiraStatus(runId: string) {
  const client = useApiClient()
  return useMutation({
    mutationFn: async () =>
      unwrap(await client.GET('/api/v1/runs/{run_id}/jira-status', { params: { path: { run_id: runId } }, cache: 'no-store' })),
    retry: false,
  })
}

export interface RetryAfter {
  readonly retried: () => void
  /** Called before the page reads the run again, which takes Retry away, so it runs even when Retry has already gone. */
  readonly retriedFirst: (by: string | null) => void
}

export function useRetry(runId: string, after: RetryAfter) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async () => {
      try {
        return unwrap(await client.POST('/api/v1/runs/{run_id}/retry', { params: { path: { run_id: runId } } }))
      } catch (error) {
        throw isConflict(error) ? await whyRetryConflicts(client, runId, error) : error
      }
    },
    onSuccess: after.retried,
    onError: (error) => {
      if (error instanceof RetriedFirst) after.retriedFirst(error.by)
    },
    onSettled: () => refreshAfterChange(queryClient),
  })
}

/**
 * A 409 means the run was not stopped any more, or that its stop can't be retried. Only the run says which. While it is still stopped,
 * or can't be read, the platform's own words stand.
 */
async function whyRetryConflicts(client: ApiClient, runId: string, refusal: unknown): Promise<unknown> {
  const [state, by] = await Promise.all([
    client.GET('/api/v1/runs/{run_id}', { params: { path: { run_id: runId } } }).then(
      (answer) => unwrap(answer).state,
      () => null,
    ),
    retriedSinceTheStop(client, runId),
  ])
  return state === null || state === 'failed' ? refusal : new RetriedFirst(by)
}

async function retriedSinceTheStop(client: ApiClient, runId: string): Promise<string | null> {
  try {
    const { events } = await fetchEventPage(client, runId)
    const retried = events.slice(events.findLastIndex((event) => event.kind === 'run_failed') + 1).find((event) => event.kind === 'run_retried')
    return retried?.actor.kind === 'user' ? retried.actor.id : null
  } catch {
    return null
  }
}

export const N8N_ENDS_POLL_MS = 3000

/** While n8n still runs a stopped run, the answers are read again, so Retry shows once n8n ends it. */
export function askAgainWhileN8nRuns(advice: TroubleshootingOut | undefined): number | false {
  return advice?.answers.next === 'wait' ? N8N_ENDS_POLL_MS : false
}

/** Keyed by attempt, so a second failure never shows the first one's cached advice. */
export function useTroubleshoot(runId: string, enabled: boolean, attempt: number) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.troubleshoot(user, runId, attempt),
    queryFn: async () =>
      unwrap(await client.GET('/api/v1/runs/{run_id}/troubleshoot', { params: { path: { run_id: runId } } })),
    refetchInterval: (query) => askAgainWhileN8nRuns(query.state.data),
    enabled,
  })
}

/** What changed since the run's workflow last worked. A stop's comparison never changes, so it is read once for each time the run stopped. */
export function useWhatChanged(runId: string, attempt: number) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.whatChanged(user, runId, attempt),
    queryFn: async () => unwrap(await client.GET('/api/v1/runs/{run_id}/what-changed', { params: { path: { run_id: runId } } })),
    staleTime: Infinity,
  })
}

export function useTeamsMessages(options?: QueryOptions) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.teamsMessages(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/teams-stub/messages')).messages,
    refetchInterval: pollEvery(options),
    enabled: options?.enabled ?? true,
  })
}

export function useMockJiraTickets(options?: QueryOptions) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.jiraTickets(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/mock-jira/tickets')).tickets,
    refetchInterval: pollEvery(options),
    enabled: options?.enabled ?? true,
    // The platform answers 404 when it serves no practice Jira, and asking again changes nothing.
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 3,
  })
}

export function invalidateAfterMarkDone(queryClient: QueryClient): Promise<unknown> {
  return Promise.all(['jira-tickets', 'watchlist'].map((key) => queryClient.invalidateQueries({ queryKey: [key] })))
}

/** Marks a practice Jira ticket Done. The watchlist then moves our version, so both refresh. */
export function useMarkDone() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (key: string) =>
      unwrap(await client.POST('/api/v1/mock-jira/tickets/{key}/done', { params: { path: { key } } })),
    onSettled: () => invalidateAfterMarkDone(queryClient),
  })
}

export function useWatchlist(options?: QueryOptions) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.watchlist(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/watchlist')).watchlist,
    refetchInterval: pollEvery(options),
    enabled: options?.enabled ?? true,
    ...(options?.staleTime === undefined ? {} : { staleTime: options.staleTime }),
  })
}

export function useFindSoftware() {
  const client = useApiClient()
  return useMutation({
    mutationFn: async (name: string) => unwrap(await client.POST('/api/v1/watchlist/find', { body: { name } })),
  })
}

/**
 * What the software finder says a plain name could mean, so the set-up card never asks the person to look a repository up. Only an
 * Operator may ask, and a name asked once is kept for the visit.
 */
export function useSoftwareFind(name: string | null, allowed: boolean) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.softwareFind(user, name ?? ''),
    queryFn: async () => unwrap(await client.POST('/api/v1/watchlist/find', { body: { name: name ?? '' } })),
    // Only an Operator may ask, so nobody else's card calls it.
    enabled: allowed && name !== null && name !== '',
    staleTime: Infinity,
    retry: false,
  })
}

/**
 * The places the key can reach, for a question that asks for one: the repositories, or the Confluence pages with their titles. Only an
 * Operator may ask. The platform keeps its own lookup for a short time, so a card read again doesn't ask the system again.
 */
export function usePlaceChoices(kind: 'github_repo' | 'confluence_page', allowed: boolean) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.placeChoices(user, kind),
    queryFn: async () => unwrap(await client.GET('/api/v1/place-choices/{kind}', { params: { path: { kind } } })),
    enabled: allowed,
    staleTime: 30_000,
    retry: false,
  })
}

/** A watched repository that moved or went missing is in Home's Needs you, so a change to the list reads Home again with the workflows. */
export function refreshAfterWatchlistChange(queryClient: QueryClient): Promise<unknown> {
  return Promise.all(['use-cases', 'home'].map((key) => queryClient.invalidateQueries({ queryKey: [key] })))
}

/** The watchlist of whoever pressed (`pressedAs`) read again, after the platform refused the press. */
const rereadWatchlist = (queryClient: QueryClient, pressed: string): Promise<void> => queryClient.invalidateQueries({ queryKey: keys.watchlist(pressed) })

/**
 * What a press on a watched repository answered is the watchlist now. It is kept for whoever pressed (`pressedAs`), and the lists are
 * read again, so an answer that lands after a switch of account or Act as never reaches the new identity's cache.
 */
function keepWatchlistOptions(queryClient: QueryClient, user: string) {
  return {
    ...pressedAs(user),
    onSuccess: (view: WatchlistView, _variables?: unknown, pressed: string = user) => {
      queryClient.setQueryData(keys.watchlist(pressed), view)
      return refreshAfterWatchlistChange(queryClient)
    },
  }
}

export function addSoftwareOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async (body: AddSoftware) => unwrap(await client.POST('/api/v1/watchlist/software', { body })),
    ...keepWatchlistOptions(queryClient, user),
  }
}

export function useAddSoftware() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(addSoftwareOptions(client, queryClient, user))
}

export function removeSoftwareOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async (softwareId: string) =>
      unwrap(
        await client.DELETE('/api/v1/watchlist/software/{software_id}', { params: { path: { software_id: softwareId } } }),
      ),
    ...keepWatchlistOptions(queryClient, user),
    // Already removed: the watchlist is read again to show it.
    onError: (error: Error, _softwareId?: unknown, pressed: string = user) => (isNotFound(error) ? rereadWatchlist(queryClient, pressed) : undefined),
  }
}

export function useRemoveSoftware() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(removeSoftwareOptions(client, queryClient, user))
}

export function restoreSoftwareOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async (softwareId: string) =>
      unwrap(
        await client.POST('/api/v1/watchlist/software/{software_id}/restore', { params: { path: { software_id: softwareId } } }),
      ),
    ...keepWatchlistOptions(queryClient, user),
    onError: (_error: Error, _softwareId?: unknown, pressed: string = user) => rereadWatchlist(queryClient, pressed),
  }
}

export function useRestoreSoftware() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(restoreSoftwareOptions(client, queryClient, user))
}

export function switchAddressOptions(client: ApiClient, queryClient: QueryClient, user: string, tail: 'address' | 'address/undo') {
  return {
    mutationFn: async ({ softwareId, repo }: { softwareId: string; repo: string }) =>
      unwrap(
        tail === 'address'
          ? await client.POST('/api/v1/watchlist/software/{software_id}/address', { params: { path: { software_id: softwareId } }, body: { repo } })
          : await client.POST('/api/v1/watchlist/software/{software_id}/address/undo', { params: { path: { software_id: softwareId } }, body: { repo } }),
      ),
    ...keepWatchlistOptions(queryClient, user),
    onError: (_error: Error, _switch?: unknown, pressed: string = user) => rereadWatchlist(queryClient, pressed),
  }
}

function useSwitchAddress(tail: 'address' | 'address/undo') {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(switchAddressOptions(client, queryClient, user, tail))
}

/** Replaces the saved repository with the one GitHub reported. */
export function useUseNewAddress() {
  return useSwitchAddress('address')
}

export function usePutAddressBack() {
  return useSwitchAddress('address/undo')
}

/** The watchlist's schedule as a save or a turn off answered it, or on a refusal read again, for whoever pressed (`pressedAs`). */
function keepScheduleOptions(queryClient: QueryClient, user: string) {
  return {
    ...pressedAs(user),
    onSuccess: (view: WatchlistView, _variables?: unknown, pressed: string = user) => queryClient.setQueryData(keys.watchlist(pressed), view),
    onError: (_error?: unknown, _variables?: unknown, pressed: string = user) => void rereadWatchlist(queryClient, pressed),
  }
}

/** A save from a version of the watchlist no longer in use is a 409 and saves nothing, so the watchlist is read again to show the new one. */
export function saveWatchlistScheduleOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async (body: ScheduleSaveIn) => unwrap(await client.PUT('/api/v1/watchlist/schedule', { body })),
    ...keepScheduleOptions(queryClient, user),
  }
}

export function useSaveSchedule() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(saveWatchlistScheduleOptions(client, queryClient, user))
}

/**
 * Turn off, from the version of the watchlist the page read. After a teammate's change since, it is a 409 and the schedule stays,
 * so the watchlist is read again to show it.
 */
export function turnOffScheduleOptions(client: ApiClient, queryClient: QueryClient, user: string) {
  return {
    mutationFn: async (expectedVersion: number) =>
      unwrap(await client.DELETE('/api/v1/watchlist/schedule', { params: { query: { expected_version: expectedVersion } } })),
    ...keepScheduleOptions(queryClient, user),
  }
}

export function useTurnOffSchedule() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(turnOffScheduleOptions(client, queryClient, user))
}

export async function fetchEventPage(client: ApiClient, runId: string, after = 0): Promise<EventPage> {
  const page = unwrap(
    await client.GET('/api/v1/runs/{run_id}/events', {
      params: { path: { run_id: runId }, query: { after }, header: { accept: 'application/json' } },
    }),
  )
  if (typeof page === 'string') throw new ApiError(200, 'The platform answered with a stream instead of a page.')
  return page
}

export function refusalOf(error: unknown): RefusalOut | null {
  if (!(error instanceof ApiError) || error.status !== 403) return null
  const body = error.body as Partial<RefusalOut> | null
  return typeof body?.refusal === 'string' && typeof body.message === 'string'
    ? { refusal: body.refusal, message: body.message }
    : null
}

/** A yes the live check refused (409): its words say why the yes wasn't taken. The request stays open (ADR 0067, section 6). */
export function liveCheckRefusalOf(error: unknown): RefusalOut | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null
  const body = error.body as Partial<RefusalOut> | null
  return body?.refusal === 'live_check' && typeof body.message === 'string' ? { refusal: 'live_check', message: body.message } : null
}

export function isConflict(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}

/** Whether Settings has no working AI model. Unknown while it loads, so nothing is held back before we know. */
export function useModelOff(): boolean {
  const model = useModelSettings()
  return model.data !== undefined && model.data.active === null
}

export function useModelSettings() {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: keys.modelSettings(user),
    queryFn: async () => unwrap(await client.GET('/api/v1/settings/model')),
  })
}

/** A model saved, turned off or confirmed starts with no calls behind it, so what its connection, the lines that need it and Home say is read again too. */
function refreshModelSettings(queryClient: QueryClient): Promise<unknown> {
  return Promise.all(
    ['model-settings', 'settings-history', 'confirmations', 'connections', 'capabilities', 'home'].map((key) => queryClient.invalidateQueries({ queryKey: [key] })),
  )
}

const FORGET_THE_KEY = { gcTime: 0 } as const

export function useConnectModel() {
  const client = useApiClient()
  return useMutation({
    ...FORGET_THE_KEY,
    mutationFn: async (body: ConnectIn) => unwrap(await client.POST('/api/v1/settings/model/connect', { body })),
  })
}

export function useSaveModel() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    ...FORGET_THE_KEY,
    mutationFn: async (body: SaveIn) => unwrap(await client.PUT('/api/v1/settings/model', { body })),
    onSettled: () => refreshModelSettings(queryClient),
  })
}

export function useTurnModelOff() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async () => {
      // The platform answers 204 with no body, so there is no data to unwrap.
      const { response, error } = await client.DELETE('/api/v1/settings/model')
      if (!response.ok) throw new ApiError(response.status, error)
    },
    onSettled: () => refreshModelSettings(queryClient),
  })
}

export function useDecideAddress() {
  const client = useApiClient()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: AddressDecisionIn) =>
      unwrap(await client.POST('/api/v1/settings/model/address-decision', { body })),
    onSettled: () => refreshModelSettings(queryClient),
  })
}

/**
 * The demo users a local sign-in can switch between, from the platform's `GET /api/v1/dev/users`. Real sign-in has none, so it is
 * read only for a local session, and only while the person menu is open.
 */
export function useDevUsers(enabled: boolean) {
  const client = useApiClient()
  return useQuery({
    queryKey: keys.devUsers(),
    queryFn: async () => unwrap(await client.GET('/api/v1/dev/users')).users,
    staleTime: Infinity,
    enabled,
  })
}
