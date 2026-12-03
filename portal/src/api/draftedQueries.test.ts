import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import deploying from '../../../contracts/fixtures/builder/planner-deploy.deploying.json'
import on from '../../../contracts/fixtures/builder/planner-deploy.on.json'
import ready from '../../../contracts/fixtures/builder/planner-deploy.ready.json'
import testFailed from '../../../contracts/fixtures/builder/planner-deploy.test-failed.json'
import waiting from '../../../contracts/fixtures/builder/planner-deploy.waiting.json'
import type { ApiClient } from './client'
import { deployPlannerOptions, plannerDeployKey, plannerMoving } from './draftedQueries'
import type { PlannerDeployView } from './types'

const view = (fixture: unknown) => fixture as PlannerDeployView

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
  it('posts to the workflow’s deploy route with nothing else, and holds the platform’s answer for the card to read', async () => {
    const queryClient = new QueryClient()
    const sent: unknown[] = []
    const client = { POST: (path: string, init: unknown) => (sent.push([path, init]), Promise.resolve({ data: view(waiting), response: { ok: true, status: 200 } })) } as unknown as ApiClient
    const options = deployPlannerOptions(client, queryClient, 'me', 'uc_01JD0')

    options.onSuccess(await options.mutationFn())

    expect(sent).toEqual([['/api/v1/use-cases/{use_case_id}/deploy', { params: { path: { use_case_id: 'uc_01JD0' } } }]])
    expect(queryClient.getQueryData(plannerDeployKey('me', 'uc_01JD0'))).toEqual(view(waiting))
  })
})
