import { useCallback, useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient, type QueryClient, type QueryState } from '@tanstack/react-query'
import { ApiError, unwrap, type ApiClient } from './client'
import { pressedAs, useApiClient, useApiFetch, useCacheScope, useSession } from './context'
import { draftProgressOptions, draftSnapshot } from './draftProgress'
import { newIdempotencyKey } from './idempotency'
import type { AfterYesView, DraftAnswerIn, DraftedItemView, DraftedWorkflowView, DeployAgainView, DeployApprovalView, DeployDecisionIn, NewerRevisionOut, PlannerDeployView } from './types'

export const DRAFTED_POLL_MS = 2000

export const draftedKey = (user: string, draftedId: string) => ['drafted', user, draftedId] as const
/** Under the drafted workflows' own key, so whatever changes one reads the list again too. */
const draftedListKey = (user: string, useCaseId: string | null) => ['drafted', user, 'list', useCaseId] as const
export const plannerDeployKey = (user: string, useCaseId: string) => ['planner-deploy', user, useCaseId] as const
export const deployAgainKey = (user: string, useCaseId: string) => ['deploy-again', user, useCaseId] as const
export const deployApprovalKey = (user: string, approvalId: string) => ['deploy-approval', user, approvalId] as const

const DEPLOY_ON_ITS_WAY: ReadonlySet<NonNullable<DraftedWorkflowView['deploy']>['state']> = new Set(['pressed', 'approved', 'approval_off', 'approval_not_needed', 'moved', 'tested'])

/** True while the platform moves a drafted workflow on its own: the drafter works, it is tried on practice systems, a yes is awaited, or it is being deployed to live. */
export function stillMoving(view: (Pick<DraftedWorkflowView, 'state'> & Partial<Pick<DraftedWorkflowView, 'simulation' | 'refinement' | 'sandbox' | 'deploy'>>) | undefined): boolean {
  if (view === undefined) return false
  // A deploy that began is read until it ends, so the card never keeps saying it is being deployed once the workflow is on.
  if (view.deploy != null && !view.deploy.stuck && DEPLOY_ON_ITS_WAY.has(view.deploy.state)) return true
  if (view.state === 'drafting' || view.state === 'waiting') return true
  if (view.simulation?.state === 'running') return true
  if (view.refinement?.state === 'refining') return true
  if (view.sandbox?.state === 'building') return true
  return view.state === 'deploying'
}

export function nextDraftRead({ data, dataUpdateCount, status }: Pick<QueryState<DraftedWorkflowView>, 'data' | 'dataUpdateCount' | 'status'>): number | false {
  if (status === 'success' && dataUpdateCount === 1 && data?.state === 'drafting') return 400
  return stillMoving(data) ? DRAFTED_POLL_MS : false
}

function draftRead(client: ApiClient, cache: QueryClient, user: string, draftedId: string) {
  const queryKey = draftedKey(user, draftedId)
  return {
    queryKey,
    queryFn: async ({ signal }: { signal: AbortSignal }) => {
      const view = unwrap(await client.GET('/api/v1/drafted-workflows/{drafted_id}', { signal, params: { path: { drafted_id: draftedId } } }))
      return draftSnapshot(cache.getQueryData(queryKey), view)
    },
  }
}

/** An action beside a later reply observes the card without requesting the draft again. */
export function useDraftedSnapshot(draftedId: string) {
  const read = draftRead(useApiClient(), useQueryClient(), useCacheScope(), draftedId)
  return useQuery({ ...read, enabled: false }).data
}

/** A drafted workflow as it stands now, read again while it still moves. */
export function useDrafted(draftedId: string) {
  const client = useApiClient()
  const user = useCacheScope()
  const cache = useQueryClient()
  const read = draftRead(client, cache, user, draftedId)
  const query = useQuery({
    ...read,
    refetchInterval: (query) => nextDraftRead(query.state),
    enabled: draftedId !== '',
  })
  useQuery(draftProgressOptions(cache, useSession(), useApiFetch(), read.queryKey, query.data))
  return query
}

/**
 * The drafted workflows not set up yet: the ones the person described, or with a use case id, the one that becomes that workflow,
 * as its Sticky Note in n8n links to it. Read again every `poll` milliseconds when given.
 */
export function useDraftedList({ enabled, useCaseId = null, poll }: { enabled: boolean; useCaseId?: string | null; poll?: number }) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery<readonly DraftedItemView[]>({
    queryKey: draftedListKey(user, useCaseId),
    queryFn: async () => unwrap(await client.GET('/api/v1/drafted-workflows', { params: { query: useCaseId === null ? {} : { use_case_id: useCaseId } } })).drafted,
    refetchInterval: poll ?? false,
    enabled,
  })
}

