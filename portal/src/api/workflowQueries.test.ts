import { describe, expect, it } from 'vitest'
import agentUseCase from '../../../contracts/fixtures/cards/use-case.json'
import watchlistUseCase from '../../../contracts/fixtures/builder/use-case.json'
import setUpCreated from '../../../contracts/fixtures/builder/agent-use-case.off.created.json'
import deleted from '../../../contracts/fixtures/builder/use-case.deleted.json'
import simulation from '../../../contracts/fixtures/builder/use-case.simulation.json'
import statuses from '../../../contracts/fixtures/watchlist/statuses.json'
import type { UseCaseCreated, UseCaseSimulationView, UseCaseView, WatchlistView } from './types'
import { QueryClient } from '@tanstack/react-query'
import { keys, turnOffScheduleOptions } from './queries'
import { ApiError } from './client'
import type { ApiClient } from './client'
import { ALICE, AS_CAROL, pressedThenSwitched, refusedAfterSwitch } from './testing'
import {
  applyMovedView,
  applySavedView,
  chatScheduleOptions,
  chatWatchlistOptions,
  deleteWorkflowOptions,
  madeBySetUp,
  moveWorkflowOptions,
  rollbackOptions,
  saveScheduleOptions,
  setUpOffOptions,
  simulateAgainOptions,
  undoOptions,
  withView,
} from './workflowQueries'

const NEWER = agentUseCase as UseCaseView
const OLDER = watchlistUseCase as UseCaseView

describe('the cached list after a change', () => {
  it('replaces the workflow the platform answered with', () => {
    const paused = { ...NEWER, state: 'paused' as const }
    expect(withView([NEWER, OLDER], paused)).toEqual([paused, OLDER])
  })

  it('puts a restored workflow where the platform would list it, the newest first', () => {
    expect(withView([OLDER], NEWER).map((item) => item.use_case_id)).toEqual(['uc_01JD0', 'uc_01JB7'])
    expect(withView([NEWER], OLDER).map((item) => item.use_case_id)).toEqual(['uc_01JD0', 'uc_01JB7'])
  })
})

describe('the cache after a schedule is saved', () => {
  it('holds the saved workflow, in the list too, so the page shows it at once', () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(keys.useCase('me', NEWER.use_case_id), NEWER)
    queryClient.setQueryData(keys.useCases('me'), [NEWER, OLDER])
    const saved = { ...NEWER, next_run_at: '2026-11-09T01:00:00Z' }

    applySavedView(queryClient, 'me', saved)

    expect(queryClient.getQueryData(keys.useCase('me', NEWER.use_case_id))).toEqual(saved)
    expect(queryClient.getQueryData(keys.useCases('me'))).toEqual([saved, OLDER])
  })
})

describe('the cache after Pause, Resume or Put back', () => {
  it('reads the workflow’s sandbox change again, whose words say whether it stays paused (walk 7, minor 3)', () => {
    const queryClient = new QueryClient()
    const paused = { ...NEWER, state: 'paused' as const }
    queryClient.setQueryData(keys.useCase('me', NEWER.use_case_id), paused)
    queryClient.setQueryData(keys.useCaseChange('me', NEWER.use_case_id), { change: { said: 'The test run stopped, so the change didn’t go live. The workflow stays paused.' } })
    const resumed = { ...NEWER, state: 'on' as const }

    applyMovedView(queryClient, 'me', resumed)

    expect(queryClient.getQueryData(keys.useCase('me', NEWER.use_case_id))).toEqual(resumed)
    expect(queryClient.getQueryState(keys.useCaseChange('me', NEWER.use_case_id))?.isInvalidated).toBe(true)
  })
})

