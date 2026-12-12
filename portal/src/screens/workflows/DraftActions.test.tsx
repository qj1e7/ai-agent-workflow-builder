import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import approvalOff from '../../../../contracts/fixtures/builder/planner-deploy.approval-off.json'
import draft from '../../../../contracts/fixtures/builder/use-case.draft.json'
import ready from '../../../../contracts/fixtures/builder/planner-deploy.ready.json'
import testFailed from '../../../../contracts/fixtures/builder/planner-deploy.test-failed.json'
import waiting from '../../../../contracts/fixtures/builder/planner-deploy.waiting.json'
import tried from '../../../../contracts/fixtures/builder/use-case.simulation.json'
import { ApiProvider } from '../../api/context'
import { plannerDeployKey } from '../../api/draftedQueries'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import type { UseCaseSimulationView, UseCaseView } from '../../api/types'
import { DraftActions } from './DraftActions'
import type { LastRun, Viewer } from './workflow'

const ALICE: Viewer = { id: 'alice', operator: true, approver: false }
const BOB: Viewer = { id: 'bob', operator: false, approver: true }
const DRAFT = draft as UseCaseView
const PASSED: LastRun = { run_id: 'run_1', state: 'succeeded', at: '2026-11-14T03:00:00Z', test: true, declined_by: null, decline_reason: null, approved_by: [], proposed: 1, written: 0, tickets: true, you_can_decide: false, you_can_open: false, retryable: false, reason: null, outcome: 'test_passed', stop: null }

const session = createDevSession(null)

const draw = (useCase: UseCaseView, viewer: Viewer = ALICE, planner?: unknown, practice?: UseCaseSimulationView) => {
  const queryClient = new QueryClient()
  if (planner) queryClient.setQueryData(plannerDeployKey(session.cacheScope(), useCase.use_case_id), planner)
  if (practice) queryClient.setQueryData(keys.useCaseSimulation(session.cacheScope(), useCase.use_case_id), practice)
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
  it('has no Test run before its deploy, since Deploy to live tests it first, and says so', () => {
    const html = draw(DRAFT)
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain('A draft. Deploy to live runs a test run first, which writes nothing.')
  })

  it('offers Deploy to live for a workflow the Planner laid out, and never Turn it on', () => {
    const html = draw(DRAFT, ALICE, ready)
    expect(buttons(html)).toEqual(['Deploy to live'])
    expect(buttons(draw({ ...DRAFT, last_run: PASSED }, ALICE, ready)), 'a passed test run no longer turns it on').toEqual(['Deploy to live'])
  })

  /** I6 (ADR 0061, amended 9 Dec 2026): Test run on every draft tries it on practice systems again, beside Deploy to live. */
  describe('Test run on a fresh draft', () => {
    const done = tried as UseCaseSimulationView
    const mayTry: UseCaseSimulationView = { ...done, use_case_id: DRAFT.use_case_id, simulation: { ...done.simulation!, can_try_again: true } }

    it('offers Test run beside Deploy to live once its practice try finished, with Deploy to live the one main button', () => {
      const html = draw(DRAFT, ALICE, ready, mayTry)
      expect(buttons(html)).toEqual(['Test run', 'Deploy to live'])
      expect(html.match(/class="[^"]*_primary_[^"]*"/g)?.length).toBe(1)
    })

    it('offers no Test run while the platform says it can’t start one, or to someone who isn’t an Operator', () => {
      expect(buttons(draw(DRAFT, ALICE, ready, { ...mayTry, simulation: { ...mayTry.simulation!, can_try_again: false } }))).toEqual(['Deploy to live'])
      expect(buttons(draw(DRAFT, ALICE, ready, { ...mayTry, simulation: { ...mayTry.simulation!, state: 'running' } }))).toEqual(['Deploy to live'])
      expect(buttons(draw(DRAFT, BOB, ready, mayTry))).toEqual([])
    })

    it('offers one Test run after a failed deploy: the platform’s own while that would start, else this one when the draft changed since', () => {
      expect(buttons(draw({ ...DRAFT, test_run_refused: null }, ALICE, testFailed, mayTry)), 'never two').toEqual(['Test run', 'Deploy to live'])
      const changed = { ...DRAFT, test_run_refused: 'It changed since its last test. Deploy to live tests it again.' }
      expect(buttons(draw(changed, ALICE, testFailed, mayTry))).toEqual(['Test run', 'Deploy to live'])
    })
  })

  /** Test 21 (ADR 0061, amended 6 Dec 2026, which replaces W16c's refusal). */
  it('offers Test run beside Deploy to live once the deploy’s test run didn’t pass, while the platform says the start would go', () => {
    const html = draw({ ...DRAFT, test_run_refused: null }, ALICE, testFailed)
    expect(buttons(html)).toEqual(['Test run', 'Deploy to live'])
    expect(html.match(/class="[^"]*_primary_[^"]*"/g)?.length, 'Deploy to live stays the one main button').toBe(1)
    const said = text(html)
    expect(said).toContain(
      'The test run stopped, so it never went live. Open the run to see why. Test run tries it again and writes nothing.',
    )
    const wordsId = /<p class="muted" id="([^"]+)"/.exec(html)?.[1]
    expect(html, 'Test run is described by the words').toContain(`aria-describedby="${wordsId ?? 'the words'}"`)
  })

  it('says a passed test run puts nothing live, in place of the failed deploy’s words, and keeps both buttons', () => {
    const passed = 'Test run passed. Deploy to live puts it live.'
    const html = draw({ ...DRAFT, test_run_refused: null, test_run_passed: passed }, ALICE, testFailed)
    expect(buttons(html)).toEqual(['Test run', 'Deploy to live'])
    expect(text(html)).toContain(passed)
    expect(text(html)).not.toContain('didn’t pass')
  })

  it('says why in place of Test run when the platform says the start would make no run, and Deploy to live is the step', () => {
    for (const refused of ['Its last test was over 7 days ago. Deploy to live tests it again.', 'A test run is already going.']) {
      const html = draw({ ...DRAFT, test_run_refused: refused }, ALICE, testFailed)
      expect(buttons(html)).toEqual(['Deploy to live'])
      expect(text(html)).toContain(`The test run stopped, so it never went live. ${refused}`)
      expect(text(html)).not.toContain('Test run tries it again')
    }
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
