import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import asked from '../../../contracts/fixtures/approvals/question.asked.json'
import approval from '../../../contracts/fixtures/approvals/apr_01JB8.alice.json'
import statuses from '../../../contracts/fixtures/watchlist/statuses.json'
import { ApiError, type ApiClient } from './client'
import {
  addSoftwareOptions,
  keepQuestionOptions,
  keys,
  removeSoftwareOptions,
  restoreSoftwareOptions,
  saveWatchlistScheduleOptions,
  switchAddressOptions,
  turnOffScheduleOptions,
} from './queries'
import { ALICE, AS_CAROL, pressedThenSwitched, refusedAfterSwitch } from './testing'
import type { ApprovalView, QuestionView, WatchlistView } from './types'

const client = {} as ApiClient
const ANSWERED = statuses as WatchlistView
const BEFORE = { ...ANSWERED, version: ANSWERED.version - 1 }
const CAROLS = { ...ANSWERED, version: 42 }

type Options = (queryClient: QueryClient) => (scope: string) => object

const PRESSES: readonly [string, Options][] = [
  ['Remove', (queryClient) => (scope) => removeSoftwareOptions(client, queryClient, scope)],
  ['Restore', (queryClient) => (scope) => restoreSoftwareOptions(client, queryClient, scope)],
  ['Use the new address', (queryClient) => (scope) => switchAddressOptions(client, queryClient, scope, 'address')],
  ['Put the address back', (queryClient) => (scope) => switchAddressOptions(client, queryClient, scope, 'address/undo')],
  ['Save schedule', (queryClient) => (scope) => saveWatchlistScheduleOptions(client, queryClient, scope)],
  ['Turn off', (queryClient) => (scope) => turnOffScheduleOptions(client, queryClient, scope)],
]

/** Alice's watchlist as she last read it, and Carol's, both in the cache before the press. */
function bothRead(): QueryClient {
  const queryClient = new QueryClient()
  queryClient.setQueryData(keys.watchlist(ALICE), BEFORE)
  queryClient.setQueryData(keys.watchlist(AS_CAROL), CAROLS)
  return queryClient
}

describe('a watchlist answer that lands after a switch of account or Act as (C15)', () => {
  it.each<[string, Options]>([['Add', (queryClient) => (scope) => addSoftwareOptions(client, queryClient, scope)], ...PRESSES])(
    'keeps what %s answered for the person who pressed, and leaves the watchlist of the one they now act as alone',
    async (_press, options) => {
      const queryClient = bothRead()

      await pressedThenSwitched(queryClient, options(queryClient), ANSWERED)

      expect(queryClient.getQueryData(keys.watchlist(ALICE))).toEqual(ANSWERED)
      expect(queryClient.getQueryData(keys.watchlist(AS_CAROL))).toEqual(CAROLS)
      expect(queryClient.getQueryState(keys.watchlist(AS_CAROL))?.isInvalidated).toBe(false)
    },
  )

  it.each(PRESSES)('reads the watchlist again only for the person who pressed when the platform refuses %s', async (_press, options) => {
    const queryClient = bothRead()

    await refusedAfterSwitch(queryClient, options(queryClient), new ApiError(404, { detail: 'Not found.' }))

    expect(queryClient.getQueryState(keys.watchlist(ALICE))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(keys.watchlist(AS_CAROL))?.isInvalidated).toBe(false)
    expect(queryClient.getQueryData(keys.watchlist(AS_CAROL))).toEqual(CAROLS)
  })
})

describe('a question or an answer on an approval that lands after a switch (C15)', () => {
  const APPROVAL = approval as ApprovalView
  const QUESTION = asked as QuestionView

  it('goes in the thread of the person who pressed, never in the one they now act as', async () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(keys.approval(ALICE, APPROVAL.approval_id), APPROVAL)
    queryClient.setQueryData(keys.approval(AS_CAROL, APPROVAL.approval_id), APPROVAL)

    await pressedThenSwitched(queryClient, (scope) => keepQuestionOptions(queryClient, scope, APPROVAL.approval_id), QUESTION)

    expect(queryClient.getQueryData<ApprovalView>(keys.approval(ALICE, APPROVAL.approval_id))?.questions).toEqual([QUESTION])
    expect(queryClient.getQueryData(keys.approval(AS_CAROL, APPROVAL.approval_id))).toEqual(APPROVAL)
  })
})
