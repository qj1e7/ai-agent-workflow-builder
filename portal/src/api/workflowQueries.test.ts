import { describe, expect, it } from 'vitest'
import agentUseCase from '../../../contracts/fixtures/cards/use-case.json'
import watchlistUseCase from '../../../contracts/fixtures/builder/use-case.json'
import setUpCreated from '../../../contracts/fixtures/builder/agent-use-case.off.created.json'
import type { UseCaseCreated, UseCaseView } from './types'
import { QueryClient } from '@tanstack/react-query'
import { keys, turnOffScheduleOptions } from './queries'
import { ApiError } from './client'
import type { ApiClient } from './client'
import { applyMovedView, applySavedView, madeBySetUp, saveScheduleOptions, setUpOffOptions, withView } from './workflowQueries'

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
