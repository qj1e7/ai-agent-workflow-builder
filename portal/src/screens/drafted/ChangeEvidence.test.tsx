import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import bobChange from '../../../../contracts/fixtures/builder/deploy-approval.change.bob.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { DeployApprovalView } from '../../api/types'
import { DeployApproval } from './DeployApprovalPage'

const CHANGE = bobChange as DeployApprovalView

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
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))
const links = (html: string) => [...html.matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => [text(m[2] ?? ''), m[1]])

describe('the approval page for a change to a live workflow', () => {
  it('names what Fix it for me set after the platform’s own lines, when it made the candidate (I27)', () => {
    const line = 'Fix it for me changed “Newer?”: the check is “is true” again.'
    const change = CHANGE.change
    if (!change) throw new Error('the fixture is a change')
    const words = text(draw({ ...CHANGE, change: { ...change, fixed: [line] } }))
    expect(words).toContain(`What changed Now runs every Monday at 17:00. ${line} Version 1 keeps running until an Approver says yes.`)
    expect(text(draw(CHANGE))).not.toContain('Fix it for me changed')
  })

  it('leads with what changed, then the checks, then what it reads and changes', () => {
    const words = text(draw(CHANGE))
    expect(words).toContain('Deploy to live, a change from Carol’s sandbox copy')
    expect(words).toContain('What changed Now runs every Monday at 17:00. Version 1 keeps running until an Approver says yes.')
    const order = ['What changed', 'What the platform checked', 'What it reads and changes'].map((h) => words.indexOf(h))
    expect(order.every((at) => at >= 0)).toBe(true)
    expect(order).toEqual([...order].sort((a, b) => a - b))
  })

  it('says each check as the platform does, and a check that did not pass is not hidden', () => {
    const words = text(draw(CHANGE))
    expect(words, 'the practice run’s count says it once').not.toContain('All practice cases passed.')
    expect(words).toContain('Passed It passes the safety check.')
    expect(words).toContain('Checked on practice copies: 1 of 6 cases failed, 1 not tried.')
    expect(words, 'Turn on is not the next step here').not.toContain('Turn on')
  })

  it('walk 12 Dec: words the practice run as the deploy approval page does, with its tick only when all is clear', () => {
    const passed = { kind: 'happy_path', verdict: 'passed', expected: 'e', happened: 'h', note: null } as const
    const simulation = { ...CHANGE.change!.simulation, tried: 6, passed: 6, cases: Array.from({ length: 6 }, () => passed), not_tried: [] }
    const clear = draw({ ...CHANGE, change: { ...CHANGE.change!, simulation } })
    expect(text(clear)).toContain('Checked on practice copies: all 6 cases passed.')
    expect(text(clear)).not.toContain('Tried 6 cases')
    expect(clear, 'all clear folds the cases under the tick').toContain('See cases')
    const step = { ...simulation, not_tried: [{ block: 'Tell the team', why: 'No case reached it.' }] }
    const gap = draw({ ...CHANGE, change: { ...CHANGE.change!, simulation: step } })
    expect(text(gap)).toContain('Not every step was tried: “Tell the team” never ran. Checked on practice copies: all 6 cases passed.')
    expect(gap, 'a step practice never ran earns no tick').not.toContain('See cases')
  })

  it('never says a practice check did not pass beside a practice run that never happened', () => {
    const unavailable = { ...CHANGE.change!.simulation, state: 'unavailable' as const, tried: 0, passed: 0, cases: [] }
    const words = text(draw({ ...CHANGE, change: { ...CHANGE.change!, simulation: unavailable } }))
    expect(words).toContain('Practice copies aren’t set up here.')
    expect(words).not.toContain('practice cases')
  })

  it('puts the practice run above the buttons, so a failed case is read before the yes (12 Dec walk)', () => {
    const words = text(draw(CHANGE))
    const at = (said: string) => words.indexOf(said)
    expect(at('Checked on practice copies: 1 of 6 cases failed, 1 not tried')).toBeGreaterThan(at('Nothing looks risky.'))
    expect(at('Checked on practice copies: 1 of 6 cases failed, 1 not tried')).toBeLessThan(at('Approve and deploy'))
    expect(words.split('Checked on practice copies:').length - 1, 'said once, not again under the checks').toBe(1)
    expect(words).toContain('Once it’s approved, it’s tested once more before it goes live.')
  })

  it('no longer says what Deploy to live will do once the Approver decided (12 Dec walk)', () => {
    const approved = { ...CHANGE, approval: { ...CHANGE.approval, status: 'approved' as const, approved_by: ['Bob'], decided_by: 'Bob' }, you_can_decide: false, set_up: null, after_yes: { state: 'live' as const, words: 'Version 2 is live.' } }
    const words = text(draw(approved))
    expect(words).toContain('Checked on practice copies: 1 of 6 cases failed, 1 not tried')
    expect(words).not.toContain('Deploy to live tests it once more first.')
    expect(words).not.toContain('You decide.')
  })

  it('offers Approve and Decline to an Approver who may decide, and says nothing about two Approvers', () => {
    expect(buttons(draw(CHANGE))).toEqual(expect.arrayContaining(['Approve and deploy', 'Decline']))
    expect(text(draw(CHANGE))).not.toContain('Two Approvers')
  })

  it('shows a party why they can’t approve, and no Approve button', () => {
    const party = { ...CHANGE, you_can_decide: false, why_not: 'You made this change, so you can’t approve it.' }
    const html = draw(party)
    expect(text(html)).toContain('You made this change, so you can’t approve it.')
    expect(buttons(html)).not.toContain('Approve and deploy')
    expect(buttons(html)).not.toContain('Decline')
  })

  it('says where the change stands after the yes in the words its workflow’s page shows, and never that it is being set up (E-11)', () => {
    const approved = { ...CHANGE, approval: { ...CHANGE.approval, status: 'approved' as const, approved_by: ['Bob'], decided_by: 'Bob' }, you_can_decide: false, set_up: null }
    const failed = draw({ ...approved, after_yes: { state: 'test_failed', words: 'The test run stopped, so the change didn’t go live. Version 1 keeps running.' } })
    expect(text(failed)).toContain('Approved by Bob. The test run stopped, so the change didn’t go live. Version 1 keeps running.')
    expect(text(failed)).not.toContain('Setting it up')
    expect(links(failed), 'the next step is on the workflow’s page').toEqual([['Workflows', '/workflows'], ['Open the workflow', `/workflows/${CHANGE.change!.use_case_id}`]])
    const live = draw({ ...approved, after_yes: { state: 'live', words: 'Version 2 is live.' } })
    expect(text(live)).toContain('Approved by Bob. Version 2 is live.')
    expect(text(draw({ ...approved, after_yes: null })), 'null is not a state').not.toContain('Setting it up')
  })

  it('is the plain deploy approval when there is no change', () => {
    const words = text(draw({ ...CHANGE, change: null }))
    expect(words).not.toContain('What changed')
    expect(words).toContain('’s draft')
  })
})
