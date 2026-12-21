import { describe, expect, it } from 'vitest'
import askAbove from '../../../../contracts/fixtures/builder/use-case.ask-above.json'
import agentUseCase from '../../../../contracts/fixtures/builder/use-case.json'
import type { UseCaseView } from '../../api/types'
import { overviewFacts } from './Overview'
import { tabOf } from './pageTabs'
import { toolOf } from './ToolTile'

const USE_CASE = agentUseCase as UseCaseView

describe('the Overview', () => {
  it('gives When, Reads, Then and During a run from the plan the page already holds, and nothing it has no data for', () => {
    const facts = overviewFacts(USE_CASE)
    expect(facts.map(([label]) => label)).toEqual(['When', 'Reads', 'Then', 'During a run'])
    expect(Object.fromEntries(facts)).toMatchObject({ Reads: 'Read every source', Then: 'Create Jira tickets', 'During a run': 'An Approver every time' })
    expect(facts.map(([label]) => label)).not.toContain('Risk')
  })

  it('says two Approvers, and a number a step asks above', () => {
    const plan = USE_CASE.plan.map((block) => (block.kind === 'approval' ? { ...block, approvers: 2, asks_above: 20 } : block))
    expect(Object.fromEntries(overviewFacts({ ...USE_CASE, plan }))['During a run']).toBe('Two Approvers, one after the other, above 20 records')
  })

  it('F06: never lists a step the checker can’t describe as a read, and names it under Effects unknown', () => {
    const facts = Object.fromEntries(overviewFacts(askAbove as UseCaseView))
    expect(facts['Reads']).toBeUndefined()
    expect(facts['Effects unknown']).toMatchObject([
      { key: 'step_1', name: 'Find old incidents' },
      { key: 'step_3', name: 'Resolve incidents' },
    ])
  })

  it('F06: lists a step as a read only when the checker tags it Reads, and keeps any other step visible', () => {
    const plan = (askAbove as UseCaseView).plan.map((block) =>
      block.key === 'step_1' ? { ...block, description: 'Reads PagerDuty' } : block.key === 'step_3' ? { ...block, description: 'Posts in Slack' } : block,
    )
    const facts = Object.fromEntries(overviewFacts({ ...(askAbove as UseCaseView), plan }))
    expect(facts).toMatchObject({ Reads: 'Find old incidents', 'Other steps': 'Resolve incidents (Posts in Slack)' })
    expect(facts['Effects unknown']).toBeUndefined()
  })

  it('leaves out the rows a plan has no steps for', () => {
    expect(overviewFacts({ ...USE_CASE, plan: [] }).map(([label]) => label)).toEqual(['When'])
  })
})

describe('the page tabs', () => {
  it('lands on the Overview for any address that is not a tab', () => {
    expect(tabOf(null)).toBe('overview')
    expect(tabOf('nonsense')).toBe('overview')
    expect(tabOf('steps')).toBe('steps')
    expect(tabOf('history')).toBe('history')
  })
})

describe('the row’s tool tile', () => {
  it('names a tool only when the agents’ values name it', () => {
    const agent = { card_id: 'c', card_version: 1, name: 'A', values: { 'GitHub repository': 'a/b', 'Jira project': 'X' } }
    expect(toolOf({ agents: [agent] })).toBe('GitHub')
    expect(toolOf({ agents: [{ ...agent, values: { 'Jira project': 'X' } }] })).toBe('Jira')
    expect(toolOf({ agents: [] })).toBeNull()
  })
})
