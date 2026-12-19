import { describe, expect, it } from 'vitest'
import { fromPage, openedFrom } from '../ui/fromList'
import { railMode } from './railLayout'
import { headerTitle, railCurrent, upFrom } from './routes'

describe('railCurrent', () => {
  it.each([
    ['/', 'home'],
    ['/workflows', 'workflows'],
    ['/workflows/uc_1', 'workflows'],
    ['/activity', 'activity'],
    ['/runs/run_1', 'activity'],
    ['/approvals', 'approvals'],
    ['/approvals/apr_1', 'approvals'],
    ['/deploy-approvals/apr_1', 'approvals'],
  ] as const)('marks %s as %s', (path, page) => {
    expect(railCurrent(path)).toBe(page)
  })

  it('marks nothing for a path outside the table', () => {
    expect(railCurrent('/settings')).toBeNull()
    expect(railCurrent('/nowhere')).toBeNull()
    expect(railCurrent('/runsx/1')).toBeNull()
  })

  it('lets the rail page a page was opened from win', () => {
    expect(railCurrent('/runs/run_1', 'workflows')).toBe('workflows')
    expect(railCurrent('/deploy-approvals/apr_1', 'activity')).toBe('activity')
    expect(railCurrent('/runs/run_1', 'activity')).toBe('activity')
    expect(railCurrent('/settings', 'workflows')).toBeNull()
  })
})

describe('upFrom', () => {
  it('leads a page under a rail page up to that rail page', () => {
    expect(upFrom('/workflows/uc_1')).toBe('workflows')
    expect(upFrom('/runs/run_1')).toBe('activity')
    expect(upFrom('/approvals/apr_1')).toBe('approvals')
    expect(upFrom('/deploy-approvals/apr_1')).toBe('approvals')
  })

  it('follows where the page was opened from', () => {
    expect(upFrom('/runs/run_1', 'workflows')).toBe('workflows')
    expect(upFrom('/deploy-approvals/apr_1', 'approvals')).toBe('approvals')
  })

  it('has none for a rail page itself, Home or a page outside the three', () => {
    for (const path of ['/', '/workflows', '/activity', '/approvals', '/settings', '/jira']) expect(upFrom(path), path).toBeNull()
  })
})

describe('headerTitle', () => {
  it('names a rail page by its label and a page under one by what it is', () => {
    expect(headerTitle('/')).toBe('Home')
    expect(headerTitle('/activity')).toBe('Activity')
    expect(headerTitle('/approvals')).toBe('Approvals')
    expect(headerTitle('/workflows')).toBe('Workflows')
    expect(headerTitle('/workflows/uc_1')).toBe('Workflow')
    expect(headerTitle('/runs/run_1')).toBe('Run')
    expect(headerTitle('/approvals/apr_1')).toBe('Approval')
    expect(headerTitle('/deploy-approvals/apr_1')).toBe('Approval')
    expect(headerTitle('/settings')).toBe('Settings')
  })
})

describe('opened from', () => {
  it('reads the rail page a link left, and nothing else', () => {
    expect(openedFrom(fromPage('activity'))).toBe('activity')
    expect(openedFrom({ fromList: true })).toBeNull()
    expect(openedFrom({ from: 'elsewhere' })).toBeNull()
    expect(openedFrom(undefined)).toBeNull()
  })
})

describe('the rail’s mode', () => {
  it('is a drawer when narrow, icons when medium or folded, and full otherwise', () => {
    expect(railMode(true, true, false)).toBe('drawer')
    expect(railMode(false, true, false)).toBe('icons')
    expect(railMode(false, false, true)).toBe('icons')
    expect(railMode(false, false, false)).toBe('full')
  })
})
