import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import approvalOff from '../../../../contracts/fixtures/builder/planner-deploy.approval-off.json'
import draft from '../../../../contracts/fixtures/builder/use-case.draft.json'
import ready from '../../../../contracts/fixtures/builder/planner-deploy.ready.json'
import testFailed from '../../../../contracts/fixtures/builder/planner-deploy.test-failed.json'
import waiting from '../../../../contracts/fixtures/builder/planner-deploy.waiting.json'
import { ApiProvider } from '../../api/context'
import { plannerDeployKey } from '../../api/draftedQueries'
import { createDevSession } from '../../api/session'
import type { UseCaseView } from '../../api/types'
import { DraftActions } from './DraftActions'
import type { LastRun, Viewer } from './workflow'

const ALICE: Viewer = { id: 'alice', operator: true, approver: false }
const BOB: Viewer = { id: 'bob', operator: false, approver: true }
const DRAFT = draft as UseCaseView
const PASSED: LastRun = { run_id: 'run_1', state: 'succeeded', at: '2026-11-14T03:00:00Z', test: true, declined_by: null, decline_reason: null, approved_by: [], proposed: 1, written: 0, tickets: true, you_can_decide: false, you_can_open: false, retryable: false, reason: null, outcome: 'test_passed', stop: null }

const session = createDevSession(null)

const draw = (useCase: UseCaseView, viewer: Viewer = ALICE, planner?: unknown) => {
  const queryClient = new QueryClient()
  if (planner) queryClient.setQueryData(plannerDeployKey(session.cacheScope(), useCase.use_case_id), planner)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <DraftActions useCase={useCase} viewer={viewer} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))

describe('a draft on its page and in the panel', () => {
  it('has no Test run, since only Deploy to live tests a draft, and says so', () => {
    const html = draw(DRAFT)
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain('A draft. Deploy to live runs a test run first, which writes nothing.')
  })

  it('offers Deploy to live for a workflow the Planner laid out, and never Turn it on', () => {
    const html = draw(DRAFT, ALICE, ready)
    expect(buttons(html)).toEqual(['Deploy to live'])
    expect(buttons(draw({ ...DRAFT, last_run: PASSED }, ALICE, ready)), 'a passed test run no longer turns it on').toEqual(['Deploy to live'])
  })

  it('says what to do once the deploy’s test run didn’t pass, with Deploy to live to test it again (W16c)', () => {
    const html = draw(DRAFT, ALICE, testFailed)
    expect(buttons(html)).toEqual(['Deploy to live'])
    expect(text(html)).toContain(
      'The test run didn’t pass, so it never went live. The workflow stays as it was. Open the run to see why it stopped. Deploy to live runs a new test run, which writes nothing.',
    )
  })

  it('says the approval is off beside Deploy to live while the switch is off', () => {
    expect(text(draw(DRAFT, ALICE, approvalOff))).toContain('Approval is off, so it goes live as soon as you deploy it.')
  })

  it('puts where the deploy stands in place of the button while it waits for an Approver', () => {
    const html = draw(DRAFT, ALICE, waiting)
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain('Waiting for an Approver. You can’t approve your own draft.')
  })

  it('says why it can’t be deployed in place of the button, never a dead one', () => {
    const html = draw(DRAFT, ALICE, { ...ready, can_deploy: false, why_not_deploy: 'This platform isn’t connected to n8n, so nothing can go live.' })
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain('This platform isn’t connected to n8n, so nothing can go live.')
  })

  it('is nothing for a workflow that is on, and nothing for someone who isn’t an Operator', () => {
    expect(draw({ ...DRAFT, state: 'on', last_run: PASSED })).toBe('')
    expect(draw(DRAFT, BOB, ready)).toBe('')
  })
})
