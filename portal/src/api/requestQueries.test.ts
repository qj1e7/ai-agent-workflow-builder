import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import { keepRequestOptions, requestKey } from './requestQueries'
import { ALICE, AS_CAROL, pressedThenSwitched } from './testing'
import type { TeamRequestView } from './types'

const REQUEST_ID = 'req_01JB8'
const asked = { request_id: REQUEST_ID, replies: [] } as unknown as TeamRequestView
const replied = { ...asked, replies: [{ replied_by: 'bob', replied_by_name: 'Bob', replied_at: '2026-11-04T02:00:00Z', text: 'On it.', status: 'answered' }] } as TeamRequestView

describe('a reply or a mark as read that lands after a switch of account or Act as (C15)', () => {
  it('keeps the request as the platform answered it for the person who pressed, never for the one they now act as', async () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(requestKey(ALICE, REQUEST_ID), asked)
    queryClient.setQueryData(requestKey(AS_CAROL, REQUEST_ID), asked)

    await pressedThenSwitched(queryClient, (scope) => keepRequestOptions(queryClient, scope, REQUEST_ID), replied)

    expect(queryClient.getQueryData(requestKey(ALICE, REQUEST_ID))).toEqual(replied)
    expect(queryClient.getQueryData(requestKey(AS_CAROL, REQUEST_ID))).toEqual(asked)
    expect(queryClient.getQueryState(requestKey(AS_CAROL, REQUEST_ID))?.isInvalidated).toBe(false)
  })
})