function useRereadDrafted() {
  const queryClient = useQueryClient()
  return () => Promise.all(['drafted', 'deploy-approval', ...READ_ONCE_LIVE].map((key) => queryClient.invalidateQueries({ queryKey: [key] })))
}

/**
 * What a change or a deploy answered is the drafted workflow now, so its cards show it before the next read. It is kept under the
 * identity the press was made as (`pressedAs`), so an answer that lands after a switch of account or Act as never reaches the new one.
 */
export function keepDraftedOptions(queryClient: QueryClient, user: string) {
  return {
    ...pressedAs(user),
    onSuccess: (view: DraftedWorkflowView, _variables: unknown, pressed: string = user) => queryClient.setQueryData(draftedKey(pressed, view.drafted_id), view),
  }
}

function useKeepDrafted() {
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return keepDraftedOptions(queryClient, user)
}

export interface StartDrafting {
  readonly words: string
  readonly idempotencyKey: string
}

/** Starts the drafter on words, unchanged. The same key answers the drafted workflow it started. */
export function useStartDrafting() {
  const client = useApiClient()
  const reread = useRereadDrafted()
  return useMutation({
    mutationFn: async ({ words, idempotencyKey }: StartDrafting) =>
      unwrap(await client.POST('/api/v1/drafted-workflows', { params: { header: { 'Idempotency-Key': idempotencyKey } }, body: { words } })),
    onSettled: reread,
  })
}

export interface ChangeDrafted {
  readonly fromChat?: string
  readonly draftedId: string
  readonly words: string
  readonly revision: number
}

/** A change with the Idempotency-Key it goes with. */
export interface KeyedChange extends ChangeDrafted {
  readonly key: string
}

/**
 * The key a change goes with: the last change's key when this is the same words to the same revision of the same drafted workflow,
 * as a retry is, so the platform answers the revision it made and never makes a second. New words or a new revision get a new key.
 */
export const keyForChange = (last: KeyedChange | null, change: ChangeDrafted, fresh: () => string = newIdempotencyKey): KeyedChange =>
  last !== null && last.draftedId === change.draftedId && last.revision === change.revision && last.words === change.words && last.fromChat === change.fromChat ? last : { ...change, key: fresh() }

/**
 * Asks for a change to the newest revision. The next revision comes back drafting. A 409 carries words to show, and names the newest
 * revision when the one asked about is older (`newestRevisionOf`).
 */
export function useChangeDrafted() {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  const last = useRef<KeyedChange | null>(null)
  return useMutation({
    mutationFn: async (change: ChangeDrafted | KeyedChange) => {
      const { draftedId, words, revision, key, fromChat } = 'key' in change ? change : (last.current = keyForChange(last.current, change))
      return unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/changes', { params: { path: { drafted_id: draftedId }, header: { 'Idempotency-Key': key } }, body: { words, revision, ...(fromChat ? { from_chat: fromChat } : {}) } }))
    },
    ...keep,
    onSettled: reread,
  })
}

/** The newest revision a 409 names, when the revision a change, a deploy or an answer named is no longer the newest. Null for any other failure. */
export function newestRevisionOf(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 409 || typeof error.body !== 'object' || error.body === null) return null
  const { revision } = error.body as Partial<NewerRevisionOut>
  return typeof revision === 'number' ? revision : null
}

/** Reads a drafted workflow now, into the cache its cards read, so a card shown next draws the revision this read found. */
export function useReadDrafted(): (draftedId: string) => Promise<DraftedWorkflowView> {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useCallback(
    (draftedId: string) =>
      queryClient.fetchQuery({
        ...draftRead(client, queryClient, user, draftedId),
        staleTime: 0,
      }),
    [client, queryClient, user],
  )
}

/** What a press of Deploy to live names: the revision, and from the workflow's own page the digest of the version it drew. */
export interface DeployPress {
  readonly revision: number
  readonly digest?: string | null
}

/** Deploy to live: one press. A press on a deploy that is stuck tries it again. A 409 carries words to show. */
export function useDeployDrafted(draftedId: string) {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async ({ revision, digest = null }: DeployPress) =>
      unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/deploy', { params: { path: { drafted_id: draftedId } }, body: { revision, digest } })),
    ...keep,
    onSettled: reread,
  })
}

/** Answers one setting of a drafted workflow. The answer makes a new revision, which stays on the same card. A 409 carries words to show. */
export function useAnswerDrafted(draftedId: string) {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async (body: DraftAnswerIn) => unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/answers', { params: { path: { drafted_id: draftedId } }, body })),
    ...keep,
    onSettled: reread,
  })
}

