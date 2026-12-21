import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import opened from '../../../contracts/fixtures/builder/change.open.json'
import { CHANGE_POLL_MS, changeQuery, keepChangePressOptions } from './changeQueries'
import { ApiError, type ApiClient } from './client'
import { keys } from './queries'
import { ALICE, AS_CAROL, pressedThenSwitched, refusedAfterSwitch } from './testing'
import type { ChangeView, RefinementView, WorkflowChangeOut } from './types'
import { VERSIONS_REFRESH_MS } from './workflowQueries'

/** How long the open page waits before it reads the workflow's change again, as it holds `change`. */
function readsAgainIn(change: Pick<ChangeView, 'state' | 'refinement'> | Pick<ChangeView, 'state'> | null): number | false | undefined {
  const interval = changeQuery({} as ApiClient, 'u', 'uc_1', true).refetchInterval
  type Query = Parameters<Extract<typeof interval, (...args: never[]) => unknown>>[0]
  return typeof interval === 'function' ? interval({ state: { data: { change } } } as unknown as Query) : interval
}

describe('the workflow’s change, on an open page', () => {
  it('reads again on its own while it rests, as often as the versions list, so a change that went live from another tab closes without a reload (walk 12, minor 1)', () => {
    for (const state of ['open', 'checked', 'live', 'test_failed', 'declined', 'abandoned'] as const) expect(readsAgainIn({ state }), state).toBe(VERSIONS_REFRESH_MS)
    expect(readsAgainIn(null), 'a change another person opens shows too').toBe(VERSIONS_REFRESH_MS)
  })

  it('reads again every few seconds while the platform moves it', () => {
    for (const state of ['read_back', 'sent', 'approved', 'tried'] as const) expect(readsAgainIn({ state }), state).toBe(CHANGE_POLL_MS)
  })

  it('reads again every few seconds while Fix it for me works on a checked change, and stops once the change was sent', () => {
    const fixing: RefinementView = { state: 'refining', said: 'Fixing it on practice systems.', rounds: [], revision: null, ends_by: null, can_start: false }
    expect(readsAgainIn({ state: 'checked', refinement: fixing })).toBe(CHANGE_POLL_MS)
    for (const state of ['live', 'declined', 'abandoned', 'test_failed'] as const) expect(readsAgainIn({ state, refinement: fixing }), state).toBe(VERSIONS_REFRESH_MS)
  })
})

describe('a press on a change that lands after a switch of account or Act as (C15)', () => {
  const UC = 'uc_01JB8'
  const OPEN = opened as ChangeView
  const READ: WorkflowChangeOut = { use_case_id: UC, sandbox: 'available', can_change: true, why_not: null, change: null }

  function bothRead(): QueryClient {
    const queryClient = new QueryClient()
    for (const scope of [ALICE, AS_CAROL]) queryClient.setQueryData(keys.useCaseChange(scope, UC), READ)
    return queryClient
  }

  it('keeps the change it answered for the person who pressed, never in the cache of the one they now act as', async () => {
    const queryClient = bothRead()

    await pressedThenSwitched(queryClient, (scope) => keepChangePressOptions(queryClient, scope, UC), OPEN, 'done')

    expect(queryClient.getQueryData(keys.useCaseChange(ALICE, UC))).toEqual({ ...READ, change: OPEN })
    expect(queryClient.getQueryData(keys.useCaseChange(AS_CAROL, UC))).toEqual(READ)
  })

  it('reads the change again only for the person who pressed when the platform refuses the press', async () => {
    const queryClient = bothRead()

    await refusedAfterSwitch(queryClient, (scope) => keepChangePressOptions(queryClient, scope, UC), new ApiError(409, { detail: 'The change was dropped.' }), 'deploy')

    expect(queryClient.getQueryState(keys.useCaseChange(ALICE, UC))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(keys.useCaseChange(AS_CAROL, UC))?.isInvalidated).toBe(false)
    expect(queryClient.getQueryData(keys.useCaseChange(AS_CAROL, UC))).toEqual(READ)
  })
})
