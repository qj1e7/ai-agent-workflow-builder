import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import approvalOff from '../../../../contracts/fixtures/builder/drafted.approval-off.json'
import askAbove from '../../../../contracts/fixtures/builder/drafted.ask-above.json'
import checkNotFound from '../../../../contracts/fixtures/builder/drafted.check-not-found.json'
import discarded from '../../../../contracts/fixtures/builder/drafted.discarded.json'
import drafting from '../../../../contracts/fixtures/builder/drafted.drafting.json'
import inN8n from '../../../../contracts/fixtures/builder/drafted.in-n8n.json'
import leftOut from '../../../../contracts/fixtures/builder/drafted.left-out.json'
import notChanged from '../../../../contracts/fixtures/builder/drafted.not-changed.json'
import notDrafted from '../../../../contracts/fixtures/builder/drafted.not-drafted.json'
import question from '../../../../contracts/fixtures/builder/drafted.question.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import sandboxRefused from '../../../../contracts/fixtures/builder/drafted.sandbox-refused.json'
import simulated from '../../../../contracts/fixtures/builder/drafted.simulated.json'
import waiting from '../../../../contracts/fixtures/builder/drafted.waiting.json'
import { ApiProvider } from '../../api/context'
import { draftedKey } from '../../api/draftedQueries'
import { createDevSession } from '../../api/session'
import type { DraftedWorkflowView } from '../../api/types'
import { ChatProvider } from '../home/ChatProvider'
import { DraftPane } from './DraftPane'
import type { DraftTabId } from './draftTabs'

const scope = createDevSession(null).cacheScope()

function draw(view: DraftedWorkflowView): string {
  const queryClient = new QueryClient()
  queryClient.setQueryData(draftedKey(scope, view.drafted_id), view)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ChatProvider>
            <DraftPane id={view.drafted_id} />
          </ChatProvider>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replaceAll('&quot;', '"').replace(/\s+/g, ' ').trim()
const IDS: readonly DraftTabId[] = ['steps', 'overview', 'safety', 'checks']

/** What one tab holds, whether it is the open one or not. */
function tab(html: string, id: DraftTabId): string {
  const start = html.indexOf(`data-view="${id}"`)
  expect(start, `the ${id} tab is drawn`).toBeGreaterThan(-1)
  const ends = [...IDS.filter((other) => other !== id).map((other) => html.indexOf(`data-view="${other}"`)), html.indexOf('data-bar')].filter((at) => at > start)
  return html.slice(start, Math.min(...ends))
}
const bar = (html: string) => html.slice(html.indexOf('data-bar'))
const buttons = (html: string) => [...html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? ''))
const openTab = (html: string) => /<button type="button"[^>]*aria-pressed="true">(Steps|Overview|Safety check|Checks)/.exec(html)?.[1]
const READY = ready as DraftedWorkflowView
const SIMULATED = simulated as DraftedWorkflowView

