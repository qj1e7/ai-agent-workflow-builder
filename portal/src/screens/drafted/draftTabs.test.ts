import { describe, expect, it } from 'vitest'
import approvalOff from '../../../../contracts/fixtures/builder/drafted.approval-off.json'
import askAbove from '../../../../contracts/fixtures/builder/drafted.ask-above.json'
import checkNotFound from '../../../../contracts/fixtures/builder/drafted.check-not-found.json'
import inN8n from '../../../../contracts/fixtures/builder/drafted.in-n8n.json'
import question from '../../../../contracts/fixtures/builder/drafted.question.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import simulated from '../../../../contracts/fixtures/builder/drafted.simulated.json'
import type { DraftedWorkflowView, RefinementView } from '../../api/types'
import { CARD_ORDER, DRAFT_TABS, openingTab, shownTab, tabsNeedingYou, type PieceId } from './draftTabs'

const READY = ready as DraftedWorkflowView
const QUESTION = question as DraftedWorkflowView
const SIMULATED = simulated as DraftedWorkflowView
const OFFERED: RefinementView = { state: 'offered', said: 'A case failed. I can change the draft where it failed.', rounds: [], revision: null, ends_by: null, can_start: true }
const withSimulation = (state: 'not_run' | 'not_finished' | 'running' | 'unavailable'): DraftedWorkflowView => ({ ...READY, simulation: { ...SIMULATED.simulation!, state, cases: [], tried: 0 } })

describe('the draft pane’s tabs', () => {
  it('are Steps, Overview, Safety check and Checks, in that order', () => {
    expect(DRAFT_TABS.map((tab) => tab.label)).toEqual(['Steps', 'Overview', 'Safety check', 'Checks'])
  })

  it('hold each piece of the draft in exactly one tab, and the whole card shows every piece but the canvas', () => {
    const placed = DRAFT_TABS.flatMap((tab) => tab.sections)
    expect(new Set(placed).size).toBe(placed.length)
    const shown: PieceId[] = [...CARD_ORDER, 'canvas']
    expect([...placed].sort()).toEqual([...shown].sort())
  })

  it('put each piece where a reader looks for it', () => {
    const at = (id: PieceId) => DRAFT_TABS.find((tab) => tab.sections.includes(id))?.label
    expect(at('runLine')).toBe('Steps')
    expect(at('inShort')).toBe('Overview')
    expect(at('settings')).toBe('Overview')
    expect(at('riskNotes')).toBe('Safety check')
    expect(at('checksBeforeDeploy')).toBe('Safety check')
    expect(at('simulation')).toBe('Checks')
    expect(at('refinement')).toBe('Checks')
  })
})

describe('the tab the pane opens on', () => {
  it('is Steps for a draft nobody has to look at twice', () => {
    expect(openingTab(READY)).toBe('steps')
    expect(openingTab(approvalOff as DraftedWorkflowView)).toBe('steps')
  })

  it('is Steps while practice runs, and when it is not set up here', () => {
    expect(openingTab(withSimulation('running'))).toBe('steps')
    expect(openingTab(withSimulation('unavailable'))).toBe('steps')
  })

  it('is Checks when a case failed', () => {
    expect(openingTab(SIMULATED)).toBe('checks')
  })

  it('is Checks when practice could not run or gave no answer', () => {
    expect(openingTab(withSimulation('not_run'))).toBe('checks')
    expect(openingTab(withSimulation('not_finished'))).toBe('checks')
  })

  it('is Checks when a refinement is offered, and Steps when it cannot be started', () => {
    expect(openingTab({ ...READY, refinement: OFFERED })).toBe('checks')
    expect(openingTab({ ...READY, refinement: { ...OFFERED, can_start: false } })).toBe('steps')
  })

  it('is Overview while the draft asks a question, where the question is', () => {
    expect(openingTab(QUESTION)).toBe('overview')
    expect(DRAFT_TABS.find((tab) => tab.id === 'overview')?.sections).toContain('settings')
  })

  it('is Steps for a question once the draft is in n8n or no longer a draft, as nothing then asks', () => {
    expect(openingTab({ ...QUESTION, in_n8n: (inN8n as DraftedWorkflowView).in_n8n })).toBe('steps')
    expect(openingTab({ ...QUESTION, state: 'waiting' })).toBe('steps')
  })
})

describe('the tab the pane shows', () => {
  const next = (view: DraftedWorkflowView): DraftedWorkflowView => ({ ...view, revision: QUESTION.revision + 1 })

  it('is the opening tab on the first revision the pane shows', () => {
    expect(shownTab(QUESTION, null)).toBe('overview')
    expect(shownTab(READY, null)).toBe('steps')
  })

  it('is the tab it showed on the same revision, such as the person’s choice, even where the draft asks', () => {
    expect(shownTab(QUESTION, { revision: QUESTION.revision, tab: 'steps' })).toBe('steps')
  })

  it('moves to the next question when an answer makes a new revision that asks again', () => {
    expect(shownTab(next(QUESTION), { revision: QUESTION.revision, tab: 'steps' })).toBe('overview')
  })

  it('stays where it was on a newer revision that asks nothing, so an answer to the last question leaves the person in Overview', () => {
    expect(shownTab(next(READY), { revision: QUESTION.revision, tab: 'overview' })).toBe('overview')
    expect(shownTab(next(READY), { revision: QUESTION.revision, tab: 'safety' })).toBe('safety')
  })

  it('moves to Checks when a newer revision’s practice failed', () => {
    expect(shownTab(next(SIMULATED), { revision: QUESTION.revision, tab: 'overview' })).toBe('checks')
  })
})

describe('the tabs that wait for the person', () => {
  it('is none for a draft with nothing to fix', () => {
    expect([...tabsNeedingYou(READY, {})]).toEqual([])
  })

  it('marks Checks for a failed check, and Safety check for a system that does not answer', () => {
    expect([...tabsNeedingYou(SIMULATED, {})]).toEqual(['checks'])
    expect([...tabsNeedingYou(checkNotFound as DraftedWorkflowView, {})]).toContain('safety')
  })

  it('marks Overview for an open question, and for a number that is not one', () => {
    expect([...tabsNeedingYou(question as DraftedWorkflowView, {})]).toContain('overview')
    const view = askAbove as DraftedWorkflowView
    expect([...tabsNeedingYou(view, {})]).not.toContain('overview')
    const setting = view.settings.find((one) => one.number?.above != null)
    expect(setting).toBeDefined()
    expect([...tabsNeedingYou(view, { [setting!.id]: 'many' })]).toContain('overview')
  })
})
