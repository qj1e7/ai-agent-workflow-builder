import { describe, expect, it } from 'vitest'
import { recentWorkflows } from './recentWorkflows'

type Row = Parameters<typeof recentWorkflows>[0][number]

const run = (at: string) => ({ at }) as NonNullable<Row['last_run']>
const row = (id: string, over: Partial<Row> = {}): Row => ({ use_case_id: id, name: `Workflow ${id}`, state: 'on', created_at: '2026-12-01T00:00:00Z', last_run: null, deploy_waiting: false, ...over })
const ids = (rows: readonly Row[], count?: number) => recentWorkflows(rows, count).map((one) => one.id)

describe('recentWorkflows', () => {
  it('lists the newest run first, then the newest made among those that have not run', () => {
    const rows = [
      row('old-run', { last_run: run('2026-12-10T00:00:00Z') }),
      row('never-old', { created_at: '2026-12-02T00:00:00Z' }),
      row('new-run', { last_run: run('2026-12-18T00:00:00Z') }),
      row('never-new', { created_at: '2026-12-15T00:00:00Z' }),
    ]
    expect(ids(rows)).toEqual(['new-run', 'old-run', 'never-new', 'never-old'])
  })

  it('keeps a run ahead of a newer workflow that has not run', () => {
    expect(ids([row('fresh', { created_at: '2026-12-19T00:00:00Z' }), row('ran', { last_run: run('2026-11-01T00:00:00Z') })])).toEqual(['ran', 'fresh'])
  })

  it('stops at four', () => {
    const rows = ['a', 'b', 'c', 'd', 'e'].map((id, at) => row(id, { last_run: run(`2026-12-1${at}T00:00:00Z`) }))
    expect(ids(rows)).toEqual(['e', 'd', 'c', 'b'])
  })

  it('never lists a draft, a workflow waiting for approval, or a paused one', () => {
    const rows = [
      row('draft', { state: 'draft', last_run: run('2026-12-18T00:00:00Z') }),
      row('waiting', { state: 'draft', deploy_waiting: true }),
      row('paused', { state: 'paused', last_run: run('2026-12-18T00:00:00Z') }),
      row('outside', { state: 'changed_outside', last_run: run('2026-12-18T00:00:00Z') }),
      row('live'),
    ]
    expect(ids(rows)).toEqual(['live'])
  })

  it('is empty when nothing is live, and breaks a tie by id', () => {
    expect(ids([row('x', { state: 'paused' })])).toEqual([])
    expect(ids([row('b'), row('a')])).toEqual(['a', 'b'])
  })
})