describe('turning the watchlist’s schedule off', () => {
  it('sends the version the page read, and reads the watchlist again when a teammate changed it since, so the schedule that stays shows', async () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(keys.watchlist('me'), { version: 7 })
    const sent: unknown[] = []
    const refused = { error: { detail: 'Changed since you opened it. Nothing was saved.' }, response: { ok: false, status: 409 } }
    const client = { DELETE: (path: string, init: unknown) => (sent.push([path, init]), Promise.resolve(refused)) } as unknown as ApiClient
    const options = turnOffScheduleOptions(client, queryClient, 'me')

    const failure = await options.mutationFn(7).catch((error: unknown) => error)
    options.onError()

    expect(sent).toEqual([['/api/v1/watchlist/schedule', { params: { query: { expected_version: 7 } } }]])
    expect(failure).toBeInstanceOf(ApiError)
    expect((failure as ApiError).message).toBe('Changed since you opened it. Nothing was saved.')
    expect(queryClient.getQueryState(keys.watchlist('me'))?.isInvalidated).toBe(true)
  })
})

describe('saving a workflow’s schedule', () => {
  it('sends it to the workflow’s schedule route and keeps the answer in the cache', async () => {
    const queryClient = new QueryClient()
    const saved = { ...NEWER, next_run_at: '2026-11-09T01:00:00Z' }
    const sent: unknown[] = []
    const client = { PUT: (path: string, init: unknown) => (sent.push([path, init]), Promise.resolve({ data: saved, response: { ok: true, status: 200 } })) } as unknown as ApiClient
    const options = saveScheduleOptions(client, queryClient, 'me', NEWER.use_case_id)

    const view = await options.mutationFn({ day: 'monday', at: '09:00', expected_version: NEWER.version, expected_schedule: null })
    options.onSuccess(view)

    expect(sent).toEqual([['/api/v1/use-cases/{use_case_id}/schedule', { params: { path: { use_case_id: NEWER.use_case_id } }, body: { day: 'monday', at: '09:00', expected_version: NEWER.version, expected_schedule: null, via: 'page' } }]])
    expect(queryClient.getQueryData(keys.useCase('me', NEWER.use_case_id))).toEqual(saved)
  })
})

describe('setting a workflow up as a draft', () => {
  const created = setUpCreated as UseCaseCreated
  const client = (answer: unknown, sent: unknown[]) =>
    ({ POST: (path: string, init: unknown) => (sent.push([path, init]), Promise.resolve({ data: answer, response: { ok: true, status: 200 } })) }) as unknown as ApiClient

  it('sends the workflow as it is and nothing about turning it on, and holds the build log, blocks and Approval steps the platform answered with', async () => {
    const queryClient = new QueryClient()
    const sent: unknown[] = []
    const options = setUpOffOptions(client(created, sent), queryClient, 'me', () => 1_000)
    const body = { name: 'LangGraph release check', instruction: 'Check it.', agents: [], schedule: { day: 'monday' as const, at: '08:00' }, ask_before_writes: true }

    options.onSuccess(await options.mutationFn(body))

    expect(sent).toEqual([['/api/v1/agent-use-cases', { body }]])
    expect(queryClient.getQueryData(keys.setUp('me', created.use_case_id))).toEqual({ created, at: 1_000 })
    expect(created.approval_steps?.map((step) => step.words)).toEqual(['It waits for an Approver on each run, before each ticket is made.'])
  })
})

describe('setting up, whatever the card does meanwhile', () => {
  it('keeps what Set up made, or why it was refused, under the press’s own key, so a card drawn again settles', () => {
    const queryClient = new QueryClient()
    madeBySetUp(queryClient, 'me', 'press_1', { kind: 'built', useCaseId: 'uc_1', draftKept: false, newAgents: [] })
    madeBySetUp(queryClient, 'me', 'press_2', { kind: 'refused', said: ['Name it.'] })
    expect(queryClient.getQueryData(keys.made('me', 'press_1'))).toEqual({ kind: 'built', useCaseId: 'uc_1', draftKept: false, newAgents: [] })
    expect(queryClient.getQueryData(keys.made('me', 'press_2'))).toEqual({ kind: 'refused', said: ['Name it.'] })
  })
})

