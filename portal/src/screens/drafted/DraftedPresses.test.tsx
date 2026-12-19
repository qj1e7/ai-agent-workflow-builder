import { isValidElement, type ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import open from '../../../../contracts/fixtures/builder/drafted.sandbox-open.json'
import readBack from '../../../../contracts/fixtures/builder/drafted.sandbox-read-back.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import simulated from '../../../../contracts/fixtures/builder/drafted.simulated.json'
import type { Outcome } from '../../api/latch'
import type { DraftedWorkflowView } from '../../api/types'
import { Button } from '../../ui/Button'
import { Card } from '../../ui/Card'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { testHooks } from '../../ui/testHooks'
import { buttonIn, press, wordsOf, type Drawn } from '../../ui/testing'
import { DraftedCard } from './DraftedCard'
import { DONE, EDIT_IN_SANDBOX, STOP_EDITING } from './drafted'

// The card is drawn outside the chat here, where nothing opens a side panel, so it is the whole card.
vi.mock('react', async (importOriginal) => ({ ...(await import('../../ui/testHooks')).withTestHooks(await importOriginal<object>()), useContext: () => null }))

interface Asked {
  readonly hook: string
  readonly outcome?: Outcome<DraftedWorkflowView>
  readonly answer?: { resolve: (view: DraftedWorkflowView) => void; reject: (error: unknown) => void }
}

/**
 * The platform behind the card. Each mutation hook notes that its component was drawn. An answer draws the card again from it, and
 * then, as TanStack Query 5 does, mutate()'s own callbacks run only for a component still drawn, while mutateAsync()'s promise
 * always settles.
 */
const world = vi.hoisted(() => ({
  view: undefined as DraftedWorkflowView | undefined,
  drawn: new Set<string>(),
  asked: [] as Asked[],
  tab: [] as string[],
  shown: [] as string[],
  changes: [] as { draftedId: string; words: string; revision: number }[],
}))

vi.mock('../../api/draftedQueries', () => {
  const mutation = (hook: string) => () => {
    world.drawn.add(hook)
    return {
      isPending: false,
      mutate: (_input: unknown, outcome: Outcome<DraftedWorkflowView>) => world.asked.push({ hook, outcome }),
      mutateAsync: () => new Promise<DraftedWorkflowView>((resolve, reject) => world.asked.push({ hook, answer: { resolve, reject } })),
    }
  }
  return {
    useChangeDrafted: () => {
      world.drawn.add('change')
      return {
        isPending: false,
        mutateAsync: (input: { draftedId: string; words: string; revision: number }) => {
          world.changes.push(input)
          return new Promise<DraftedWorkflowView>((resolve, reject) => world.asked.push({ hook: 'change', answer: { resolve, reject } }))
        },
      }
    },
    useDrafted: () => ({ data: world.view, isError: false, refetch: () => undefined }),
    useEditInN8n: mutation('edit'),
    useDoneInN8n: mutation('done'),
    useStopInN8n: mutation('stop'),
    useDiscardDrafted: mutation('discard'),
    useDeployDrafted: mutation('deploy'),
    useSimulateAgain: mutation('simulate again'),
    useRefine: mutation('refine'),
  }
})
vi.mock('../../api/context', () => ({ useErrorWords: () => (error: unknown) => (error instanceof Error ? error.message : 'Something went wrong.') }))
vi.mock('../../api/queries', () => ({ useUseCase: () => ({ data: undefined }) }))
vi.mock('../home/primary', () => ({ useMainButton: () => 'primary' }))
vi.mock('../home/ChatProvider', () => ({
  useAskForChange: () => () => undefined,
  useShowRevision: () => (draftedId: string, revision: number) => world.shown.push(`${draftedId} revision ${String(revision)}`),
}))
vi.mock('../../ui/newTab', () => ({ openPendingTab: () => ({ go: (url: string) => world.tab.push(`go ${url}`), close: () => world.tab.push('close') }) }))

/** The card's own parts are not exported, so they are drawn out by name, with the shared chrome, as React would draw them. */
const PARTS = new Set(['Revision', 'ApprovalSteps', 'PartsList', 'Foot', 'InN8nActions', 'EditInN8n', 'StopEditing', 'DiscardDrafted', 'TestRunDrafted', 'ProblemLine'])
const SHARED: readonly unknown[] = [Card, Button, ConfirmLine]

function elementsOf(node: ReactNode): Drawn[] {
  if (Array.isArray(node)) return node.flatMap((child: ReactNode) => elementsOf(child))
  if (!isValidElement<Drawn['props']>(node)) return []
  const type = node.type as ((props: unknown) => ReactNode) | string
  const drawOut = typeof type === 'function' && (PARTS.has(type.name) || SHARED.includes(type))
  const inside: ReactNode = drawOut ? type(node.props) : [node.props.children, node.props['actions'] as ReactNode]
  return [node, ...elementsOf(inside)]
}

const REVISION = 1
const draw = () => {
  world.drawn.clear()
  return testHooks.draw(() => elementsOf(DraftedCard({ draftedId: (world.view as DraftedWorkflowView).drafted_id, revision: REVISION })))
}
const flush = () => new Promise((done) => setTimeout(done, 0))

/** The platform answers every request asked so far with this view: the card is drawn from it before any callback runs. */
async function answer(view: DraftedWorkflowView) {
  world.view = view
  draw()
  for (const asked of world.asked.splice(0)) {
    if (asked.answer) asked.answer.resolve(view)
    else if (world.drawn.has(asked.hook)) {
      asked.outcome?.onSuccess?.(view)
      asked.outcome?.onSettled?.()
    }
  }
  await flush()
}

async function refuse(error: Error) {
  for (const asked of world.asked.splice(0)) {
    if (asked.answer) asked.answer.reject(error)
    else {
      asked.outcome?.onError?.(error)
      asked.outcome?.onSettled?.()
    }
  }
  await flush()
}

const alerts = (elements: readonly Drawn[]) => elements.filter((element) => element.props['role'] === 'alert').map((element) => wordsOf(element.props.children))

const READY = ready as DraftedWorkflowView
const SIMULATED = simulated as DraftedWorkflowView
const OPEN = open as DraftedWorkflowView
const READ_BACK = readBack as DraftedWorkflowView

describe('a press on the drafted card whose answer draws its button away', () => {
  beforeEach(() => {
    testHooks.reset()
    world.view = undefined
    world.asked.length = 0
    world.tab.length = 0
    world.shown.length = 0
    world.changes.length = 0
  })

  it('Edit in the sandbox sends the tab opened by the press to the editor, though the answer swaps the button for the sandbox ones', async () => {
    world.view = READY
    press(buttonIn(draw(), EDIT_IN_SANDBOX))
    await answer(OPEN)
    expect(world.drawn.has('edit'), 'the answer took the button away').toBe(false)
    expect(world.tab).toEqual([`go ${OPEN.in_n8n?.editor_url ?? ''}`])
  })

  it('Edit in the sandbox closes its tab when the platform refuses', async () => {
    world.view = READY
    press(buttonIn(draw(), EDIT_IN_SANDBOX))
    await refuse(new Error('Set your password for the sandbox n8n first.'))
    expect(world.tab).toEqual(['close'])
    expect(alerts(draw())).toEqual(['Set your password for the sandbox n8n first.'])
  })

  it('Done puts the new revision in the chat, though the answer settles this card into one line', async () => {
    world.view = OPEN
    press(buttonIn(draw(), DONE))
    await answer(READ_BACK)
    expect(world.drawn.has('done'), 'the older card settled').toBe(false)
    expect(world.shown).toEqual([`${READ_BACK.drafted_id} revision ${String(READ_BACK.card_revision)}`])
  })

  it('Stop editing clears what an earlier press said went wrong, though the answer takes Stop editing away', async () => {
    world.view = OPEN
    press(buttonIn(draw(), DONE))
    await refuse(new Error('I couldn’t read it back from the sandbox.'))
    expect(alerts(draw())).toEqual(['I couldn’t read it back from the sandbox.'])
    // Stop editing sits in More and asks first.
    const stop = draw()
      .flatMap((element) => (element.props['items'] as { key: string; label: string; onSelect: () => void }[] | undefined) ?? [])
      .find((item) => item.label === STOP_EDITING)
    stop?.onSelect()
    press(buttonIn(draw(), 'Yes, stop editing'))
    await answer({ ...OPEN, in_n8n: null, can_edit_in_n8n: true, can_deploy: true, can_discard: true })
    expect(world.drawn.has('stop'), 'the answer took Stop editing away').toBe(false)
    expect(alerts(draw())).toEqual([])
  })

  it('Send for approval asks for the deploy of this revision once practice passed, and says so when the platform refuses (ADR 0066)', async () => {
    const passed = SIMULATED.simulation!.cases.filter((one) => one.verdict === 'passed')
    world.view = { ...SIMULATED, simulation: { ...SIMULATED.simulation!, cases: passed, tried: passed.length, passed: passed.length, not_tried: [] } }
    press(buttonIn(draw(), 'Send for approval'))
    expect(world.asked.map((asked) => asked.hook), 'no Test run first: the practice result was already clear').toEqual(['deploy'])
    await refuse(new Error('It’s on its way to live, so it stays as it is.'))
    expect(alerts(draw())).toEqual(['It’s on its way to live, so it stays as it is.'])
  })

  it('Try again asks this revision’s practice again when nothing was tried, and sends nothing', () => {
    world.view = { ...SIMULATED, simulation: { ...SIMULATED.simulation!, state: 'not_run', said: 'It did not answer.', cases: [], tried: 0, passed: 0, not_tried: [], can_try_again: true } }
    press(buttonIn(draw(), 'Try again'))
    expect(world.asked.map((asked) => asked.hook)).toEqual(['simulate again'])
  })

  it('Remove the step asks for the change in words, as a typed change does, and puts the new revision in the chat', async () => {
    world.view = READY
    press(buttonIn(draw(), 'Remove the step before “Make the ticket”'))
    expect(world.changes).toEqual([{ draftedId: READY.drafted_id, words: 'Remove the approval step before “Make the ticket”.', revision: READY.revision }])
    await answer(READ_BACK)
    expect(world.shown).toEqual([`${READ_BACK.drafted_id} revision ${String(READ_BACK.card_revision)}`])
  })

  it('Put it back asks for the step to stand again, and says so when the platform refuses', async () => {
    world.view = { ...READY, approval_steps: [{ write: 'Make the ticket', kept: false, words: 'Nothing waits for an Approver on each run before each ticket is made.', from_words: false }] }
    press(buttonIn(draw(), 'Put it back before “Make the ticket”'))
    expect(world.changes.map((change) => change.words)).toEqual(['Put the approval step back before “Make the ticket”.'])
    await refuse(new Error('A newer revision is already drafting.'))
    expect(alerts(draw())).toEqual(['A newer revision is already drafting.'])
  })
})