describe('the draft pane', () => {
  it('has the revision, the state pill and four tabs in order, each a button that says whether it is pressed', () => {
    const html = draw(READY)
    const head = /^(.*?)<div[^>]*aria-label="Draft sections"/s.exec(html)?.[1] ?? ''
    expect(text(head)).toBe('Revision 2')
    expect([...html.matchAll(/<button type="button"[^>]*aria-pressed="(true|false)">([^<]*)/g)].map((m) => `${m[2]}:${m[1]}`)).toEqual(['Steps:true', 'Overview:false', 'Safety check:false', 'Checks:false'])
  })

  it('opens on Steps for a draft nothing is wrong with, and shows the other tabs hidden', () => {
    const html = draw(READY)
    expect(openTab(html)).toBe('Steps')
    expect(html).not.toMatch(/data-view="steps"[^>]*hidden/)
    for (const id of ['overview', 'safety', 'checks'] as const) expect(html, id).toMatch(new RegExp(`hidden=""[^>]*data-view="${id}"|data-view="${id}"[^>]*hidden`))
  })

  it('opens on Checks when a case failed, with a dot and “(needs you)” on that tab only', () => {
    const html = draw(SIMULATED)
    expect(openTab(html)).toBe('Checks')
    expect([...html.matchAll(/<button type="button"[^>]*aria-pressed="(?:true|false)">([^<]*)<span[^>]*><\/span><span class="visually-hidden"> \(needs you\)/g)].map((m) => m[1])).toEqual(['Checks'])
  })

  it('opens on Overview while the draft asks a question, so the question is in view, with the dot on Overview', () => {
    const html = draw(question as DraftedWorkflowView)
    expect(openTab(html)).toBe('Overview')
    expect(text(tab(html, 'overview'))).toContain('Mondays, at what time?')
    expect(html).not.toMatch(/data-view="overview"[^>]*hidden|hidden=""[^>]*data-view="overview"/)
  })

  it('puts the run line and the canvas under Steps', () => {
    const html = tab(draw(READY), 'steps')
    expect(html).toContain('role="img"')
    expect(text(html)).toContain('Every Monday')
    expect(html).not.toContain('data-in-short')
  })

  it('puts the in-short words, how it was built, and the deploy lines under Overview', () => {
    const html = tab(draw(approvalOff as DraftedWorkflowView), 'overview')
    expect(html).toContain('data-in-short')
    expect(html).toContain('<summary>How it was built</summary>')
    expect(html).toContain('data-deploy')
    expect(text(html)).toContain('Approval is off')
  })

  it('puts the draft’s settings under Overview, drawn even while another tab is open, so a typed number is never lost', () => {
    const view = askAbove as DraftedWorkflowView
    const html = draw(view)
    expect(tab(html, 'overview')).toContain('aria-label="Settings"')
    expect(tab(html, 'overview')).toMatch(/<input[^>]*aria-label="[^"]*"/)
    for (const id of ['steps', 'safety', 'checks'] as const) expect(tab(html, id), id).not.toContain('aria-label="Settings"')
  })

  it('puts the risk notes and the approval steps under Safety check', () => {
    const html = tab(draw(READY), 'safety')
    expect(text(html)).toMatch(/No extra risk notes|looks? risky/i)
    expect(html).toContain('aria-label="Approval steps"')
    expect(tab(draw(READY), 'overview')).not.toContain('aria-label="Approval steps"')
  })

  it('puts the sandbox’s refusal and the checks before deploy under Safety check', () => {
    const refused = tab(draw(sandboxRefused as DraftedWorkflowView), 'safety')
    expect(refused).toContain('data-sandbox')
    expect(text(refused)).toContain('The sandbox refused it')
    const checks = tab(draw(checkNotFound as DraftedWorkflowView), 'safety')
    expect(text(checks)).toContain('langchain-ai/langgraph not found')
  })

  it('puts the practice result and the refinement offer under Checks, and nowhere else', () => {
    const view: DraftedWorkflowView = { ...SIMULATED, refinement: { state: 'offered', said: 'A case failed. I can change the draft where it failed.', rounds: [], revision: null, ends_by: null, can_start: true } }
    const html = draw(view)
    expect(text(tab(html, 'checks'))).toContain('Failed')
    expect(text(tab(html, 'checks'))).toContain('A case failed. I can change the draft where it failed.')
    for (const id of ['steps', 'overview', 'safety'] as const) expect(text(tab(html, id)), id).not.toContain('I can change the draft where it failed')
  })

  it('says there is no check result yet when nothing was tried and nothing is offered', () => {
    expect(text(tab(draw({ ...READY, simulation: null }), 'checks'))).toContain('There is no check result yet.')
  })

  it('draws the problem line, the status line and the one button in the bar at the foot, which no tab holds', () => {
    const html = draw(READY)
    expect(buttons(bar(html))).toEqual(['Ask for a change', 'Edit in the sandbox', 'Send for approval', 'Discard'])
    for (const id of IDS) expect(buttons(tab(html, id)), id).not.toContain('Send for approval')
  })

  it('keeps one button whose word follows who has to approve, as the card did', () => {
    expect(buttons(bar(draw(approvalOff as DraftedWorkflowView)))).toContain('Deploy to live')
    expect(buttons(bar(draw(approvalOff as DraftedWorkflowView)))).not.toContain('Send for approval')
  })

  it('has no separate test button, and the one button is Send for approval beside a failed check as before', () => {
    for (const view of [READY, SIMULATED]) {
      const labels = buttons(bar(draw(view)))
      expect(labels.filter((label) => /test|try it|run a check/i.test(label)), view.name ?? '').toEqual([])
      expect(labels.some((label) => /^(Send for approval|Change|Fix it|Try again)$/.test(label))).toBe(true)
    }
  })

  it('shows what a draft open in n8n says in the status, and its own buttons, as the card did', () => {
    const html = bar(draw(inN8n as DraftedWorkflowView))
    expect(text(html)).toContain('practice keys only')
    expect(buttons(html)).toContain('Done in n8n')
    expect(buttons(html)).not.toContain('Send for approval')
  })

  it('says where a waiting draft stands, and has no Send for approval', () => {
    const html = draw(waiting as DraftedWorkflowView)
    expect(text(tab(html, 'overview'))).toContain('Waiting for an Approver')
    expect(buttons(bar(html))).not.toContain('Send for approval')
  })

  it('says a discarded draft is discarded, and a draft being drafted is still going', () => {
    expect(text(draw(discarded as DraftedWorkflowView))).toContain('Discarded. Nothing went live.')
    expect(draw(drafting as DraftedWorkflowView)).not.toContain('data-view')
  })

  it('shows the actual stage and then the original request when the drafter needs a booking system', () => {
    const view = drafting as DraftedWorkflowView
    expect(text(draw({ ...view, progress: { revision: view.revision, sequence: 3, stage: 'validating' } }))).toContain('Checking the workflow')
    const words = 'Reserve a room every Friday for ten people'
    const html = draw({ ...view, state: 'not_drafted', words, missing: 'booking_system' })
    expect(text(html)).toContain(words)
    expect(text(html)).toContain('Nothing was booked.')
    expect(text(html)).not.toMatch(/couldn’t draft|Ask the team|Reply with|Edit your request/)
  })

  it('says above the tabs that a change wasn’t made, whichever tab is open, and keeps every way forward', () => {
    const html = draw(notChanged as DraftedWorkflowView)
    const top = html.slice(0, html.indexOf('data-view="steps"'))
    expect(text(top)).toContain('I couldn’t make that change. The draft is as it was.')
    expect(buttons(bar(html))).toEqual(['Ask for a change', 'Edit in the sandbox', 'Send for approval', 'Discard'])
  })

  it('names above the tabs a part the Planner left out of the request, in their words, so it never reads as part of the draft (C09)', () => {
    const html = draw(leftOut as DraftedWorkflowView)
    const top = html.slice(0, html.indexOf('data-view="steps"'))
    expect(text(top)).toContain('The Planner wasn’t sure about “send a fax”. Check that the steps cover it.')
    expect(text(draw(READY))).not.toContain('wasn’t sure about')
    expect(text(draw({ ...(leftOut as DraftedWorkflowView), state: 'deployed' }))).toContain('The Planner wasn’t sure about “send a fax”, so the steps may not cover it.')
  })

  it('is never blank for a draft that couldn’t be made: the title says so, and Ask the team is there', () => {
    const html = draw(notDrafted as DraftedWorkflowView)
    expect(buttons(html)).toEqual(['Ask the team'])
    expect(text(html)).toContain('Include what starts the workflow, which app to use and the result you need.')
  })
})
