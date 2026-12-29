import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import newerRevision from '../../../contracts/fixtures/builder/drafted.newer-revision.json'
import readyDraft from '../../../contracts/fixtures/builder/drafted.ready.json'
import deploying from '../../../contracts/fixtures/builder/planner-deploy.deploying.json'
import on from '../../../contracts/fixtures/builder/planner-deploy.on.json'
import ready from '../../../contracts/fixtures/builder/planner-deploy.ready.json'
import testFailed from '../../../contracts/fixtures/builder/planner-deploy.test-failed.json'
import waiting from '../../../contracts/fixtures/builder/planner-deploy.waiting.json'
import { ApiError, type ApiClient } from './client'
import { deployPlannerOptions, draftedKey, keepDraftedOptions, keyForChange, newestRevisionOf, nextDraftRead, plannerDeployKey, plannerMoving, readAgainOnceLive } from './draftedQueries'
import { draftProgressOptions, draftSnapshot } from './draftProgress'
import { authorizedFetch, createDevSession } from './session'
import { keys } from './queries'
import { ALICE, AS_CAROL, pressedThenSwitched } from './testing'
import type { DraftedWorkflowView, PlannerDeployView } from './types'

const view = (fixture: unknown) => fixture as PlannerDeployView

describe('when to read a new draft again', () => {
  const first = { data: { ...readyDraft, state: 'drafting' } as DraftedWorkflowView, dataUpdateCount: 1, status: 'success' as const }

  it('checks once for a quick answer, then returns to the usual pace even on a failed read', () => {
    expect(nextDraftRead(first)).toBe(400)
    expect(nextDraftRead({ ...first, dataUpdateCount: 2 })).toBe(2000)
    expect(nextDraftRead({ ...first, status: 'error' })).toBe(2000)
  })

  it('keeps the normal interval for approvals and deploys and stops after a final answer', () => {
    expect(nextDraftRead({ ...first, data: { ...first.data, state: 'waiting' } })).toBe(2000)
    expect(nextDraftRead({ ...first, data: { ...first.data, state: 'deploying' } })).toBe(2000)
    expect(nextDraftRead({ ...first, data: { ...first.data, state: 'not_drafted' } })).toBe(false)
    expect(nextDraftRead({ ...first, data: readyDraft as DraftedWorkflowView })).toBe(false)
    expect(nextDraftRead({ ...first, data: undefined })).toBe(false)
  })
})