/** Opens the newest revision in the Operator's own n8n space. */
export function useEditInN8n(draftedId: string) {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async (revision: number) => unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/n8n', { params: { path: { drafted_id: draftedId } }, body: { revision } })),
    ...keep,
    onSettled: reread,
  })
}

/** Reads what was edited in n8n back as a new revision. The answer settles at once, so the new revision joins the chat as the older card settles, not a reread later. */
export function useDoneInN8n(draftedId: string) {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async () => unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/n8n/done', { params: { path: { drafted_id: draftedId } } })),
    ...keep,
    onSettled: () => void reread(),
  })
}

/** Stops editing in n8n: nothing changed in the sandbox is kept, and the draft has its ways out again. */
export function useStopInN8n(draftedId: string) {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async () => unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/n8n/stop', { params: { path: { drafted_id: draftedId } } })),
    ...keep,
    onSettled: reread,
  })
}

/** Discards a drafted workflow for good: an approval still waiting is withdrawn, its sandbox copy goes, and it leaves every list. */
export function useDiscardDrafted(draftedId: string) {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async () => unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/discard', { params: { path: { drafted_id: draftedId } } })),
    ...keep,
    onSettled: reread,
  })
}

/** Tries the newest revision on practice systems again, once its last try wasn't run or didn't finish (ADR 0054). */
export function useSimulateAgain(draftedId: string) {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async (revision: number) => unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/simulation', { params: { path: { drafted_id: draftedId } }, body: { revision } })),
    ...keep,
    onSettled: reread,
  })
}

/** Starts refining the newest revision's Check on practice systems, once a case failed or no case reached a block (ADR 0054, section 7). */
export function useRefine(draftedId: string) {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async (revision: number) => unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/refinements', { params: { path: { drafted_id: draftedId } }, body: { revision } })),
    ...keep,
    onSettled: reread,
  })
}

const AFTER_YES_MOVES: ReadonlySet<AfterYesView['state']> = new Set(['approved', 'testing'])

const DEPLOY_MOVES: ReadonlySet<NonNullable<DeployApprovalView['deploy']>['state']> = new Set(['pressed', 'approved', 'approval_off', 'approval_not_needed', 'moved', 'tested'])

/**
 * True while the approval page can change without a press: the approval still waits, so another Approver may decide or its draft be
 * discarded, or what came after a yes still moves: a deploy on its way to live, or a fix or a change waiting for or in its test run.
 */
export function deployMoving(view: { readonly approval: Pick<DeployApprovalView['approval'], 'status'> } & Pick<DeployApprovalView, 'deploy' | 'after_yes'> | undefined): boolean {
  if (view?.approval.status === 'waiting') return true
  if (view === undefined || view.approval.status !== 'approved') return false
  if (view.after_yes !== null) return AFTER_YES_MOVES.has(view.after_yes.state)
  return view.deploy != null && DEPLOY_MOVES.has(view.deploy.state)
}

/** A deploy approval as its page shows it, read again while it waits and while the deploy after a yes is still going. */
export function useDeployApproval(approvalId: string) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: deployApprovalKey(user, approvalId),
    queryFn: async () => unwrap(await client.GET('/api/v1/deploy-approvals/{approval_id}', { params: { path: { approval_id: approvalId } } })),
    refetchInterval: (query) => (deployMoving(query.state.data) ? DRAFTED_POLL_MS : false),
    enabled: approvalId !== '',
  })
}

export function useDecideDeploy(approvalId: string) {
  const client = useApiClient()
  const reread = useRereadDrafted()
  return useMutation({
    mutationFn: async (body: DeployDecisionIn) => unwrap(await client.POST('/api/v1/deploy-approvals/{approval_id}/decisions', { params: { path: { approval_id: approvalId } }, body })),
    onSettled: reread,
  })
}

const PLANNER_MOVES: ReadonlySet<NonNullable<PlannerDeployView['deploy']>['state']> = new Set(['pressed', 'waiting', 'approved', 'approval_off', 'approval_not_needed', 'moved', 'tested'])

/** True while a Planner layout's deploy still moves without a press: it waits for an Approver, or it is being moved, tested and turned on. A deploy n8n didn't take stands still. */
export function plannerMoving(view: Pick<PlannerDeployView, 'deploy'> | undefined): boolean {
  const deploy = view?.deploy
  return deploy != null && !deploy.stuck && PLANNER_MOVES.has(deploy.state)
}

