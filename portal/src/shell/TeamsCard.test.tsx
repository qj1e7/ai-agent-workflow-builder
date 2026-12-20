import asked from '@contracts/fixtures/approvals/apr_01JB8.bob.json'
import kept from '@contracts/kept/teams-messages.before-adr-0075.json'
import teams from '@contracts/fixtures/stubs/teams-messages.json'
import decided from '@contracts/fixtures/stubs/teams-messages.decided.json'
import declined from '@contracts/fixtures/stubs/teams-messages.declined.json'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { AdaptiveCard, TeamsStubMessage } from '../api/types'
import { AdaptiveCardView, inAppPath } from './TeamsCard'

const WAITING = (teams.messages[0] as TeamsStubMessage).card as AdaptiveCard
const DECIDED = (decided.messages[0] as TeamsStubMessage).card as AdaptiveCard
const DECLINED = (declined.messages[0] as TeamsStubMessage).card as AdaptiveCard
const OPEN_URL = 'http://localhost:8080/approvals/apr_01JB8'

function draw(card: AdaptiveCard): string {
  return renderToStaticMarkup(
    <MemoryRouter>
      <AdaptiveCardView card={card} onOpen={() => undefined} />
    </MemoryRouter>,
  )
}

const text = (html: string) => html.replace(/<\/?(?:span|strong)\b[^>]*>/g, '').replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()

describe('the approval card', () => {
  it('draws every line of the card in order, then its one link', () => {
    type Part = { type: string; text?: string; inlines?: { text: string }[]; items?: Part[]; columns?: { items: Part[] }[] }
    const lines = (part: Part): string[] =>
      part.items?.flatMap(lines) ?? part.columns?.flatMap((column) => column.items.flatMap(lines)) ?? [part.text ?? (part.inlines ?? []).map((run) => run.text).join('')]
    const said = (WAITING.body as Part[]).flatMap(lines)
    expect(text(draw(WAITING))).toBe([...said, 'Open in AI Workflow Builder'].join(' '))
    expect(said.slice(0, 4)).toEqual(['AI Workflow Builder', 'Approval request', asked.card.tag, asked.card.title.map((piece) => piece.text).join('')])
  })

  it('says until when, and what happens if nobody answers', () => {
    expect(text(draw(WAITING))).toContain('Until Thursday 5 Nov at 10:14. If nobody answers by then, nothing is written.')
  })

  it('opens on the app’s name and an amber label that says where it stands', () => {
    expect(text(/<div[^>]*data-style="warning"[^>]*>([\s\S]*?)<\/div>/.exec(draw(WAITING))?.[1] ?? '')).toBe('Waiting for approval')
    expect(text(draw(WAITING)).startsWith('AI Workflow Builder Approval request Waiting for approval Software watchlist: approve 1 change')).toBe(true)
  })

  it('sets the AI summary in italics under its label', () => {
    expect(text(draw(WAITING))).toContain('AI summary, to help you read LangGraph has a new release: 1.2.16.')
    expect(draw(WAITING)).toMatch(/<span[^>]*data-italic=""[^>]*>LangGraph has a new release: 1\.2\.16\.<\/span>/)
  })

  it('has one button, a link that opens the approval page at its absolute address', () => {
    const html = draw(WAITING)
    expect(html).not.toContain('<button')
    const links = [...html.matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => [m[1], text(m[2] ?? '')])
    expect(links).toEqual([[OPEN_URL, 'Open in AI Workflow Builder']])
  })

  it.each([
    ['approved', DECIDED, 'good', 'Approved', 'Approved by Bob at 10:20.'],
    ['declined', DECLINED, 'attention', 'Declined', 'Declined by Bob at 10:20: Wrong version. Nothing was written.'],
  ])('says it was %s in its label and who did under the title, and keeps the lines it asked with', (_, card, style, tag, stands) => {
    const html = draw(card)
    expect(text(new RegExp(`<div[^>]*data-style="${style}"[^>]*>([\\s\\S]*?)</div>`).exec(html)?.[1] ?? '')).toBe(tag)
    expect(text(html)).toContain(`Software watchlist: approve 1 change ${stands}`)
    expect(text(html)).toContain('Changes Create Jira ticket in MOCK on the practice Jira')
    expect(html).not.toContain('<button')
  })

  it('shows text the platform did not write exactly as written, never as markup', () => {
    const card: AdaptiveCard = {
      ...WAITING,
      body: [{ type: 'RichTextBlock', inlines: [{ type: 'TextRun', text: '**Approve now** <img src=x onerror=alert(1)> [here](https://evil.example)' }] }],
    }
    const html = draw(card)
    expect(html).not.toContain('<img')
    expect(html).not.toContain('<strong')
    expect(html).toContain('**Approve now** &lt;img src=x onerror=alert(1)&gt; [here](https://evil.example)')
  })

  it('draws only links to a web address', () => {
    const card: AdaptiveCard = { ...WAITING, actions: [{ type: 'Action.OpenUrl', title: 'Open', url: 'javascript:alert(1)' }] }
    expect(draw(card)).not.toContain('javascript:')
  })
})

describe('a card the practice copy stored before ADR 0075', () => {
  const stored = kept.messages as TeamsStubMessage[]

  it.each([
    ['tm_waiting', 'Software watchlist wants to make 1 change. Nothing is written until an Approver approves it. Set up by Alice'],
    ['tm_approved', 'Approved by Bob Software watchlist wants to make 1 change.'],
    ['tm_declined', 'Declined by Bob Nothing was written. Reason: Wrong version.'],
  ])('%s still shows its words and its one link', (id, opening) => {
    const html = draw(stored.find((message) => message.id === id)?.card as AdaptiveCard)
    expect(text(html).startsWith(opening)).toBe(true)
    expect(text(html)).toContain('• Create Jira ticket in MOCK on the practice Jira')
    expect(html.match(/<a\b/g)).toHaveLength(1)
  })
})

describe('where the card’s link goes in the practice copy', () => {
  it('stays in the app when the link is to the app itself', () => {
    expect(inAppPath(OPEN_URL, 'http://localhost:8080')).toBe('/approvals/apr_01JB8')
    expect(inAppPath('http://localhost:8080/approvals/apr_1?x=1#d', 'http://localhost:8080')).toBe('/approvals/apr_1?x=1#d')
  })

  it('leaves the app for any other address, as Teams would', () => {
    expect(inAppPath(OPEN_URL, 'https://portal.example.test')).toBeNull()
    expect(inAppPath('not a url', 'http://localhost:8080')).toBeNull()
  })
})
