import type { ReactElement, ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { StartDrafting } from '../../api/draftedQueries'
import type { Outcome } from '../../api/latch'
import type { DraftedWorkflowView } from '../../api/types'
import { testHooks } from '../../ui/testHooks'
import { AnyBlockLink } from './AnyBlockLink'
import { ANY_BLOCK } from './drafted'

vi.mock('react', async (importOriginal) => (await import('../../ui/testHooks')).withTestHooks(await importOriginal<object>()))

const world = vi.hoisted(() => ({
  asker: 'operator',
  discovery: false,
  sent: [] as { vars: StartDrafting; outcome: Outcome<DraftedWorkflowView> }[],
  shown: [] as string[],
  said: [] as string[],
}))

vi.mock('../../api/draftedQueries', () => ({
  useStartDrafting: () => ({ isPending: false, mutate: (vars: StartDrafting, outcome: Outcome<DraftedWorkflowView>) => world.sent.push({ vars, outcome }) }),
}))
vi.mock('../home/asker', () => ({ useAsker: () => world.asker }))
vi.mock('../home/primary', () => ({ useMainButton: () => 'primary' }))
vi.mock('../home/ChatProvider', () => ({
  usePlanner: () => world.discovery ? { plan: null, tell: (action: string, text: string) => world.said.push(action, text) } : null,
  useShowDraft: () => (draftedId: string) => {
    world.shown.push(draftedId)
    world.said.push(`shown ${draftedId}`)
  },
}))
vi.mock('../home/handOver', () => ({ useHandOver: () => ({ join: () => () => undefined, handOver: () => world.said.push('handed over') }) }))
vi.mock('../../api/context', () => ({ useErrorWords: () => () => 'I couldn’t reach the platform.' }))

type Drawn = ReactElement<{ children: ReactNode[] }>
type Pressable = ReactElement<{ onClick: () => void; children: ReactNode }>

const WORDS = 'Every Monday,  email the release notes to the team '
const draw = (words: string | null) => testHooks.draw(() => AnyBlockLink({ words })) as Drawn | null
const linkOf = (drawn: Drawn | null) => drawn?.props.children[0] as Pressable

describe('pressing Build it with any n8n block', () => {
  beforeEach(() => {
    testHooks.reset()
    world.asker = 'operator'
    world.discovery = false
    world.sent.length = 0
    world.shown.length = 0
    world.said.length = 0
  })

  it('sends the words unchanged, once for two quick presses, and shows the drafted card it started once the answer’s cards gave way', () => {
    const link = linkOf(draw(WORDS))
    expect(link.props.children).toBe(ANY_BLOCK)
    link.props.onClick()
    link.props.onClick()
    expect(world.sent.map((sent) => sent.vars.words)).toEqual([WORDS])
    expect(world.sent[0]?.vars.idempotencyKey).toEqual(expect.any(String))
    world.sent[0]?.outcome.onSuccess?.({ drafted_id: 'dw_1' } as DraftedWorkflowView)
    expect(world.shown).toEqual(['dw_1'])
    expect(world.said, 'the answer’s cards give way before the drafted card makes them older').toEqual(['handed over', 'shown dw_1'])
  })

  it('offers a primary reminder action only when the user has words to hand over', () => {
    const action = 'Prepare reminder draft'
    const drawReminder = (words: string | null) => testHooks.draw(() => AnyBlockLink({ words, action })) as Drawn | null
    expect(drawReminder(null)).toBeNull()
    const button = linkOf(drawReminder(WORDS))
    expect(button.props).toMatchObject({ variant: 'primary', children: action })
    expect(world.sent).toHaveLength(0)
    button.props.onClick()
    button.props.onClick()
    expect(world.sent.map(sent => sent.vars.words)).toEqual([WORDS])
    world.sent[0]?.outcome.onSuccess?.({ drafted_id: 'dw_2' } as DraftedWorkflowView)
    expect(world.said).toEqual(['handed over', 'shown dw_2'])
  })

  it('routes enrolled reminders through review without starting the drafter', () => {
    world.discovery = true
    const button = testHooks.draw(() => AnyBlockLink({ words: WORDS, action: 'Prepare reminder draft' })) as Pressable
    expect(button.props.children).toBe('Review this request')
    button.props.onClick()
    expect(world.said).toEqual(['general', WORDS])
    expect(world.sent).toEqual([])
  })

  it('says why when the platform refuses, and draws nothing without words or for an Approver', () => {
    linkOf(draw(WORDS)).props.onClick()
    world.sent[0]?.outcome.onError?.(new Error('down'))
    expect(world.said, 'a refused start hands nothing over').toEqual([])
    expect(JSON.stringify(draw(WORDS))).toContain('I couldn’t reach the platform.')
    expect(draw(null)).toBeNull()
    world.asker = 'approver'
    expect(draw(WORDS)).toBeNull()
  })
})
