import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import drafting from '../../../../contracts/fixtures/builder/drafted.drafting.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import notDrafted from '../../../../contracts/fixtures/builder/drafted.not-drafted.json'
import editChoices from '../../../../contracts/fixtures/planner/answer.edit.choices.json'
import question from '../../../../contracts/fixtures/planner/answer.question.json'
import refused from '../../../../contracts/fixtures/planner/answer.refused.json'
import refusedSwitch from '../../../../contracts/fixtures/planner/answer.refused.switch.json'
import bobHome from '../../../../contracts/fixtures/builder/home.bob.json'
import bobApproval from '../../../../contracts/fixtures/approvals/apr_01JB8.bob.json'
import { ApiProvider } from '../../api/context'
import { draftedKey } from '../../api/draftedQueries'
import { homeKey } from '../../api/homeQueries'
import { createDevSession } from '../../api/session'
import type { DraftedWorkflowView, HomeOut, Me, PlannerReply } from '../../api/types'
import { newCardMemory, type CardMemory } from './cardMemory'
import { Thread } from './Thread'
import { EMPTY, threadReducer } from './threadState'

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver'] }
const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver'] }
const CAROL: Me = { id: 'carol', display: 'Carol', roles: ['operator'] }

function draw(reply: PlannerReply, pending = false, me?: Me, home?: HomeOut, typed = 'what about Redis?'): string {
  let thread = threadReducer(EMPTY, { type: 'sent', text: typed, chat: 'c1' })
  if (!pending) thread = threadReducer(thread, { type: 'answered', reply, typed })
  const session = createDevSession(null)
  const client = new QueryClient()
  if (me) client.setQueryData(['me', session.cacheScope()], me)
  if (home) {
    client.setQueryData(homeKey(session.cacheScope()), home)
    client.setQueryData(['approval', session.cacheScope(), bobApproval.approval_id], bobApproval)
  }
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <Thread thread={thread} now={new Date('2026-11-08T10:00:00+08:00')} page={{ ask: () => undefined, edit: () => undefined, box: () => undefined }} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
const said = (html: string) => /<li[^>]*data-answer[^>]*>([\s\S]*)<\/li>/.exec(html)?.[1] ?? ''

describe('the thread', () => {
  it('shows a status region while the answer is pending, and claims no step', () => {
    const html = draw(question as PlannerReply, true)
    expect(html).toContain('role="status"')
    expect(html).not.toMatch(/Reading|Checking|Looking/)
  })

  it('shows only the Planner’s thinking face and three dots while the answer is pending, with no words on screen', () => {
    const pending = /<li[^>]*>(?:(?!<\/li>)[\s\S])*_dots_[\s\S]*?<\/li>/.exec(draw(question as PlannerReply, true))?.[0] ?? ''
    expect(pending).toMatch(/<svg[^>]*width="26"/)
    expect(pending.match(/<i><\/i>/g)).toHaveLength(3)
    expect(text(pending)).toBe('')
  })

  it('keeps “You:” for a screen reader on the person’s own message', () => {
    expect(draw(question as PlannerReply)).toMatch(/<span class="visually-hidden">You: <\/span>what about Redis\?/)
  })

  it('names the Planner on an answer that is only words, beside its 26 px face, with a colon only a screen reader hears', () => {
    const answer = said(draw({ ...(question as PlannerReply), about_software: [] } as PlannerReply, false, ALICE))
    expect(answer).toMatch(/<svg[^>]*width="26"/)
    expect(answer).toMatch(/>Planner<span class="visually-hidden">:<\/span><\/span>/)
    expect(text(answer)).toMatch(/^Planner : LangGraph is behind\./)
  })

  it('leads a card with the sentence when a question answer offers an Operator actions, not a bubble with buttons in it', () => {
    const answer = said(draw(question as PlannerReply, false, ALICE))
    expect(answer).not.toMatch(/>Planner</)
    expect(answer).toMatch(/<p>LangGraph is behind\.[^<]*<\/p><section[^>]*>/)
    expect(answer).toMatch(/<h3 id="[^"]*">LangGraph<\/h3>/)
  })

  const ownWork = (words: string, phrase: string): PlannerReply => ({
    answer: 'refused', trace_id: null, reason: 'own_work', said: phrase, rest: '',
    parts: [{ text: words, mark: 'cant', reason: 'own_work', note: 'You can’t approve your own work.', choices: [] }],
  })

  it.each([
    ['Would I be allowed to sign it off myself?', 'sign it off myself'],
    ['Can I approve it myself?', 'approve it myself'],
    ['Can we sign off on our own workflow?', 'sign off on our own workflow'],
  ])('answers a standalone policy question directly: %s', (words, phrase) => {
    const answer = said(draw(ownWork(words, phrase), false, ALICE, undefined, words))
    expect(text(answer)).toContain('No. You can’t approve your own work.')
    expect(text(answer)).toContain('another Approver')
    expect(text(answer)).not.toMatch(/I can’t do that part|You wrote|Say it another way|Set up the rest/)
    expect(answer).toContain('>Planner<')
  })

  it('keeps the full refusal card for a command, a mixed request or a proposed remainder', () => {
    const phrase = 'approve it myself'
    for (const words of ['Let me approve it myself.', 'Can I create a ticket and approve it myself?']) {
      expect(text(said(draw(ownWork(words, phrase), false, ALICE, undefined, words)))).toContain('Say it another way')
    }
    const question = 'Can I approve it myself?'
    expect(text(said(draw({ ...ownWork(question, phrase), rest: 'Create a ticket' } as PlannerReply, false, ALICE, undefined, question)))).toContain('Set up the rest')
  })

  it('leads a card with its sentence and no name on screen, which only a screen reader hears', () => {
    const answer = said(draw(refused as PlannerReply))
    expect(answer).toMatch(/<span class="visually-hidden">Planner: <\/span>/)
    expect(answer).toContain('How approvals work')
    expect(answer).not.toMatch(/>Planner</)
  })
})

describe('an ask to turn approval off', () => {
  const SWITCH = 'Only an Admin can change this in Settings, Approval.'
  const reply = refusedSwitch as PlannerReply
  const home = { ...(bobHome as HomeOut), deploy_approvals: [] }

  it('gives an Approver the requests waiting for him under it, to open and decide (team lead, 11 Dec)', () => {
    const answer = said(draw(reply, false, BOB, home))
    expect(text(answer).split(SWITCH), 'the sentence, once').toHaveLength(2)
    expect(answer.match(/data-approval-pill/g), 'the one request that waits for him').toHaveLength(1)
    expect(answer.indexOf('data-approval-pill'), 'under the sentence').toBeGreaterThan(answer.indexOf('Settings, Approval'))
    expect(text(answer), 'nothing is decided in the chat').not.toMatch(/\b(Approve|Decline)\b/)
  })

  it('gives the sentence alone to an Approver nothing waits for, and to an Operator', () => {
    const none = { ...home, approvals: [], approvals_total: 0 }
    expect(said(draw(reply, false, BOB, none))).not.toContain('data-approval-pill')
    const operator = said(draw(reply, false, CAROL, home))
    expect(text(operator)).toContain(SWITCH)
    expect(operator).not.toContain('data-approval-pill')
  })
})

describe('“it” in a request', () => {
  it('means the workflow they picked on the edit card before, when that card offered several', () => {
    const choices = editChoices as PlannerReply
    let thread = threadReducer(EMPTY, { type: 'sent', text: 'make the friday one daily', chat: 'c1' })
    thread = threadReducer(thread, { type: 'answered', reply: choices, typed: 'make the friday one daily' })
    thread = threadReducer(thread, { type: 'sent', text: 'make it daily', chat: 'c1' })
    thread = threadReducer(thread, { type: 'answered', reply: choices, typed: 'make it daily' })
    const memories = new Map<number, CardMemory>()
    const memory = (id: number) => memories.get(id) ?? memories.set(id, newCardMemory()).get(id) ?? newCardMemory()
    const first = thread.messages.find((message) => message.kind === 'reply')?.id ?? 0
    memory(first).edit.keep({ picks: { useCaseId: 'uc_01JC2', day: null, at: null }, phase: { kind: 'open' } })
    const html = renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <Thread thread={thread} now={new Date('2026-11-08T10:00:00+08:00')} page={{ ask: () => undefined, edit: () => undefined, box: () => undefined }} memory={memory} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
    expect(html.match(/Change Weekly closed-ticket summary/g), 'both cards change the workflow they picked').toHaveLength(2)
  })
})

describe('a draft the Planner started', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('counts its working time from the press, so the Planner’s own time is counted too (walkthrough 3)', () => {
    const pressed = Date.parse('2026-12-03T03:52:23Z')
    const view = { ...(drafting as DraftedWorkflowView), started_at: '2026-12-03T03:52:46Z' }
    vi.useFakeTimers({ now: pressed })
    let thread = threadReducer(EMPTY, { type: 'sent', text: 'Every Monday at 9am, list last week’s new bugs', chat: 'c1', at: pressed })
    vi.setSystemTime(pressed + 25_000)
    const started: PlannerReply = { trace_id: null, answer: 'draft_started', drafted_id: view.drafted_id, refused: null, parts: [] }
    thread = threadReducer(thread, { type: 'answered', reply: started, typed: 'Every Monday at 9am, list last week’s new bugs' })
    const session = createDevSession(null)
    const client = new QueryClient()
    client.setQueryData(draftedKey(session.cacheScope(), view.drafted_id), view)
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <Thread thread={thread} now={new Date(pressed + 25_000)} page={{ ask: () => undefined, edit: () => undefined, box: () => undefined }} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
    expect(text(html)).toContain('Working, 25 s')
  })

  it('draws the Planner’s crosses above its card, each can’t with Ask the team, as the set-up card does', () => {
    const typed = 'Every Friday at 5pm, find tickets that mention VPN. Colour them by team.'
    const parts: PlannerReply['parts'] = [
      { text: 'Every Friday at 5pm', mark: 'will_do', reason: null, note: null, choices: [] },
      { text: 'mention VPN', mark: 'cant', reason: 'cant_do', note: 'I can’t search by this yet.', choices: [] },
      { text: 'Colour them by team', mark: 'cant', reason: 'not_followed', note: null, choices: [] },
    ]
    const view = drafting as DraftedWorkflowView
    let thread = threadReducer(EMPTY, { type: 'sent', text: typed, chat: 'c1', at: Date.now() })
    thread = threadReducer(thread, { type: 'answered', reply: { trace_id: null, answer: 'draft_started', drafted_id: view.drafted_id, refused: null, parts }, typed })
    const session = createDevSession(null)
    const client = new QueryClient()
    client.setQueryData(draftedKey(session.cacheScope(), view.drafted_id), view)
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <Thread thread={thread} now={new Date()} page={{ ask: () => undefined, edit: () => undefined, box: () => undefined }} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
    const crosses = text(html.slice(html.indexOf('aria-label="Each part of your request"'), html.indexOf('Drafting it as an n8n workflow')))
    expect(crosses).toContain('Can’t do: “mention VPN” I can’t search by this yet. Ask the team')
    expect(crosses).toContain('Can’t do: “Colour them by team” I didn’t follow this part.')
    expect(crosses, 'a part it does is no cross').not.toContain('Every Friday at 5pm')
    expect(html.indexOf('Each part of your request'), 'above the card').toBeLessThan(html.indexOf('Drafting it as an n8n workflow'))
  })

  it.each([
    ['once it is drafted', { ...(ready as DraftedWorkflowView), revision: 1 }],
    ['while a change to it is drafted', { ...(drafting as DraftedWorkflowView), revision: 2 }],
  ])('gives way to one line that says what to check %s, since the drafter may have built the part', (_when, view) => {
    const typed = 'Every Friday, post each ticket in Slack, and ask an Approver only above 22 records.'
    const parts: PlannerReply['parts'] = [
      { text: 'post each ticket in Slack', mark: 'cant', reason: 'cant_do', note: 'I can’t put results in Slack.', choices: [] },
      { text: 'ask an Approver only above 22 records', mark: 'cant', reason: 'not_followed', note: null, choices: [] },
    ]
    let thread = threadReducer(EMPTY, { type: 'sent', text: typed, chat: 'c1', at: Date.now() })
    thread = threadReducer(thread, { type: 'answered', reply: { trace_id: null, answer: 'draft_started', drafted_id: view.drafted_id, refused: null, parts }, typed })
    const session = createDevSession(null)
    const client = new QueryClient()
    client.setQueryData(draftedKey(session.cacheScope(), view.drafted_id), view)
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <Thread thread={thread} now={new Date()} page={{ ask: () => undefined, edit: () => undefined, box: () => undefined }} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
    expect(text(html)).toContain('The Planner wasn’t sure about “post each ticket in Slack” and “ask an Approver only above 22 records”. Check that the steps cover them.')
    expect(html).not.toContain('Each part of your request')
    expect(text(html)).not.toContain('I can’t put results in Slack.')
  })

  it('draws no crosses above a draft the drafter couldn’t make, so its card says why once, with one Ask the team', () => {
    const typed = 'Every Friday, print the list of tickets we closed this week'
    const view = notDrafted as DraftedWorkflowView
    const parts: PlannerReply['parts'] = [{ text: 'print the list', mark: 'cant', reason: 'cant_do', note: 'I can’t print yet.', choices: [] }]
    let thread = threadReducer(EMPTY, { type: 'sent', text: typed, chat: 'c1', at: Date.now() })
    thread = threadReducer(thread, { type: 'answered', reply: { trace_id: null, answer: 'draft_started', drafted_id: view.drafted_id, refused: null, parts }, typed })
    const session = createDevSession(null)
    const client = new QueryClient()
    client.setQueryData(draftedKey(session.cacheScope(), view.drafted_id), view)
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <Thread thread={thread} now={new Date()} page={{ ask: () => undefined, edit: () => undefined, box: () => undefined }} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
    expect(html).not.toContain('Each part of your request')
    expect(html.match(/>Ask the team</g)).toHaveLength(1)
  })
})
