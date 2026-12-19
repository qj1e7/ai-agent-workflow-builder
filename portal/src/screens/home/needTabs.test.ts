import { describe, expect, it } from 'vitest'
import aliceHome from '../../../../contracts/fixtures/builder/home.alice.json'
import type { HomeOut } from '../../api/types'
import { approvalNeedsOf, needsOf } from './home'
import { inTab, tabOf } from './needTabs'

const needs = needsOf(aliceHome as unknown as HomeOut).shown

describe('Home’s Needs you tabs', () => {
  it('puts every row under exactly one of Approvals, Issues and Follow-ups, and All holds them all', () => {
    for (const need of needs) {
      expect(inTab(need, 'All')).toBe(true)
      expect(['Approvals', 'Issues', 'Follow-ups'].filter((tab) => inTab(need, tab as 'Issues'))).toEqual([tabOf(need)])
    }
  })

  it('has under Approvals what Approvals itself lists, so View all there is honest', () => {
    const home = aliceHome as unknown as HomeOut
    expect(approvalNeedsOf(home).shown.map((need) => need.key)).toEqual(needs.filter((need) => tabOf(need) === 'Approvals').map((need) => need.key))
  })

  it('puts a stopped run under Issues and a reply under Follow-ups', () => {
    expect(tabOf(needs.find((need) => need.kind === 'stopped')!)).toBe('Issues')
    expect(tabOf(needs.find((need) => need.kind === 'reply')!)).toBe('Follow-ups')
  })
})
