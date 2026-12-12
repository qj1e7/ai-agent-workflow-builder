import type { ReactElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { DraftedItemView, Me } from '../../api/types'
import { testHooks } from '../../ui/testHooks'
import { WorkflowRoute } from './WorkflowPage'

vi.mock('react', async (importOriginal) => (await import('../../ui/testHooks')).withTestHooks(await importOriginal<object>()))

/** What the page asked the platform for, and what the platform has answered so far. */
const world = vi.hoisted(() => ({
  me: undefined as Me | undefined,
  drafted: undefined as DraftedItemView[] | undefined,
  asked: [] as string[],
}))

vi.mock('react-router', async (importOriginal) => ({ ...(await importOriginal<object>()), useParams: () => ({ useCaseId: 'uc_dw01' }) }))
vi.mock('../../api/queries', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  useMe: () => ({ data: world.me, isPending: world.me === undefined, isError: false }),
  useUseCase: (useCaseId: string, enabled: boolean) => {
    if (enabled) world.asked.push(`workflow ${useCaseId}`)
    return { data: undefined, isError: false, isPending: true, dataUpdatedAt: 0, errorUpdatedAt: 0 }
  },
}))
vi.mock('../../api/draftedQueries', () => ({
  useDraftedList: ({ enabled, useCaseId }: { enabled: boolean; useCaseId: string }) => {
    if (enabled) world.asked.push(`draft of ${useCaseId}`)
    return { data: enabled ? world.drafted : undefined, isPending: world.drafted === undefined, isError: false }
  },
}))
vi.mock('../../ui/focus', () => ({ useFocusAfterReread: () => () => undefined }))

const CAROL: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true, n8n_access: true, time_zone: 'Asia/Singapore' }
const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver'], on_list: true, n8n_access: false, time_zone: 'Asia/Singapore' }
const UNSENT: DraftedItemView = { drafted_id: 'dw_01', use_case_id: 'uc_dw01', name: 'Weekly LangGraph releases to Teams', state: 'draft', in_n8n: false, saved_at: '2026-11-04T06:24:00Z', sent_at: null }

/** The route, drawn out once: what it asked for, and where it sends the person. */
function open() {
  world.asked.length = 0
  const loader = testHooks.draw(() => WorkflowRoute({ now: new Date('2026-11-08T10:00:00+08:00') })) as ReactElement<object>
  const drawn = testHooks.draw(() => (loader.type as (props: object) => ReactElement<{ to?: string }>)(loader.props))
  return { asked: [...world.asked], to: drawn.props.to ?? null }
}

describe('the address a drafted workflow’s Sticky Note in n8n links to', () => {
  beforeEach(() => {
    testHooks.reset()
    world.me = undefined
    world.drafted = undefined
  })

  it('looks the draft up first for an Operator, and goes to it without asking for a workflow that isn’t there yet', () => {
    expect(open().asked, 'who they are is not known yet').toEqual([])
    world.me = CAROL
    expect(open().asked).toEqual(['draft of uc_dw01'])
    world.drafted = [UNSENT]
    expect(open()).toEqual({ asked: ['draft of uc_dw01'], to: '/?drafted=dw_01' })
  })

  it('asks for the workflow once no draft becomes it, and at once for an Approver, who has no drafts', () => {
    world.me = CAROL
    world.drafted = []
    expect(open().asked).toEqual(['draft of uc_dw01', 'workflow uc_dw01'])
    world.me = BOB
    expect(open().asked).toEqual(['workflow uc_dw01'])
  })
})
