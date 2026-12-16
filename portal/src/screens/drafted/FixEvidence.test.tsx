import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import bobSetUp from '../../../../contracts/fixtures/builder/deploy-approval.bob.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { DeployApprovalView } from '../../api/types'
import { DeployApproval, deployApprovalPill } from './DeployApprovalPage'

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
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))
const links = (html: string) => [...html.matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => [text(m[2] ?? ''), m[1]])

describe('the approval page for a fix', () => {
  it('says whose request it is, not whose draft', () => {
    const words = text(draw(view()))
    expect(words).toContain('Deploy to live, a fix from Alice’s request')
    expect(words).not.toContain('’s draft')
  })

  it('shows the cause, and the change from what it was to what it becomes', () => {
    const words = text(draw(view()))
    expect(words).toContain('The cause GitHub answered, but the “Read release” block couldn’t find the field “tag”.')
    expect(words).toContain('What it changes Changed “Read release”: the field “tag”.')
  })

  it('shows n8n’s words for the stop under the cause, as the run’s Details show them', () => {
    const words = text(draw(view()))
    expect(words).toContain('The cause GitHub answered, but the “Read release” block couldn’t find the field “tag”. n8n said: Stopped before it read anything. “Read release” failed in n8n: Referenced node doesn\'t exist.')
    expect(text(draw(view({ fix: { ...EVIDENCE, failure_text: '' } })))).not.toContain('n8n said')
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

  it('says which repository joins the read list, and nothing when none does', () => {
    expect(text(draw(view()))).toContain('fastapi/fastapi')
    expect(text(draw(view({ fix: { ...EVIDENCE, read_list: null } })))).not.toContain('read list')
  })

  it('says each change in the platform’s own words, as a change approval does, and never a raw value', () => {
    const changes = ['Changed “Read release”: place from “a/b” to “c/d”.', 'Changed “Edit Fields”: the field “status”.']
    const html = draw(view({ fix: { ...EVIDENCE, changes } }))
    expect(text(html)).toContain('Changed “Read release”: place from “a/b” to “c/d”. Changed “Edit Fields”: the field “status”.')
    expect(text(html)).not.toContain('Field it reads')
    expect(html).not.toContain('<s>')
  })

  it('shows a step’s Approver count on a row of its own, never among the data it reads', () => {
    const approvers = [{ step: 'Ask for a yes', before: 1, after: 2 }]
    const words = text(draw(view({ fix: { ...EVIDENCE, changes: [], approvers } })))
    expect(words).toMatch(/Ask for a yes\s+Approvers it asks\s+1\s+→\s+2/)
    expect(words).not.toContain('No value changed.')
  })

  it('ADR 0070: shows the number a step asks above, as the platform sends it, and never says each run of a step that has one', () => {
    const same = [{ step: 'Ask an Approver', before: 1, after: 2, above_before: 20, above_after: 20 }]
    const words = text(draw(view({ fix: { ...EVIDENCE, changes: [], approvers: same } })))
    expect(words).toMatch(/Ask an Approver\s+Approvers it asks\s+1\s+→\s+2\s+Asks only above 20 records/)
    const moved = [{ step: 'Ask an Approver', before: 1, after: 1, above_before: null, above_after: 30 }]
    expect(text(draw(view({ fix: { ...EVIDENCE, changes: [], approvers: moved } })))).toContain('Asks every time → only above 30 records')
    const one = [{ step: 'Ask an Approver', before: 1, after: 2, above_before: 1, above_after: 1 }]
    expect(text(draw(view({ fix: { ...EVIDENCE, changes: [], approvers: one } })))).toContain('Asks only above 1 record')
    const row = /Ask an Approver\s+Approvers it asks[^.]*?records/.exec(words)?.[0] ?? ''
    expect(row).not.toMatch(/each run|every run/)
    // A step with no number reads as it did.
    const none = [{ step: 'Ask for a yes', before: 1, after: 2 }]
    expect(text(draw(view({ fix: { ...EVIDENCE, changes: [], approvers: none } })))).not.toContain('Asks ')
  })

  it('says who made the change when a person did', () => {
    expect(text(draw(view({ fix: { ...EVIDENCE, made_by: 'person', answered_by: 'Carol' } })))).toContain('Carol answered the question, and the platform made the change from the answer.')
  })

  it('leads a fix of a change with what differs from the version in use: the change’s lines, then the fix’s part', () => {
    const of_a_change = { change_id: 'chg_01CAROL', words: 'Fixes a change that didn’t pass its test run.', made_by: 'Carol', changes: ['Changed “Ask for a yes”: approvers changed.'] }
    const read_list = 'Once it is deployed to live, “acme/new-repo” joins the team’s list of repositories any workflow may read.'
    const words = text(draw(view({ fix: { ...EVIDENCE, of_a_change, read_list } })))
    expect(words).toContain(
      `What differs from the version in use Fixes a change that didn’t pass its test run. ${read_list} From Carol’s change Changed “Ask for a yes”: approvers changed. The fix’s part Changed “Read release”: the field “tag”. The cause`,
    )
    expect(words.split(read_list), 'the read list counts the change’s reads too, so it is never filed under the fix’s part').toHaveLength(2)
    expect(words.indexOf('What differs from the version in use'), 'it leads, before the cause').toBeLessThan(words.indexOf('The cause'))
    expect(words, 'the fix’s part is said once, under the change').not.toContain('What it changes')
  })

  it('keeps the page of a fix of a live version as it was', () => {
    const words = text(draw(view({ fix: { ...EVIDENCE, of_a_change: null } })))
    expect(words).toContain('What it changes Changed “Read release”: the field “tag”.')
    expect(words).not.toMatch(/version in use|The fix’s part/)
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

  it('says where the fix stands after the yes in the words its run’s page shows, with the way to that page', () => {
    const approved = view({ approval: { ...BASE.approval, status: 'approved', approved_by: ['Bob'], decided_by: 'Bob' }, you_can_decide: false })
    const waits = draw({ ...approved, after_yes: { state: 'approved', words: 'An Approver approved it. Deploy it to live to try the fix with a test run, which writes nothing.' } })
    expect(text(waits)).toContain('Approved by Bob. An Approver approved it. Deploy it to live to try the fix with a test run, which writes nothing.')
    expect(text(waits)).not.toContain('Setting it up')
    expect(links(waits), 'Deploy to live is on the run’s page').toEqual([['Workflows', '/workflows'], ['Open the run', `/runs/${EVIDENCE.run_id}`]])
  })

  it('shows the pill of where the fix stands after the yes, never Approved once the test run failed, and never Back on, which the workflow may have left', () => {
    const approved = view({ approval: { ...BASE.approval, status: 'approved', approved_by: ['Bob'], decided_by: 'Bob' }, you_can_decide: false })
    const pills = [
      ['approved', 'Approved'],
      ['testing', 'Testing'],
      ['live', 'Approved'],
      ['test_failed', 'Test failed'],
      ['ended', 'Cancelled'],
    ] as const
    for (const [state, label] of pills) {
      expect(deployApprovalPill({ ...approved, after_yes: { state, words: 'x' } }).label, state).toBe(label)
    }
    expect(deployApprovalPill({ ...approved, after_yes: { state: 'test_failed', words: 'x' } }).tone).toBe('bad')
    expect(deployApprovalPill({ ...approved, after_yes: null }).label, 'a draft with no after-yes keeps Approved').toBe('Approved')
    expect(text(draw({ ...approved, after_yes: { state: 'test_failed', words: 'x' } }))).toContain('Test failed')
  })

  it('leaves a drafted workflow’s approval as it was', () => {
    const words = text(draw({ ...BASE, fix: null }))
    expect(words).toContain('’s draft')
    expect(words).not.toContain('The cause')
  })
})
