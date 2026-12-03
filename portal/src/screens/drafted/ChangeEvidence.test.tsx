import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import bobChange from '../../../../contracts/fixtures/builder/setup-approval.change.bob.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { SetUpApprovalView } from '../../api/types'
import { SetUpApproval } from './SetUpApprovalPage'

const CHANGE = bobChange as SetUpApprovalView

function draw(view: SetUpApprovalView): string {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <SetUpApproval view={view} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))
const links = (html: string) => [...html.matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => [text(m[2] ?? ''), m[1]])

describe('the approval page for a change to a live workflow', () => {
  it('leads with what changed, then the checks, then the rest of the report', () => {
    const words = text(draw(CHANGE))
    expect(words).toContain('Approval of a change, from Carol’s sandbox copy')
    expect(words).toContain('What changed Now runs every Monday at 17:00. Version 1 keeps running until an Approver says yes.')
    const order = ['What changed', 'What the platform checked', 'What it reads, writes and posts'].map((h) => words.indexOf(h))
    expect(order.every((at) => at >= 0)).toBe(true)
    expect(order).toEqual([...order].sort((a, b) => a - b))
  })

  it('says each check as the platform does, and a check that did not pass is not hidden', () => {
    const words = text(draw(CHANGE))
    expect(words).toContain('Did not pass Every scenario passed on practice systems.')
    expect(words).toContain('Passed It passes the safety check.')
    expect(words).toContain('Tried 5 cases on practice systems: 4 passed.')
    expect(words, 'Turn on is not the next step here').not.toContain('Turn on')
  })

  it('offers Approve and Decline to an Approver who may decide, and says nothing about two Approvers for one', () => {
    expect(buttons(draw(CHANGE))).toEqual(expect.arrayContaining(['Approve', 'Decline']))
    expect(text(draw(CHANGE))).not.toContain('Two Approvers')
  })

  it('says two Approvers, one after the other, when the change needs them', () => {
    const two = { ...CHANGE, change: { ...CHANGE.change!, approvers: 2 as const } }
    expect(text(draw(two))).toContain('Two Approvers, one after the other, who are not part of this workflow.')
  })

  it('shows a party why they can’t approve, and no Approve button', () => {
    const party = { ...CHANGE, you_can_decide: false, why_not: 'You made this change, so you can’t approve it.' }
    const html = draw(party)
    expect(text(html)).toContain('You made this change, so you can’t approve it.')
    expect(buttons(html)).not.toContain('Approve')
    expect(buttons(html)).not.toContain('Decline')
  })

  it('says where the change stands after the yes in the words its workflow’s page shows, and never that it is being set up (E-11)', () => {
    const approved = { ...CHANGE, approval: { ...CHANGE.approval, status: 'approved' as const, decided_by: 'Bob' }, you_can_decide: false, set_up: null }
    const failed = draw({ ...approved, after_yes: { state: 'test_failed', words: 'The test run didn’t pass, so the change didn’t go live. Version 1 keeps running.' } })
    expect(text(failed)).toContain('Approved by Bob. The test run didn’t pass, so the change didn’t go live. Version 1 keeps running.')
    expect(text(failed)).not.toContain('Setting it up')
    expect(links(failed), 'the next step is on the workflow’s page').toEqual([['Open the workflow', `/workflows/${CHANGE.change!.use_case_id}`]])
    const live = draw({ ...approved, after_yes: { state: 'live', words: 'Version 2 is live.' } })
    expect(text(live)).toContain('Approved by Bob. Version 2 is live.')
    expect(text(draw({ ...approved, after_yes: null })), 'null is not a state').not.toContain('Setting it up')
  })

  it('is the plain set-up approval when there is no change', () => {
    const words = text(draw({ ...CHANGE, change: null }))
    expect(words).not.toContain('What changed')
    expect(words).toContain('’s draft')
  })
})
