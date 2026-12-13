import { beforeEach, describe, expect, it, vi } from 'vitest'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import planner from '../../../../contracts/fixtures/builder/planner-deploy.ready.json'
import draft from '../../../../contracts/fixtures/builder/use-case.draft.json'
import type { DraftedWorkflowView, PlannerDeployView, UseCaseView } from '../../api/types'
import { Button } from '../../ui/Button'
import { testHooks } from '../../ui/testHooks'
import { buttonIn, elementsOf, press } from '../../ui/testing'
import { SEND_FOR_APPROVAL } from '../drafted/send'
import { useDraft } from './DraftActions'
import type { Viewer } from './workflow'

vi.mock('react', async (importOriginal) => (await import('../../ui/testHooks')).withTestHooks(await importOriginal<object>()))

/** What the platform holds for the page, and every press the page sent, with what it named. */
const world = vi.hoisted(() => ({
  drafted: undefined as DraftedWorkflowView | undefined,
  planner: undefined as PlannerDeployView | undefined,
  sent: [] as { readonly to: string; readonly input: unknown }[],
}))

vi.mock('../../api/draftedQueries', () => {
  const pressing = (to: string) => () => ({ isPending: false, mutateAsync: (input: unknown) => Promise.resolve(world.sent.push({ to, input })) })
  const idle = () => ({ isPending: false, mutateAsync: () => Promise.resolve(undefined) })
  return {
    useDrafted: () => ({ data: world.drafted, refetch: () => Promise.resolve({ data: world.drafted }) }),
    useRefine: idle,
    useSimulateAgain: idle,
    usePlannerDeploy: () => ({ data: world.planner }),
    useDeployDrafted: pressing('drafted'),
    useDeployPlanner: pressing('planner'),
  }
})
vi.mock('../../api/workflowQueries', () => ({
  useUseCaseSimulation: () => ({ data: undefined, refetch: () => Promise.resolve({ data: undefined }) }),
  useUseCaseSimulateAgain: () => ({ mutateAsync: () => Promise.resolve(undefined) }),
}))
vi.mock('react-router', () => ({ useNavigate: () => () => undefined }))
vi.mock('../../api/queries', () => ({ useStartRun: () => ({ isPending: false, mutate: () => undefined }) }))
vi.mock('../../api/context', () => ({ useErrorWords: () => () => 'Something went wrong.' }))
vi.mock('../../ui/fromChat', () => ({ useChatNavigate: () => () => undefined }))

const ALICE: Viewer = { id: 'alice', operator: true, approver: false }
const DRAWN = 'the digest of the version the page drew'
const DRAFT = { ...(draft as UseCaseView), digest: DRAWN }

const pressDeploy = (useCase: UseCaseView) => {
  const shown = testHooks.draw(() => useDraft(useCase, ALICE))
  press(buttonIn(elementsOf(shown?.buttons, [Button]), SEND_FOR_APPROVAL))
}

describe('Send for approval on a draft’s page', () => {
  beforeEach(() => {
    testHooks.reset()
    world.sent.length = 0
    world.drafted = undefined
    world.planner = undefined
  })

  it('names the version the page drew for a workflow the Planner laid out', () => {
    world.planner = { ...(planner as PlannerDeployView), can_deploy: true }

    pressDeploy(DRAFT)

    expect(world.sent).toEqual([{ to: 'planner', input: DRAWN }])
  })

  it('names the version the page drew beside the revision for a draft a drafted workflow set up', () => {
    world.drafted = { ...(ready as DraftedWorkflowView), can_deploy: true, revision: 2 }

    pressDeploy({ ...DRAFT, drafted_id: (ready as DraftedWorkflowView).drafted_id })

    expect(world.sent).toEqual([{ to: 'drafted', input: { revision: 2, digest: DRAWN } }])
  })
})
