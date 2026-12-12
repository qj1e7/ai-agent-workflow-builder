import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import opened from '../../../../contracts/fixtures/builder/change.open.json'
import checked from '../../../../contracts/fixtures/builder/change.checked.json'
import fixed from '../../../../contracts/fixtures/builder/change.fixed.json'
import type { ChangeView, WorkflowChangeOut } from '../../api/types'
import { clicksByLabel, pressByLabel } from '../../ui/testing'
import { ChangeBanner } from './Change'
import { DONE_IN_SANDBOX } from './sandboxChange'

const world = vi.hoisted<{ answer: unknown; pressed: string[] }>(() => ({ answer: null, pressed: [] }))

vi.mock('../../ui/Button', async (importOriginal) => (await import('../../ui/testing')).recordingButtons(await importOriginal()))
vi.mock('../../api/changeQueries', () => ({
  useOpenChange: () => ({ isPending: false, mutate: () => undefined }),
  useChangePress: () => ({
    isPending: false,
    variables: undefined,
    mutateAsync: (what: string) => {
      world.pressed.push(what)
      return Promise.resolve(world.answer)
    },
  }),
}))
vi.mock('../../api/context', () => ({ useErrorWords: () => () => 'Something went wrong.' }))
vi.mock('../../api/queries', async (importOriginal) => ({ ...(await importOriginal<object>()), useMe: () => ({ data: undefined }) }))

const OPEN = opened as unknown as ChangeView
const OFFER: WorkflowChangeOut = { use_case_id: OPEN.use_case_id, sandbox: 'available', can_change: true, why_not: null, change: { ...OPEN, can_done: true } }
const KEPT = 'Kept as version 2 of the draft. Deploy it to live when it’s ready.'

async function done(answer: unknown): Promise<string[]> {
  world.answer = answer
  const said: string[] = []
  renderToStaticMarkup(<ChangeBanner useCaseId={OPEN.use_case_id} offer={OFFER} primary say={(text) => said.push(text)} />)
  pressByLabel(DONE_IN_SANDBOX)
  await Promise.resolve()
  await Promise.resolve()
  return said
}

describe('Done in the sandbox', () => {
  beforeEach(() => {
    clicksByLabel.clear()
    world.pressed.length = 0
  })

  it('says which version of a draft it kept, since the panel leaves with the copy (I1)', async () => {
    expect(await done({ ...OPEN, state: 'abandoned', said: KEPT, can_done: false })).toEqual([KEPT])
    expect(world.pressed).toEqual(['done'])
  })

  it('says nothing more for a live workflow, whose panel stays with the result', async () => {
    expect(await done(checked)).toEqual([])
  })
})

describe('a change Fix it for me fixed', () => {
  it('lists what the fix set after what differs from the version in use (I27)', () => {
    const change = { ...(fixed as unknown as ChangeView), refinement: null, simulation: null }
    const offer: WorkflowChangeOut = { ...OFFER, change }
    const html = renderToStaticMarkup(<ChangeBanner useCaseId={change.use_case_id} offer={offer} primary say={() => undefined} />)
    const lines = [...html.matchAll(/<li>([^<]*)<\/li>/g)].map((m) => m[1])
    expect(lines).toEqual([...change.changes, 'Fix it for me changed “Newer?”: the check is “is true” again.'])
  })
})
