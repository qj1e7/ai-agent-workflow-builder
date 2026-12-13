import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import bobSetUp from '../../../../contracts/fixtures/builder/deploy-approval.bob.json'
import bobChange from '../../../../contracts/fixtures/builder/deploy-approval.change.bob.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { DeployApprovalView, ExplainFlag } from '../../api/types'
import { DeployApproval } from './DeployApprovalPage'

/**
 * ADR 0055, amended 6 Dec 2026, test 10. A version whose only step after its Ask an Approver step is an HTTP Request counts as no
 * write, so practice passes a case that never reaches the Ask. The safety checker's note says so under What looks risky on the
 * deploy, fix and change approval pages, in its own words and with no block of its own, and the practice line keeps its count.
 */
const NOTE: ExplainFlag = {
  rule: 'not_checked_in_practice',
  block: null,
  what: 'Practice doesn’t check that “Send to API” waits for approval.',
  why: 'A practice case passes even when the run never reaches the approval step.',
  clears: 'note',
  takes: '',
}
const CASE = { verdict: 'passed', expected: 'It reaches the approval step, runs to the end, or ends with nothing new.', happened: 'It ran to the end.', note: null } as const
const PRACTICE: NonNullable<DeployApprovalView['simulation']> = {
  state: 'done',
  started_at: null,
  case_seconds: 60,
  tried: 2,
  passed: 2,
  cases: [
    { kind: 'happy_path', ...CASE },
    { kind: 'approver_says_no', ...CASE },
  ],
  not_tried: [],
  said: null,
  can_try_again: false,
}
const FIX: NonNullable<DeployApprovalView['fix']> = {
  fix_id: 'fix_01STEERED',
  run_id: 'run_01STOPPED',
  use_case_id: 'uc_01REMOVE',
  asked_by: 'Alice',
  answered_by: null,
  made_by: 'fix_drafter',
  cause: 'The condition of “Is it new” read a field the run no longer has.',
  failure_text: '“Is it new” failed in n8n.',
  failed_part: ['Is it new'],
  changes: ['Changed “Is it new”: its condition.'],
  approvers: [],
  scenarios: [{ name: 'replay_the_stop', kind: 'replay_the_stop', verdict: 'passed', step: null, why: null }],
  checks: [{ check: 'every_scenario_passed', passed: true, words: 'All practice cases passed.' }],
  read_list: null,
}

const noted = (base: DeployApprovalView, over: Partial<DeployApprovalView> = {}): DeployApprovalView => ({
  ...base,
  report: { ...base.report, risky: 1, flags: [NOTE] },
  simulation: PRACTICE,
  ...over,
})

function draw(view: DeployApprovalView): string {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <DeployApproval view={view} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const risky = (html: string) => text(/<section[^>]*aria-label="What looks risky"[\s\S]*?<\/section>/.exec(html)?.[0] ?? '')

describe('the note for a step practice no longer checks', () => {
  it.each([
    ['deploy', noted(bobSetUp as DeployApprovalView)],
    ['fix', noted(bobSetUp as DeployApprovalView, { fix: FIX })],
    ['change', noted(bobChange as DeployApprovalView)],
  ])('shows under What looks risky on the %s approval page, in its own words and naming no block of its own', (_, view) => {
    const shown = risky(draw(view))
    expect(shown).toContain(`1 thing looks risky. ${NOTE.what} ${NOTE.why}`)
    expect(shown).not.toContain('In “')
  })

  it('leaves the practice line its count', () => {
    const said = text(draw(noted(bobSetUp as DeployApprovalView)))
    expect(said).toContain('Checked on practice copies: all 2 cases passed')
  })
})
