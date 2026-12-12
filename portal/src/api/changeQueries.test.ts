import { describe, expect, it } from 'vitest'
import { CHANGE_POLL_MS, changeQuery } from './changeQueries'
import type { ApiClient } from './client'
import type { ChangeView, RefinementView } from './types'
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