/**
 * A Planner layout's way to live: whether Deploy to live may be pressed, its newest deploy and its Approval steps, read again every
 * couple of seconds while the deploy moves. Once the deploy is on, what reads the workflow is read again. A 404 means the Planner
 * didn't lay it out, so it has no Deploy to live here.
 */
export function usePlannerDeploy(useCaseId: string, enabled = true) {
  const client = useApiClient()
  const user = useCacheScope()
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: plannerDeployKey(user, useCaseId),
    queryFn: async () => unwrap(await client.GET('/api/v1/use-cases/{use_case_id}/deploy', { params: { path: { use_case_id: useCaseId } } })),
    refetchInterval: (read) => (plannerMoving(read.state.data) ? DRAFTED_POLL_MS : false),
    enabled: enabled && useCaseId !== '',
    retry: false,
  })
  const went = query.data?.deploy?.state === 'on'
  const wasOn = useRef(went)
  useEffect(() => {
    if (went && !wasOn.current) void readAgainOnceLive(queryClient)
    wasOn.current = went
  }, [went, queryClient])
  return query
}

/** What reads a workflow that went live: the list, its own page, Home and the Teams panel. The page's key is 'use-case', apart from the list's. */
const READ_ONCE_LIVE = ['use-cases', 'use-case', 'home', 'teams-messages']

export const readAgainOnceLive = (queryClient: QueryClient) => Promise.all(READ_ONCE_LIVE.map((key) => queryClient.invalidateQueries({ queryKey: [key] })))

const REREAD_AFTER_DEPLOY = ['planner-deploy', 'deploy-approval', ...READ_ONCE_LIVE]

/**
 * Deploy to live for a Planner layout: one press, naming the digest of the version the page drew, so nothing else goes live. The
 * platform moves it, tests it and turns it on, and the answer is what the card reads next.
 */
export function deployPlannerOptions(client: ApiClient, queryClient: QueryClient, user: string, useCaseId: string) {
  return {
    mutationFn: async (digest: string | null) => unwrap(await client.POST('/api/v1/use-cases/{use_case_id}/deploy', { params: { path: { use_case_id: useCaseId } }, body: { digest } })),
    ...pressedAs(user),
    onSuccess: (view: PlannerDeployView, _digest?: unknown, pressed: string = user) => queryClient.setQueryData(plannerDeployKey(pressed, useCaseId), view),
    onSettled: () => Promise.all(REREAD_AFTER_DEPLOY.map((key) => queryClient.invalidateQueries({ queryKey: [key] }))),
  }
}

/** A 409 carries words to show. */
export function useDeployPlanner(useCaseId: string) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation(deployPlannerOptions(client, queryClient, user, useCaseId))
}

/** True while Deploy to live again still moves without a press: it waits for an Approver, or it is being moved, tested and turned on. */
export const againMoving = (view: Pick<DeployAgainView, 'deploy'> | undefined): boolean => plannerMoving(view)

/**
 * The way back for a workflow the sweep turned off because a system it uses moved: each system that moved, whether Deploy to live
 * again may be pressed, and its newest deploy, read again every couple of seconds while that deploy moves. Once it is on, what reads
 * the workflow is read again.
 */
export function useDeployAgain(useCaseId: string, enabled: boolean) {
  const client = useApiClient()
  const user = useCacheScope()
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: deployAgainKey(user, useCaseId),
    queryFn: async () => unwrap(await client.GET('/api/v1/use-cases/{use_case_id}/deploy-again', { params: { path: { use_case_id: useCaseId } } })),
    refetchInterval: (read) => (againMoving(read.state.data) ? DRAFTED_POLL_MS : false),
    enabled: enabled && useCaseId !== '',
    retry: false,
  })
  const went = query.data?.deploy?.state === 'on'
  const wasOn = useRef(went)
  useEffect(() => {
    if (went && !wasOn.current) void readAgainOnceLive(queryClient)
    wasOn.current = went
  }, [went, queryClient])
  return query
}

/** Deploy to live again: one press, for an Operator. A 409 carries words to show. */
export function useDeployAgainPress(useCaseId: string) {
  const client = useApiClient()
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return useMutation({
    mutationFn: async () => unwrap(await client.POST('/api/v1/use-cases/{use_case_id}/deploy-again', { params: { path: { use_case_id: useCaseId } } })),
    ...pressedAs(user),
    onSuccess: (view: DeployAgainView, _variables: unknown, pressed: string) => queryClient.setQueryData(deployAgainKey(pressed, useCaseId), view),
    onSettled: () => Promise.all(['deploy-again', 'deploy-approval', ...READ_ONCE_LIVE].map((key) => queryClient.invalidateQueries({ queryKey: [key] }))),
  })
}
