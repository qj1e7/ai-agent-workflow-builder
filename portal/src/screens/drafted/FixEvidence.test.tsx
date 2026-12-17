import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import bobSetUp from '../../../../contracts/fixtures/builder/deploy-approval.bob.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { DeployApprovalView } from '../../api/types'
import { DeployApproval } from './DeployApprovalPage'

const BASE = bobSetUp as DeployApprovalView

type Evidence = NonNullable<DeployApprovalView['fix']>
const EVIDENCE: Evidence = {
  fix_id: 'fix_01FIRST',
  run_id: 'run_01JB9',
  use_case_id: 'uc_01JB9',
  asked_by: 'Alice',
  answered_by: null,
  made_by: 'fix_drafter',
  cause: 'GitHub answered, but the “Read release” block couldn’t find the field “tag”.',
  failure_text: 'Stopped before it read anything. “Read release” failed in n8n: Referenced node doesn\'t exist.',
  failed_part: ['Read release'],
  changes: ['Changed “Read release”: the field “tag”.'],
  approvers: [],
  scenarios: [
    { name: 'replay_the_stop', kind: 'replay_the_stop', verdict: 'passed', step: null, why: null },
    { name: 'A newer release', kind: 'newer', verdict: 'passed', step: null, why: null },
    { name: 'No newer release', kind: 'none_newer', verdict: 'failed', step: 'Compare', why: 'It stopped at the Compare block.' },
    { name: 'Late answer', kind: null, verdict: 'not_tried', step: null, why: null },
  ],
  checks: [
    { check: 'inside_the_failed_part', passed: true, words: 'The change stays inside the blocks where the run stopped.' },
    { check: 'every_scenario_passed', passed: false, words: 'All practice cases passed.' },
  ],
  read_list: 'fastapi/fastapi',
}

const view = (over: Partial<DeployApprovalView> = {}): DeployApprovalView => ({ ...BASE, fix: EVIDENCE, ...over })

function draw(v: DeployApprovalView): string {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <DeployApproval view={v} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<(span|bdi)>([^<]*)<\/\1>/g, '$2').replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))
const links = (html: string) => [...html.matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => [text(m[2] ?? ''), m[1]])

describe('the approval page for a fix', () => {
  it('shows n8n’s words for the stop, as the run’s Details show them, and leaves the cause to the card', () => {
    const words = text(draw(view()))
    expect(words).toContain('Why it stopped n8n said: Stopped before it read anything. “Read release” failed in n8n: Referenced node doesn\'t exist.')
    expect(words).not.toContain('The platform could not confirm the cause.')
    expect(text(draw(view({ fix: { ...EVIDENCE, failure_text: '' } })))).not.toContain('n8n said')
    expect(text(draw(view({ fix: { ...EVIDENCE, cause: null } })))).toContain('The platform could not confirm the cause.')
  })

  it('says whose change it fixes', () => {
    const of_a_change = { change_id: 'chg_01CAROL', words: 'Fixes a change that didn’t pass its test run.', made_by: 'Carol', changes: [] }
    expect(text(draw(view({ fix: { ...EVIDENCE, of_a_change } })))).toContain('It fixes Carol’s change.')
  })

  it('shows each scenario with the platform’s verdict, and why one failed', () => {
    const words = text(draw(view()))
    expect(words).toContain('A newer release Passed')
    expect(words).toContain('No newer release Failed')
    expect(words).toContain('It stopped at the Compare block.')
    expect(words).toContain('Late answer Not tried')
  })

  it('names each case of code’s own by its kind’s plain name, as the Check card does, and keeps a name the Scenario writer gave', () => {
    const scenarios = [
      { name: 'happy_path', kind: 'happy_path', verdict: 'passed', step: null, why: null },
      { name: 'approver_says_no', kind: 'approver_says_no', verdict: 'passed', step: null, why: null },
      { name: 'replay_the_stop', kind: 'happy_path', verdict: 'passed', step: null, why: null },
      { name: 'A newer release', kind: 'happy_path', verdict: 'passed', step: null, why: null },
    ] as const
    const words = text(draw(view({ fix: { ...EVIDENCE, scenarios: [...scenarios] } })))
    expect(words).toContain('Normal run Passed An Approver says no Passed Replay the stop Passed A newer release Passed')
    expect(words).not.toMatch(/happy_path|approver_says_no|replay_the_stop/)
  })

  it('shows each of the platform’s checks in its words, passed or not', () => {
    const words = text(draw(view()))
    expect(words).toContain('Passed The change stays inside the blocks where the run stopped.')
    expect(words, 'each scenario already says its verdict, so the all-passed check is not said again').not.toContain('All practice cases passed.')
  })

  it('says the checks are the platform’s, never the AI’s summary', () => {
    expect(text(draw(view()))).toContain('These come from the platform’s own checks, never from an AI’s summary.')
  })

  it('shows Approve and Decline only to someone who may decide, and says why not to a party', () => {
    expect(buttons(draw(view({ you_can_decide: true, why_not: null })))).toContain('Approve and deploy')
    const party = draw(view({ you_can_decide: false, why_not: 'You can’t approve your own work.' }))
    expect(buttons(party)).not.toContain('Approve and deploy')
    expect(text(party)).toContain('You can’t approve your own work.')
  })

  it('leads to its run’s page after the yes, where Deploy to live is', () => {
    const approved = view({ card: { ...BASE.card, state: 'approved' }, approval: { ...BASE.approval, status: 'approved', approved_by: ['Bob'], decided_by: 'Bob' }, you_can_decide: false })
    expect(links(draw({ ...approved, after_yes: { state: 'approved', words: 'An Approver approved it.' } }))).toEqual([['Workflows', '/workflows'], ['Open the run', `/runs/${EVIDENCE.run_id}`]])
  })

  it('shows none of it for a drafted workflow', () => {
    expect(text(draw({ ...BASE, fix: null }))).not.toContain('Why it stopped')
  })
})
