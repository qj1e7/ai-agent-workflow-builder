import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { unwrap } from './client'
import { useApiClient, useCacheScope } from './context'
import type { AfterYesView, DraftAnswerIn, DraftedItemView, DraftedWorkflowView, DeployApprovalView, DeployDecisionIn } from './types'

export const DRAFTED_POLL_MS = 2000

export const draftedKey = (user: string, draftedId: string) => ['drafted', user, draftedId] as const
/** Under the drafted workflows' own key, so whatever changes one reads the list again too. */
const draftedListKey = (user: string, useCaseId: string | null) => ['drafted', user, 'list', useCaseId] as const
export const deployApprovalKey = (user: string, approvalId: string) => ['deploy-approval', user, approvalId] as const

/** True while the platform moves a drafted workflow on its own: the drafter works, it is tried on practice systems, a yes is awaited, or it is being deployed to live. */
export function stillMoving(view: (Pick<DraftedWorkflowView, 'state'> & Partial<Pick<DraftedWorkflowView, 'simulation' | 'refinement' | 'sandbox'>>) | undefined): boolean {
  if (view === undefined) return false
  if (view.state === 'drafting' || view.state === 'waiting') return true
  if (view.simulation?.state === 'running') return true
  if (view.refinement?.state === 'refining') return true
  if (view.sandbox?.state === 'building') return true
  return view.state === 'deploying'
}

/** A drafted workflow as it stands now: the newest revision, read again every couple of seconds while it still moves. */
export function useDrafted(draftedId: string) {
  const client = useApiClient()
  const user = useCacheScope()
  return useQuery({
    queryKey: draftedKey(user, draftedId),
    queryFn: async () => unwrap(await client.GET('/api/v1/drafted-workflows/{drafted_id}', { params: { path: { drafted_id: draftedId } } })),
    refetchInterval: (query) => (stillMoving(query.state.data) ? DRAFTED_POLL_MS : false),
    enabled: draftedId !== '',
  })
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
  return () => Promise.all(['drafted', 'deploy-approval', 'use-cases', 'home', 'teams-messages'].map((key) => queryClient.invalidateQueries({ queryKey: [key] })))
}

/** What a change or a deploy answered is the drafted workflow now, so its cards show it before the next read. */
function useKeepDrafted() {
  const queryClient = useQueryClient()
  const user = useCacheScope()
  return (view: DraftedWorkflowView) => queryClient.setQueryData(draftedKey(user, view.drafted_id), view)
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

/** Build it in the sandbox: a drafted workflow from nothing, open at once in the person's own space in the sandbox n8n. The same key answers the one it made. */
export function useBuildInSandbox() {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async (idempotencyKey: string) => unwrap(await client.POST('/api/v1/drafted-workflows/in-sandbox', { params: { header: { 'Idempotency-Key': idempotencyKey } } })),
    onSuccess: keep,
    onSettled: reread,
  })
}

export interface ChangeDrafted {
  readonly draftedId: string
  readonly words: string
  readonly revision: number
}

/** Asks for a change to the newest revision. The next revision comes back drafting. A 409 carries words to show. */
export function useChangeDrafted() {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async ({ draftedId, words, revision }: ChangeDrafted) =>
      unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/changes', { params: { path: { drafted_id: draftedId } }, body: { words, revision } })),
    onSuccess: keep,
    onSettled: reread,
  })
}

/** Deploy to live: one press. A press on a deploy that is stuck tries it again. A 409 carries words to show. */
export function useDeployDrafted(draftedId: string) {
  const client = useApiClient()
  const reread = useRereadDrafted()
  const keep = useKeepDrafted()
  return useMutation({
    mutationFn: async (revision: number) => unwrap(await client.POST('/api/v1/drafted-workflows/{drafted_id}/deploy', { params: { path: { drafted_id: draftedId } }, body: { revision } })),
    onSuccess: keep,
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
    onSuccess: keep,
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
    onSuccess: keep,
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
    onSuccess: keep,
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
    onSuccess: keep,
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
    onSuccess: keep,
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
    onSuccess: keep,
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
    onSuccess: keep,
    onSettled: reread,
  })
}

const AFTER_YES_MOVES: ReadonlySet<AfterYesView['state']> = new Set(['approved', 'testing'])

const DEPLOY_MOVES: ReadonlySet<NonNullable<DeployApprovalView['deploy']>['state']> = new Set(['pressed', 'approved', 'approval_off', 'moved', 'tested'])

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
