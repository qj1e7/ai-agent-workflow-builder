import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import approvalOff from '../../../../contracts/fixtures/builder/planner-deploy.approval-off.json'
import readsOnly from '../../../../contracts/fixtures/builder/planner-deploy.reads-only.json'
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
  it('has no button before the platform says it can be sent, and no line either, so nothing is left to describe a button', () => {
    const html = draw(DRAFT)
    expect(buttons(html)).toEqual([])
    expect(text(html)).toBe('')
    expect(html).not.toContain('A draft. It is checked')
  })

  it('offers Send for approval for a workflow the Planner laid out, and never Turn it on', () => {
    const html = draw(DRAFT, ALICE, ready)
    expect(buttons(html)).toEqual(['Send for approval'])
    expect(buttons(draw({ ...DRAFT, last_run: PASSED }, ALICE, ready)), 'a passed test run no longer turns it on').toEqual(['Send for approval'])
  })

  /** ADR 0066, point 2: a draft has one button, and no Test run. */
  describe('the one button, by what practice showed', () => {
    const done = tried as UseCaseSimulationView
    const withPractice = (simulation: UseCaseSimulationView['simulation']): UseCaseSimulationView => ({ ...done, use_case_id: DRAFT.use_case_id, simulation })
    const sim = done.simulation!
    const passed = sim.cases.filter((one) => one.verdict === 'passed')
    const clear = { ...sim, cases: passed, tried: passed.length, passed: passed.length, not_tried: [] }
    const primaries = (html: string) => html.match(/class="[^"]*_primary_[^"]*"/g)?.length

    it('is Send for approval, the one main button, when every case passed and every step ran', () => {
      const html = draw(DRAFT, ALICE, ready, withPractice(clear))
      expect(buttons(html)).toEqual(['Send for approval'])
      expect(primaries(html)).toBe(1)
    })

    it('has no Test run, whatever the platform says about trying again', () => {
      for (const can_try_again of [true, false]) expect(buttons(draw(DRAFT, ALICE, ready, withPractice({ ...clear, can_try_again })))).not.toContain('Test run')
    })

    it('is still Send for approval when a step never ran, or practice isn’t set up, since both are sent', () => {
      expect(buttons(draw(DRAFT, ALICE, ready, withPractice({ ...clear, not_tried: [{ block: 'Send to the HR API', why: 'It calls a real address.' }] })))).toEqual(['Send for approval'])
      expect(buttons(draw(DRAFT, ALICE, ready, withPractice({ ...sim, state: 'unavailable', cases: [], tried: 0, passed: 0, not_tried: [] })))).toEqual(['Send for approval'])
    })

    it('has no button when a case failed on a Planner layout of our blocks, and the line says the platform team must fix it (amended 13 Dec, point 1)', () => {
      const html = draw(DRAFT, ALICE, ready, withPractice(sim))
      expect(buttons(html), 'Change only changes the schedule, so it is no way to fix a step').toEqual([])
      expect(text(html)).toMatch(/^Check failed at [^.]+\. The platform team needs to fix it\./)
    })

    it('is Try again when the practice copies didn’t answer, so nothing was tried and nothing is sent', () => {
      const silent = { ...sim, state: 'not_run' as const, cases: [], tried: 0, passed: 0, not_tried: [], said: 'It did not answer.', can_try_again: true }
      const html = draw(DRAFT, ALICE, ready, withPractice(silent))
      expect(buttons(html)).toEqual(['Try again'])
      expect(text(html)).toContain('The practice copies didn’t answer, so nothing was tried.')
    })

    it('is Deploy to live while approval is off, and a failed case leaves no button', () => {
      expect(buttons(draw(DRAFT, ALICE, approvalOff, withPractice(clear)))).toEqual(['Deploy to live'])
      expect(buttons(draw(DRAFT, ALICE, approvalOff, withPractice(sim)))).toEqual([])
    })

    it('gives no one but an Operator a button', () => {
      expect(buttons(draw(DRAFT, BOB, ready, withPractice(clear)))).toEqual([])
    })
  })

  it('offers Check again, the one button, once the deploy’s test run didn’t pass, while the platform says the start would go', () => {
    const html = draw({ ...DRAFT, test_run_refused: null }, ALICE, testFailed)
    expect(buttons(html)).toEqual(['Check again'])
    expect(html.match(/class="[^"]*_primary_[^"]*"/g)?.length, 'Check again is the one main button').toBe(1)
    expect(text(html)).toContain('The check stopped, so it never went live. Open the run to see why. Check again tries it again and writes nothing.')
    const wordsId = /<p class="muted" id="([^"]+)"/.exec(html)?.[1]
    expect(html, 'Check again is described by the words').toContain(`aria-describedby="${wordsId ?? 'the words'}"`)
  })

  it('goes back to Send for approval after the 7 days, or while the platform says Check again would make no run', () => {
    for (const refused of ['Its last test was over 7 days ago. Deploy to live tests it again.', 'A test run is already going.']) {
      const html = draw({ ...DRAFT, test_run_refused: refused }, ALICE, testFailed)
      expect(buttons(html)).toEqual(['Send for approval'])
      expect(text(html)).toContain(`The check stopped, so it never went live. ${refused}`)
      expect(text(html)).not.toContain('Check again tries it again')
    }
  })

  it('keeps Check again while the deploy’s check failed and has not passed', () => {
    expect(buttons(draw({ ...DRAFT, test_run_refused: null, test_run_passed: null }, ALICE, testFailed))).toEqual(['Check again'])
  })

  it('says a passed check puts nothing live, in place of the failed deploy’s words, and the button is Send for approval again (amended 13 Dec, point 2)', () => {
    const passed = 'Check passed. Deploy to live puts it live.'
    const html = draw({ ...DRAFT, test_run_refused: null, test_run_passed: passed }, ALICE, testFailed)
    expect(buttons(html)).toEqual(['Send for approval'])
    expect(buttons(draw({ ...DRAFT, test_run_refused: null, test_run_passed: passed }, ALICE, { ...testFailed, approval_off: true }))).toEqual(['Deploy to live'])
    expect(text(html)).toContain(passed)
    expect(text(html)).not.toContain('didn’t pass')
  })

  it('says why one that only reads goes live without an Approver, and the one button deploys', () => {
    expect(text(draw(DRAFT, ALICE, readsOnly))).toContain('It only reads and reports, so it goes live without an Approver.')
    expect(buttons(draw(DRAFT, ALICE, readsOnly))).toEqual(['Deploy to live'])
  })

  it('says the approval is off while it is off, and the one button deploys', () => {
    expect(text(draw(DRAFT, ALICE, approvalOff))).toContain('Approval is off, so it goes live as soon as you deploy it.')
    expect(buttons(draw(DRAFT, ALICE, approvalOff))).toEqual(['Deploy to live'])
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

  it('names each check that failed under “Fix 1 check first”, and leaves out the ones that passed', () => {
    const checks = [
      { state: 'passed', words: 'Jira project MOCK found', system: 'Jira', system_id: null, setting: null },
      { state: 'doesnt_fit', words: 'Jira project MOCK now needs Component/s on new tickets.', system: 'Jira', system_id: null, setting: null },
    ]
    const html = draw(DRAFT, ALICE, { ...ready, can_deploy: false, why_not_deploy: 'Fix 1 check first', checks })
    expect(text(html)).toContain('Fix 1 check first')
    expect(text(html)).toContain('Jira project MOCK now needs Component/s on new tickets.')
    expect(text(html)).not.toContain('Jira project MOCK found')
    expect(text(draw(DRAFT, ALICE, ready)), 'nothing to list while every check passes').not.toContain('Checks before deploy')
  })

  it('is nothing for a workflow that is on, and nothing for someone who isn’t an Operator', () => {
    expect(draw({ ...DRAFT, state: 'on', last_run: PASSED })).toBe('')
    expect(draw(DRAFT, BOB, ready)).toBe('')
  })
})
