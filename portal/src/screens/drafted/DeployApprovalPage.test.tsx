import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import bobSetUp from '../../../../contracts/fixtures/builder/deploy-approval.bob.json'
import bobAgain from '../../../../contracts/fixtures/builder/deploy-approval.again.bob.json'
import bobChange from '../../../../contracts/fixtures/builder/deploy-approval.change.bob.json'
import draftUseCase from '../../../../contracts/fixtures/builder/use-case.draft.json'
import { ApiProvider } from '../../api/context'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import type { DeployApprovalView, UseCaseView } from '../../api/types'
import { DeployApproval, deployApprovalPill, NO_ADDRESS } from './DeployApprovalPage'

/**
 * Walkthrough 2, E-13 and G-04: after the yes, Bob's set-up approval said "Set up as a draft." once the workflow was on, and his
 * change approval's pill said "Back on" while the workflow was paused. The page keeps what the approval decided, and says where the
 * workflow stands now from the workflow itself.
 */
const scope = createDevSession(null).cacheScope()
const WORKFLOW = 'uc_01JDRAFTRELEASE'
const workflow = (state: UseCaseView['state']): UseCaseView => ({ ...(draftUseCase as UseCaseView), use_case_id: WORKFLOW, name: 'Release check', state, needs_you: null })