describe('draft progress belongs to one person and a single drafting revision', () => {
  const draft: DraftedWorkflowView = { ...(readyDraft as DraftedWorkflowView), state: 'drafting', revision: 2, progress: { revision: 2, sequence: 1, stage: 'preparing' } }
  const key = draftedKey('alice', draft.drafted_id)

  it('preserves a streamed stage across a slow read of the same revision, but never across a new revision or completion', () => {
    const current: DraftedWorkflowView = { ...draft, progress: { revision: 2, sequence: 3, stage: 'checking_plan' } }
    expect(draftSnapshot(current, draft).progress).toEqual(current.progress)
    expect(draftSnapshot(current, { ...draft, progress: { revision: 2, sequence: 3, stage: 'reading_request' } }).progress).toEqual(current.progress)
    expect(draftSnapshot(current, { ...draft, revision: 3, progress: null }).progress).toBeNull()
    expect(draftSnapshot(current, readyDraft as DraftedWorkflowView)).toEqual(readyDraft)
  })

  function stream() {
    const client = new QueryClient()
    client.setQueryData(key, draft)
    const session = createDevSession(null)
    const source = new TransformStream<Uint8Array, Uint8Array>()
    const writer = source.writable.getWriter()
    const requests: Request[] = []
    const fetch = authorizedFetch(session, input => {
      requests.push(input as Request)
      return Promise.resolve(new Response(source.readable, { headers: { 'Content-Type': 'text/event-stream' } }))
    }, 'http://portal.test')
    const options = draftProgressOptions(client, session, fetch, key, draft)
    const subscribe = () => new QueryObserver(client, options).subscribe(() => undefined)
    const send = (body: string) => writer.write(new TextEncoder().encode(body))
    const read = () => client.getQueryData<DraftedWorkflowView>(key)
    return { client, subscribe, send, read, session, requests }
  }

  it('shares the stream until the final observer leaves, ignoring duplicate, malformed and unrecognised updates', async () => {
    const s = stream()
    const leaveCard = s.subscribe()
    const leavePane = s.subscribe()
    await s.send('event: stage\ndata: {"revision":2,"sequence":2,')
    await s.send('"stage":"checking_plan","private":"ignore"}\n\n')
    leaveCard()
    await s.send('event: stage\ndata: {"revision":2,"sequence":2,"stage":"reading_request"}\n\n')
    await s.send('event: stage\ndata: {"revision":2,"sequence":3,"stage":"unverified"}\n\n')
    await s.send('event: stage\ndata: bad JSON\n\n')
    await s.send(': keepalive\n\n')
    expect(s.read()?.progress).toEqual({ revision: 2, sequence: 2, stage: 'checking_plan' })
    expect(s.requests).toHaveLength(1)
    expect(s.requests[0]?.signal.aborted).toBe(false)
    leavePane()
    expect(s.requests[0]?.signal.aborted).toBe(true)
  })

  it('only a matching completion reads the status immediately, never using stream data for a final answer', async () => {
    const s = stream()
    let reads = 0
    const stop = new QueryObserver(s.client, {
      queryKey: key, staleTime: Infinity, queryFn: () => {
        reads++
        return Promise.resolve(readyDraft as DraftedWorkflowView)
      },
    }).subscribe(() => undefined)
    const leave = s.subscribe()
    await s.send('event: complete\ndata: {"revision":1}\n\n')
    await s.send(': keepalive\n\n')
    expect(reads).toBe(0)
    await s.send('event: complete\ndata: {"revision":2,"state":"deployed"}\n\n')
    await expect.poll(() => s.read()?.state).toBe('draft')
    expect(reads).toBe(1)
    stop()
    leave()
  })

  it.each(['switch', 'newer', 'finished'])('drops late progress and completion after %s', async reason => {
    const s = stream()
    const leave = s.subscribe()
    await s.send(': started\n\n')
    if (reason === 'switch') s.session.choose('bob')
    if (reason === 'newer') s.client.setQueryData(key, { ...draft, revision: 3 })
    if (reason === 'finished') s.client.setQueryData(key, readyDraft)
    const before = s.read()
    await s.send('event: stage\ndata: {"revision":2,"sequence":3,"stage":"validating"}\n\nevent: complete\ndata: {"revision":2}\n\n')
    await expect.poll(() => s.client.isFetching()).toBe(0)
    expect(s.read()).toEqual(before)
    expect(s.client.getQueryState(key)?.isInvalidated).toBe(false)
    expect(s.client.getQueryData(draftedKey('bob', draft.drafted_id))).toBeUndefined()
    leave()
  })
})

describe('when a Planner layout’s deploy is read again', () => {
  it('reads again while it waits for an Approver and while it is moved, tested and turned on', () => {
    expect(plannerMoving(view(waiting))).toBe(true)
    expect(plannerMoving(view(deploying))).toBe(true)
  })

  it('stands still before the first press, once it is on, and once it ended', () => {
    expect(plannerMoving(view(ready))).toBe(false)
    expect(plannerMoving(view(on))).toBe(false)
    expect(plannerMoving(view(testFailed))).toBe(false)
    expect(plannerMoving(undefined)).toBe(false)
  })

  it('stands still when n8n didn’t take it, since only a press moves it again', () => {
    const stuck = { ...view(deploying), deploy: { ...view(deploying).deploy!, stuck: true } }
    expect(plannerMoving(stuck)).toBe(false)
  })

  it('keeps each workflow’s deploy under its own key', () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(plannerDeployKey('me', 'uc_1'), view(ready))
    expect(queryClient.getQueryData(plannerDeployKey('me', 'uc_2'))).toBeUndefined()
    expect(queryClient.getQueryData(plannerDeployKey('you', 'uc_1'))).toBeUndefined()
  })
})

describe('pressing Deploy to live on a Planner layout', () => {
  it('posts to the workflow’s deploy route with the digest of the version the page drew, and holds the platform’s answer for the card to read', async () => {
    const queryClient = new QueryClient()
    const sent: unknown[] = []
    const client = { POST: (path: string, init: unknown) => (sent.push([path, init]), Promise.resolve({ data: view(waiting), response: { ok: true, status: 200 } })) } as unknown as ApiClient
    const options = deployPlannerOptions(client, queryClient, 'me', 'uc_01JD0')

    options.onSuccess(await options.mutationFn('drawn'))

    expect(sent).toEqual([['/api/v1/use-cases/{use_case_id}/deploy', { params: { path: { use_case_id: 'uc_01JD0' } }, body: { digest: 'drawn' } }]])
    expect(queryClient.getQueryData(plannerDeployKey('me', 'uc_01JD0'))).toEqual(view(waiting))
  })
})