describe('a press on a workflow that lands after a switch of account or Act as (C15)', () => {
  const client = {} as ApiClient
  const UC = NEWER.use_case_id
  const SAVED = { ...NEWER, next_run_at: '2026-11-09T01:00:00Z' }
  const WATCHLIST = statuses as WatchlistView
  const SCHEDULE = { useCaseId: UC, schedule: { day: 'friday' as const, at: '09:00' }, known: NEWER.version, seen: null }
  const REPUBLISH = { useCaseId: UC, version: 2, inUse: 3, via: 'page' as const }

  /** The workflow, the list, its change, its Check, its versions and the watchlist, as Alice and Carol each last read them. */
  function bothRead(): QueryClient {
    const queryClient = new QueryClient()
    for (const scope of [ALICE, AS_CAROL]) {
      queryClient.setQueryData(keys.useCase(scope, UC), NEWER)
      queryClient.setQueryData(keys.useCases(scope), [NEWER, OLDER])
      queryClient.setQueryData(keys.useCaseChange(scope, UC), { use_case_id: UC, change: null })
      queryClient.setQueryData(keys.useCaseSimulation(scope, UC), { use_case_id: UC, simulation: null })
      queryClient.setQueryData(keys.versions(scope, UC, 3), [])
      queryClient.setQueryData(keys.watchlist(scope), { ...WATCHLIST, version: WATCHLIST.version - 1 })
    }
    return queryClient
  }

  const heldFor = (queryClient: QueryClient, scope: string) =>
    queryClient
      .getQueryCache()
      .findAll({ predicate: (query) => query.queryKey[1] === scope })
      .map((query) => [query.queryKey, query.state.data])

  const isReread = (queryClient: QueryClient, queryKey: readonly unknown[]) => queryClient.getQueryState(queryKey)?.isInvalidated

  /** Carol's cache as it was before the press: nothing written or added, and nothing of hers read again but the lists every identity reads again. */
  function expectCarolUntouched(queryClient: QueryClient, before: unknown) {
    expect(heldFor(queryClient, AS_CAROL)).toEqual(before)
    const reread = queryClient
      .getQueryCache()
      .findAll({ predicate: (query) => query.queryKey[1] === AS_CAROL && query.state.isInvalidated })
      .map((query) => query.queryKey[0])
    expect(reread.filter((key) => key !== 'use-cases' && key !== 'watchlist')).toEqual([])
  }

  /** Presses Alice made, each answered once the page acts as Carol. */
  async function pressed(options: (queryClient: QueryClient) => (scope: string) => object, answer: unknown, variables?: unknown) {
    const queryClient = bothRead()
    const before = heldFor(queryClient, AS_CAROL)
    await pressedThenSwitched(queryClient, options(queryClient), answer, variables)
    expectCarolUntouched(queryClient, before)
    return queryClient
  }

  it('keeps what Resume answered for the person who pressed, and reads their change again', async () => {
    const resumed = { ...NEWER, state: 'on' as const }

    const queryClient = await pressed((queryClient) => (scope) => moveWorkflowOptions(client, queryClient, scope), resumed, { move: 'resume', useCaseId: UC })

    expect(queryClient.getQueryData(keys.useCase(ALICE, UC))).toEqual(resumed)
    expect(queryClient.getQueryData(keys.useCases(ALICE))).toEqual([resumed, OLDER])
    expect(isReread(queryClient, keys.useCaseChange(ALICE, UC))).toBe(true)
  })

  it('takes a deleted workflow out of the list of the person who pressed only', async () => {
    const queryClient = await pressed((queryClient) => (scope) => deleteWorkflowOptions(client, queryClient, scope), deleted, UC)

    expect(queryClient.getQueryData(keys.useCases(ALICE))).toEqual([OLDER])
    expect(isReread(queryClient, keys.useCase(ALICE, UC))).toBe(true)
  })

  it('keeps a schedule saved on the page for the person who pressed, and reads their Check again', async () => {
    const queryClient = await pressed((queryClient) => (scope) => saveScheduleOptions(client, queryClient, scope, UC), SAVED, { day: 'friday', at: '09:00' })

    expect(queryClient.getQueryData(keys.useCase(ALICE, UC))).toEqual(SAVED)
    expect(isReread(queryClient, keys.useCaseSimulation(ALICE, UC))).toBe(true)
  })

  it('keeps a schedule saved from the chat, or undone there, for the person who pressed, and reads their workflow again', async () => {
    for (const [options, answer, variables] of [
      [(queryClient: QueryClient) => (scope: string) => chatScheduleOptions(client, queryClient, scope), { view: SAVED, newest: undefined }, SCHEDULE],
      [(queryClient: QueryClient) => (scope: string) => undoOptions(client, queryClient, scope), SAVED, { useCaseId: UC, version: 2 }],
    ] as const) {
      const queryClient = await pressed(options, answer, variables)

      expect(queryClient.getQueryData(keys.useCase(ALICE, UC))).toEqual(SAVED)
      expect(isReread(queryClient, keys.useCase(ALICE, UC))).toBe(true)
      expect(isReread(queryClient, keys.useCases(ALICE))).toBe(true)
    }
  })

  it('keeps the watchlist a chat save answered for the person who pressed, and leaves the watchlist of the one they now act as alone', async () => {
    const queryClient = await pressed((queryClient) => (scope) => chatWatchlistOptions(client, queryClient, scope), WATCHLIST, SCHEDULE)

    expect(queryClient.getQueryData(keys.watchlist(ALICE))).toEqual(WATCHLIST)
    expect(isReread(queryClient, keys.useCase(ALICE, UC))).toBe(true)
    expect(isReread(queryClient, keys.watchlist(AS_CAROL))).toBe(false)
  })

  it('keeps a roll back for the person who pressed, and reads their versions again', async () => {
    const queryClient = await pressed((queryClient) => (scope) => rollbackOptions(client, queryClient, scope), SAVED, REPUBLISH)

    expect(queryClient.getQueryData(keys.useCase(ALICE, UC))).toEqual(SAVED)
    expect(isReread(queryClient, keys.versions(ALICE, UC, 3))).toBe(true)
  })

  it('holds what Set up made for the person who pressed, and nothing for the one they now act as', async () => {
    const created = setUpCreated as UseCaseCreated

    const queryClient = await pressed((queryClient) => (scope) => setUpOffOptions(client, queryClient, scope, () => 1_000), created)

    expect(queryClient.getQueryData(keys.setUp(ALICE, created.use_case_id))).toEqual({ created, at: 1_000 })
    expect(queryClient.getQueryData(keys.setUp(AS_CAROL, created.use_case_id))).toBeUndefined()
  })

  it('keeps a new try on practice systems for the person who pressed', async () => {
    const tried = { ...(simulation as UseCaseSimulationView), use_case_id: UC }

    const queryClient = await pressed((queryClient) => (scope) => simulateAgainOptions(client, queryClient, scope, UC), tried, 2)

    expect(queryClient.getQueryData(keys.useCaseSimulation(ALICE, UC))).toEqual(tried)
  })

  it.each([
    ['a chat save', (queryClient: QueryClient) => (scope: string) => chatScheduleOptions(client, queryClient, scope), SCHEDULE],
    ['a chat save for the watchlist', (queryClient: QueryClient) => (scope: string) => chatWatchlistOptions(client, queryClient, scope), SCHEDULE],
    ['an undo', (queryClient: QueryClient) => (scope: string) => undoOptions(client, queryClient, scope), { useCaseId: UC, version: 2 }],
    ['a roll back', (queryClient: QueryClient) => (scope: string) => rollbackOptions(client, queryClient, scope), REPUBLISH],
  ])('reads the workflow again only for the person who pressed when the platform refuses %s', async (_press, options, variables) => {
    const queryClient = bothRead()
    const before = heldFor(queryClient, AS_CAROL)

    await refusedAfterSwitch(queryClient, options(queryClient), new ApiError(409, { detail: 'Changed since you opened it. Nothing was saved.' }), variables)

    expect(isReread(queryClient, keys.useCase(ALICE, UC))).toBe(true)
    expect(isReread(queryClient, keys.useCases(ALICE))).toBe(true)
    expectCarolUntouched(queryClient, before)
    expect(isReread(queryClient, keys.useCases(AS_CAROL))).toBe(false)
  })
})