function draw(view: DeployApprovalView, now: UseCaseView | null, at = new Date('2026-12-04T15:00:00+08:00')): string {
  const queryClient = new QueryClient()
  if (now) queryClient.setQueryData(keys.useCase(scope, now.use_case_id), now)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <DeployApproval view={view} now={at} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()

const deployAt = (state: NonNullable<DeployApprovalView['deploy']>['state'], over: Partial<NonNullable<DeployApprovalView['deploy']>> = {}): DeployApprovalView => ({
  ...(bobSetUp as DeployApprovalView),
  approval: { ...(bobSetUp as DeployApprovalView).approval, status: 'approved', decided_by: 'Bob' },
  you_can_decide: false,
  deploy: { ...(bobSetUp as DeployApprovalView).deploy!, state, approved_by: 'Bob', use_case_id: WORKFLOW, ...over },
})
const SET_UP = deployAt('on')
const CHANGE_LIVE: DeployApprovalView = {
  ...(bobChange as DeployApprovalView),
  approval: { ...(bobChange as DeployApprovalView).approval, status: 'approved', decided_by: 'Bob' },
  you_can_decide: false,
  after_yes: { state: 'live', words: 'Version 2 is live.' },
}

describe('a deploy approval after the yes', () => {
  it('says who approved it and that it is on, then where the workflow stands now, from the workflow itself', () => {
    const words = text(draw(SET_UP, workflow('on')))
    expect(words).toContain('Approved by Bob, and deployed to live. The test run passed, so it’s on.')
    expect(words).toContain('Now On')
  })

  it('says where it is paused when it was paused since', () => {
    expect(text(draw(SET_UP, workflow('paused')))).toContain('Now Paused')
  })

  it('says it is being deployed while the platform moves it, with no way to a workflow yet', () => {
    const words = text(draw(deployAt('moved', { use_case_id: null }), null))
    expect(words).toContain('It’s being deployed to live now.')
    expect(words).not.toContain('Open it')
  })

  it('says why a test run that failed left it off, and that nothing went live', () => {
    const words = text(draw(deployAt('test_failed', { words: 'The test run didn’t pass, so it never went live. The workflow stays as it was.', use_case_id: null }), null))
    expect(words).toContain('The test run didn’t pass, so it never went live. The workflow stays as it was.')
  })

  it('says when it went live with approval off', () => {
    const view = deployAt('on', { approval: 'off', approved_by: null, approval_off_by: 'Bob' })
    expect(text(draw(view, workflow('on')))).toContain('Deployed to live with approval off. The test run passed, so it’s on.')
  })
})

describe('the deploy approval page an Approver reads', () => {
  const view = bobSetUp as DeployApprovalView
  const shown = text(draw(view, null))

  it('is headed by whose draft it is, and says it needs the Approver’s yes to go live', () => {
    expect(shown).toContain('Deploy to live, from Carol’s draft')
    expect(shown).toContain('This needs your approval to go live.')
  })

  it('leads with In short, then what it reads and changes with each system’s address and account, and each write’s words', () => {
    expect(shown.indexOf('What it reads and changes')).toBeGreaterThan(shown.indexOf('This needs your approval'))
    expect(shown).toContain('GitHub https://api.github.com')
    expect(shown).toContain('Jira https://jira.example.test, as bot@example.test')
    expect(shown).toContain('Make the ticket Waits for an Approver')
    expect(shown.indexOf('What looks risky')).toBeGreaterThan(shown.indexOf('What it reads and changes'))
  })

  it('says a system has no address set, never an empty one', () => {
    const unset: DeployApprovalView = { ...view, systems: [{ system: 'Slack', address: null, account: 'bot' }] }
    expect(text(draw(unset, null))).toContain(`Slack ${NO_ADDRESS}, as bot`)
  })

  it('says under a system who renewed its key last and when, and nothing under one nobody renewed', () => {
    const jira = { system: 'Jira', address: 'https://jira.example.test', account: 'bot@example.test' }
    const renewed: DeployApprovalView = { ...view, systems: [{ ...jira, renewed_by: 'Carol', renewed_at: '2026-12-04T02:02:00Z' }] }
    expect(text(draw(renewed, null))).toContain('Jira https://jira.example.test, as bot@example.test Key renewed by Carol, today 10:02.')
    expect(shown).not.toContain('Key renewed')
  })

  describe('What looks risky', () => {
    const note = (block: string, what: string) => ({ rule: 'operation_off', block, what, why: 'n8n’s own blocks don’t ask for approval on each run.', clears: 'note', takes: '' }) as const
    const withNotes = (count: number): DeployApprovalView => {
      const base = bobSetUp as DeployApprovalView
      return { ...base, report: { ...base.report, flags: Array.from({ length: count }, (_, at) => note(`Block ${String(at)}`, `Does something ${String(at)}`)) } }
    }
    const risky = (view: DeployApprovalView) => text(/<section[^>]*aria-label="What looks risky"[\s\S]*?<\/section>/.exec(draw(view, null))?.[0] ?? '')

    it.each([
      [0, 'What looks risky Nothing looks risky.'],
      [1, 'What looks risky 1 thing looks risky. Does something 0 In “Block 0” . n8n’s own blocks don’t ask for approval on each run.'],
    ])('with %i risk notes reads the count, then each note’s what, where and why, and nothing about clearing it', (count, said) => {
      expect(risky(withNotes(count))).toBe(said)
    })

    it('counts three and lists three', () => {
      const said = risky(withNotes(3))
      expect(said.startsWith('What looks risky 3 things look risky.')).toBe(true)
      for (const at of [0, 1, 2]) expect(said).toContain(`Does something ${String(at)} In “Block ${String(at)}” .`)
    })
  })

  it('says when some paths skip the Ask an Approver step', () => {
    const skipping: DeployApprovalView = { ...view, writes: [{ block: 'Make the ticket', asked: false, words: 'Some paths skip the Ask an Approver step' }] }
    expect(text(draw(skipping, null))).toContain('Make the ticket Some paths skip the Ask an Approver step')
  })

  it('walk 8: shows the Approver the practice cases the Operator saw, and the Ask an Approver step with who approves', () => {
    const failedCase = { kind: 'happy_path', verdict: 'failed', expected: 'It reaches the approval step.', happened: 'It ended with nothing new.', note: null } as const
    const withCases: DeployApprovalView = {
      ...view,
      approvers: 2,
      simulation: { state: 'done', started_at: null, case_seconds: 60, tried: 1, passed: 0, cases: [failedCase], not_tried: [], said: null, can_try_again: false },
    }
    const said = text(draw(withCases, null))
    expect(said).toContain('Tried 1 case on practice systems: 0 passed.')
    expect(said).toContain('Failed Normal run')
    expect(said).toContain('A failed case doesn’t stop Deploy to live. You decide.')
    expect(said).toContain('Who approves each run')
    expect(said).toContain('2 Approvers but Carol, one after the other, in the Portal.')
    expect(said.indexOf('Tried 1 case')).toBeLessThan(said.indexOf('What it reads and changes'))
  })

  it('W12a: says a step after a proposal asks only when a run proposes a change, as the workflow page does', () => {
    const said = text(draw({ ...view, approvers: 1, asks_on_each_run: false }, null))
    expect(said).toContain('Who approves a run that proposes a change')
    expect(said).not.toContain('Who approves each run')
    expect(said).toContain('Any Approver but Carol, in the Portal. A run that proposes nothing isn’t asked.')
  })

  it('walk 8: says nothing of cases or an Ask step when the platform sent none', () => {
    const said = text(draw({ ...view, simulation: null, approvers: null }, null))
    expect(said).not.toContain('practice systems')
    expect(said).not.toContain('Who approves each run')
  })

  it('offers one primary action, Approve and deploy, and Decline, with the reasons the platform lists', () => {
    const html = draw(view, null)
    expect(html).toContain('Approve and deploy')
    expect(html).toContain('Decline')
    expect(html).not.toMatch(/>Approve</)
  })

  it('says Nothing went live in every gone state', () => {
    for (const status of ['expired', 'withdrawn', 'replaced'] as const) {
      expect(text(draw({ ...view, approval: { ...view.approval, status }, you_can_decide: false, deploy: null }, null)), status).toContain('Nothing went live.')
    }
  })
})

describe('a change’s approval after the yes', () => {
  it('never says the workflow is back on while it is paused', () => {
    const words = text(draw(CHANGE_LIVE, workflow('paused')))
    expect(words).not.toContain('Back on')
    expect(words).toContain('Approved by Bob. Version 2 is live.')
    expect(words).toContain('Now Paused')
  })

  it('says what a change reads and changes in the report’s words, as before it deploys the same way', () => {
    const words = text(draw(bobChange as DeployApprovalView, null))
    expect(words).toContain('What it reads and changes')
    expect(words).not.toContain('Waits for an Approver')
  })

  it('wears the approval’s own pill once its version is live, never a state the workflow may have left', () => {
    expect(deployApprovalPill(CHANGE_LIVE)).toEqual({ label: 'Approved', tone: 'ok' })
  })

  it('says the old version keeps running only while the yes is awaited, never beside Version 2 is live (walk 5, H1-06)', () => {
    const base = (bobChange as DeployApprovalView).change!.base_version
    expect(text(draw(bobChange as DeployApprovalView, null))).toContain(`Version ${base} keeps running until an Approver says yes.`)
    const live = text(draw(CHANGE_LIVE, workflow('on')))
    expect(live).toContain('Version 2 is live.')
    expect(live).not.toContain('keeps running until an Approver says yes')
  })
})

describe('the deploy approval page for Deploy to live again (DG15b)', () => {
  const view = bobAgain as DeployApprovalView
  const shown = text(draw(view, null))
  const LINE = 'Jira: https://acme.atlassian.net as ops@acme.test, now https://acme-new.atlassian.net as ops@acme.test'

  it('is titled for the system that changed, not for a draft', () => {
    expect(shown).toContain('Deploy to live again, after a system changed')
    expect(shown).not.toContain('from Carol’s draft')
    expect(shown).not.toContain('This needs your approval to go live.')
  })

  it('leads with what changed, then says the workflow itself did not, then the usual sections and the decision', () => {
    const at = (words: string) => shown.indexOf(words)
    expect(shown).toContain(LINE)
    expect(at('What changed')).toBeLessThan(at(LINE))
    expect(at(LINE)).toBeLessThan(at('The workflow itself didn’t change.'))
    expect(at('The workflow itself didn’t change.')).toBeLessThan(at('What it reads and changes'))
    expect(at('What looks risky')).toBeLessThan(at('Approve and deploy'))
    expect(at('Approve and deploy')).toBeLessThan(at('What the platform added and checked'))
  })

  it('offers Approve and deploy and Decline to the Approver who may decide', () => {
    const html = draw(view, null)
    expect(html).toContain('Approve and deploy')
    expect(html).toContain('Decline')
  })

  it('draws no What changed for an ordinary draft', () => {
    expect(text(draw(bobSetUp as DeployApprovalView, null))).not.toContain('What changed')
  })

  it('says it stays off when a draft was declined', () => {
    const declined: DeployApprovalView = { ...view, approval: { ...view.approval, status: 'declined', decided_by: 'Bob' }, you_can_decide: false }
    expect(text(draw(declined, null))).toContain('Declined by Bob. It stays off.')
  })
})
