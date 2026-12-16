import { describe, expect, it } from 'vitest'
import agentUseCase from '../../../../contracts/fixtures/cards/use-case.json'
import askAbove from '../../../../contracts/fixtures/builder/use-case.ask-above.json'
import type { UseCaseView } from '../../api/types'
import { templateLine } from './line'

const AGENTS = agentUseCase as UseCaseView
const ABOVE = askAbove as UseCaseView
const EVERY_DAY = { day: 'every_day', at: '08:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null } as const

describe('the workflow’s own line, the run line before any run', () => {
  it('draws the workflow’s steps, with a tag only under a step that reads or writes', () => {
    const line = templateLine({ ...AGENTS, schedule: EVERY_DAY })
    expect(line.map((step) => [step.label, step.under])).toEqual([
      ['Daily 8:00', { kind: 'note', text: '' }],
      ['Check release', { kind: 'note', text: 'Reads only' }],
      ['Ask an Approver', { kind: 'note', text: '' }],
      ['Create Jira tickets', { kind: 'note', text: 'Writes after approval' }],
    ])
  })

  it('says who can approve under an Ask an Approver step, for the number it asks', () => {
    const two = { ...AGENTS, plan: AGENTS.plan.map((block) => (block.kind === 'approval' ? { ...block, approvers: 2 } : block)) }
    const under = (useCase: typeof two) => templateLine(useCase, (approvers) => `asks ${approvers}`).find((step) => step.label === 'Ask an Approver')?.under
    expect(under(AGENTS)).toEqual({ kind: 'note', text: 'asks 1' })
    expect(under(two)).toEqual({ kind: 'note', text: 'asks 2' })
  })

  it('ADR 0070: says the number under a step that asks only above one, and nothing more under one that asks every time', () => {
    const under = (useCase: UseCaseView) => templateLine(useCase, () => 'Bob or Dan').find((step) => step.label === 'Ask an Approver')?.under
    expect(under(ABOVE)).toEqual({ kind: 'note', text: 'Bob or Dan, above 20 records' })
    const one = { ...ABOVE, plan: ABOVE.plan.map((block) => (block.kind === 'approval' ? { ...block, asks_above: 1 } : block)) }
    expect(under(one)).toEqual({ kind: 'note', text: 'Bob or Dan, above 1 record' })
    const every = { ...ABOVE, plan: ABOVE.plan.map((block) => (block.kind === 'approval' ? { ...block, asks_above: null } : block)) }
    expect(under(every)).toEqual({ kind: 'note', text: 'Bob or Dan' })
  })

  it('says Writes after approval only where an Ask an Approver step stands before the write', () => {
    const noGate = { ...AGENTS, plan: AGENTS.plan.filter((block) => block.kind !== 'approval') }
    expect(templateLine(noGate).map((step) => step.under)).toEqual([
      { kind: 'note', text: '' },
      { kind: 'note', text: 'Reads only' },
      { kind: 'note', text: 'Writes' },
    ])
  })

  it('names the start Run now while the workflow has no schedule, and never guesses a time', () => {
    expect(templateLine(AGENTS)[0]?.label).toBe('Run now')
  })

  it('shows every step as not reached yet, since no run is going', () => {
    expect(new Set(templateLine(AGENTS).map((step) => step.state))).toEqual(new Set(['todo']))
  })

  it('puts the agent’s face above its step', () => {
    expect(templateLine(AGENTS)[1]?.agent).toEqual({ id: 'version_checker', display: 'Version checker' })
  })
})
