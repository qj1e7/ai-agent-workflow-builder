import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import paused from '../../../contracts/fixtures/planner/answer.pause.json'
import { ApiError, type ApiClient } from './client'
import { plannerAnswerOptions, refusedWords } from './plannerQueries'
import { keys } from './queries'
import { ALICE, AS_CAROL, pressedThenSwitched } from './testing'

describe('the words of a workflow the platform refused', () => {
  it('names the agent’s input a problem is about', () => {
    const refused = new ApiError(422, {
      detail: [
        { loc: ['body', 'agents', 0, 'values', 'Jira project'], msg: 'Required. Write the project key, such as MOCK.' },
        { loc: ['body', 'agents', 1, 'card_id'], msg: 'No such agent.' },
      ],
    })
    expect(refusedWords(refused)).toEqual(['Jira project: Required. Write the project key, such as MOCK.', 'No such agent.'])
  })

  it('keeps a new agent’s problems as they are, and has no words for an error that is not a refusal', () => {
    expect(refusedWords(new ApiError(422, { problems: [{ field: 'blocks.2.tool', message: 'Pick a tool for this block.' }] }))).toEqual(['Pick a tool for this block.'])
    expect(refusedWords(new ApiError(500, null))).toEqual([])
  })
})

describe('a Planner answer that lands after a switch of account or Act as (C15)', () => {
  it('reads the paused workflow again for the person who asked, and leaves the one they now act as alone', async () => {
    const useCaseId = paused.use_case_id
    const queryClient = new QueryClient()
    for (const scope of [ALICE, AS_CAROL]) queryClient.setQueryData(keys.useCase(scope, useCaseId), { use_case_id: useCaseId, state: 'on' })

    await pressedThenSwitched(queryClient, (scope) => plannerAnswerOptions({} as ApiClient, queryClient, scope), paused, { body: {}, key: 'k1', scope: ALICE })

    expect(queryClient.getQueryState(keys.useCase(ALICE, useCaseId))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(keys.useCase(AS_CAROL, useCaseId))?.isInvalidated).toBe(false)
  })
})