describe('once a Planner layout goes live', () => {
  const read = (queryClient: QueryClient) => queryClient.getQueryState(keys.useCase('me', 'uc_01JD0'))?.isInvalidated

  it('reads the workflow’s own page again after the press, so its pill leaves Draft (walk 4, minor 12)', async () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(keys.useCase('me', 'uc_01JD0'), {})
    const client = { POST: () => Promise.resolve({ data: view(on), response: { ok: true, status: 200 } }) } as unknown as ApiClient

    await deployPlannerOptions(client, queryClient, 'me', 'uc_01JD0').onSettled()

    expect(read(queryClient)).toBe(true)
  })

  it('reads the workflow’s own page again when its deploy turns on later', async () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(keys.useCase('me', 'uc_01JD0'), {})

    await readAgainOnceLive(queryClient)

    expect(read(queryClient)).toBe(true)
  })
})

describe('the key a change goes with', () => {
  const change = { draftedId: 'dw_1', words: 'Make it 10 am instead.', revision: 2 }
  const fresh = (...made: string[]) => () => made.shift() ?? 'none left'

  it('is the last one’s for the same words to the same revision, as a retry sends them, and a new one otherwise', () => {
    const first = keyForChange(null, change, fresh('k1'))
    expect(first).toEqual({ ...change, key: 'k1' })
    expect(keyForChange(first, { ...change }, fresh('k2')).key).toBe('k1')
    expect(keyForChange(first, { ...change, words: 'Make it 11 am instead.' }, fresh('k3')).key).toBe('k3')
    expect(keyForChange(first, { ...change, revision: 3 }, fresh('k4')).key).toBe('k4')
    expect(keyForChange(first, { ...change, draftedId: 'dw_2' }, fresh('k5')).key).toBe('k5')
    const viaChat = keyForChange(first, { ...change, fromChat: 'A' }, fresh('k6'))
    expect(viaChat.key).toBe('k6')
    expect(keyForChange(viaChat, { ...change, fromChat: 'B' }, fresh('k7')).key).toBe('k7')
  })
})

describe('the newest revision a refusal names', () => {
  it('is read from a 409 that says the revision named is older, and from nothing else', () => {
    expect(newestRevisionOf(new ApiError(409, newerRevision))).toBe(3)
    expect(newestRevisionOf(new ApiError(409, { detail: 'It’s still drafting.' }))).toBeNull()
    expect(newestRevisionOf(new ApiError(404, { detail: 'No such drafted workflow', revision: 3 }))).toBeNull()
    expect(newestRevisionOf(new TypeError('fetch failed'))).toBeNull()
  })
})

describe('an answer that lands after a switch of account or Act as (C15)', () => {
  const DRAFT = readyDraft as DraftedWorkflowView

  it('keeps a drafted workflow’s change for the person who asked, never in the cache of the one they now act as', async () => {
    const queryClient = new QueryClient()

    await pressedThenSwitched(queryClient, (scope) => keepDraftedOptions(queryClient, scope), DRAFT)

    expect(queryClient.getQueryData(draftedKey(ALICE, DRAFT.drafted_id))).toEqual(DRAFT)
    expect(queryClient.getQueryData(draftedKey(AS_CAROL, DRAFT.drafted_id))).toBeUndefined()
  })

  it('keeps a Planner layout’s deploy for the person who pressed it', async () => {
    const queryClient = new QueryClient()
    const client = {} as ApiClient

    await pressedThenSwitched(queryClient, (scope) => ({ ...deployPlannerOptions(client, queryClient, scope, 'uc_01JD0'), onSettled: undefined }), view(waiting))

    expect(queryClient.getQueryData(plannerDeployKey(ALICE, 'uc_01JD0'))).toEqual(view(waiting))
    expect(queryClient.getQueryData(plannerDeployKey(AS_CAROL, 'uc_01JD0'))).toBeUndefined()
  })
})
