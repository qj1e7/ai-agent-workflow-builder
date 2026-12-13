import type { ReactElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import planner from '../../../../contracts/fixtures/builder/planner-deploy.ready.json'
import draft from '../../../../contracts/fixtures/builder/use-case.draft.json'
import type { PlannerDeployView, UseCaseView } from '../../api/types'
import type { SetUp } from '../../api/workflowQueries'
import { testHooks } from '../../ui/testHooks'
import { press, type Drawn } from '../../ui/testing'
import { Building } from './Building'

vi.mock('react', async (importOriginal) => (await import('../../ui/testHooks')).withTestHooks(await importOriginal<object>()))

/** What the platform holds for the card, and every Deploy to live the card sent, with what it named. */
const world = vi.hoisted(() => ({ useCase: undefined as UseCaseView | undefined, planner: undefined as PlannerDeployView | undefined, sent: [] as unknown[] }))

vi.mock('../../api/draftedQueries', () => ({
  usePlannerDeploy: () => ({ data: world.planner, isError: false }),
  useDeployPlanner: () => ({ isPending: false, mutateAsync: (input: unknown) => Promise.resolve(world.sent.push(input)) }),
}))
vi.mock('../../api/queries', () => ({ useUseCase: () => ({ data: world.useCase, isError: false }) }))
vi.mock('../../api/workflowQueries', () => ({
  useSetUp: () => ({ created: { build_log: [], approval_steps: [] }, at: 0 }) as unknown as SetUp,
  useUseCaseSimulation: () => ({ data: undefined, refetch: () => Promise.resolve({ data: undefined }) }),
  useUseCaseSimulateAgain: () => ({ mutateAsync: () => Promise.resolve(undefined) }),
}))
vi.mock('react-router', () => ({ useNavigate: () => () => undefined }))
vi.mock('../../api/context', () => ({ useErrorWords: () => () => 'Something went wrong.' }))
vi.mock('../../ui/motion', () => ({ motionAllowed: () => false }))
vi.mock('../../ui/sidePanel', () => ({ useShownInPanel: () => false }))
vi.mock('./autoOpen', () => ({ useShowBesideOnWide: () => undefined }))
vi.mock('./primary', () => ({ useMainButton: () => 'primary' }))

const DRAWN = 'the digest of the version the card drew'

describe('Send for approval on the set-up card', () => {
  beforeEach(() => {
    testHooks.reset()
    world.sent.length = 0
  })

  it('names the version the card drew', () => {
    world.useCase = { ...(draft as UseCaseView), digest: DRAWN }
    world.planner = { ...(planner as PlannerDeployView), can_deploy: true, deploy: null }

    const card = testHooks.draw(() => Building({ useCaseId: 'uc_1', title: 'Release check', parts: [], newAgents: [], draftKept: false })) as ReactElement<{ actions: Drawn }>
    press(card.props.actions)

    expect(world.sent).toEqual([DRAWN])
  })

  it('waits until it knows the version it drew', () => {
    world.useCase = { ...(draft as UseCaseView), digest: null }
    world.planner = { ...(planner as PlannerDeployView), can_deploy: true, deploy: null }

    const card = testHooks.draw(() => Building({ useCaseId: 'uc_1', title: 'Release check', parts: [], newAgents: [], draftKept: false })) as ReactElement<{ actions: Drawn }>
    press(card.props.actions)

    expect(card.props.actions.props['disabled']).toBe(true)
    expect(world.sent).toEqual([])
  })
})
