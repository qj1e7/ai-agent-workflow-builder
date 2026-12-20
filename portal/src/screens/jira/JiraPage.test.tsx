import stubs from '@contracts/fixtures/stubs/mock-jira-tickets.json'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { Me, MockJiraTicket } from '../../api/types'
import { JiraRoute } from './JiraPage'

const ALICE: Me = {
  id: 'alice',
  display: 'Alice',
  roles: ['operator', 'approver'],
}
const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver'] }

const FIRST = { ...(stubs.tickets as MockJiraTicket[])[0], key: 'OPS-142', project: 'OPS' } as MockJiraTicket
const OLDER: MockJiraTicket = {
  ...FIRST,
  key: 'OPS-141',
  title: 'Upgrade FastAPI from 0.115.0 to 0.115.2',
  body: 'FastAPI has 1 new release.',
  created_at: '2026-11-02T02:00:00Z',
  status: 'Done',
  done_at: '2026-11-02T03:00:00Z',
  run_id: 'run_00A',
}

interface Setup {
  readonly tickets?: readonly MockJiraTicket[] | 'error' | 'missing'
  readonly me?: Me
  readonly path?: string
}

function render({ tickets = [FIRST, OLDER], me = ALICE, path = '/jira' }: Setup = {}): string {
  const session = createDevSession(null)
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retryOnMount: false } },
  })
  queryClient.setQueryData(['me', session.cacheScope()], me)
  const key = ['jira-tickets', session.cacheScope()]
  if (tickets === 'error' || tickets === 'missing')
    queryClient
      .getQueryCache()
      .build(queryClient, { queryKey: key })
      .setState({
        status: 'error',
        error: new ApiError(tickets === 'missing' ? 404 : 500, {}),
        fetchStatus: 'idle',
      })
  else queryClient.setQueryData(key, tickets)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/jira/:key?" element={<JiraRoute />} />
          </Routes>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) =>
  html
    .replace(/<[^>]*>/g, ' ')
    .replaceAll('&#x27;', "'")
    .replace(/\s+/g, ' ')
    .trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((match) => text(match[1] ?? ''))
const rowOf = (html: string, key: string) =>
  [...html.matchAll(/<li\b[^>]*data-ticket="([^"]*)"[^>]*>([\s\S]*?)<\/li>/g)].find((match) => match[1] === key)?.[2] ?? ''

describe('the practice Jira page', () => {
  it('lists tickets in a To do box and a Done box, newest first, with each row’s state in a grey or green chip', () => {
    const html = render()
    const keys = [...html.matchAll(/data-ticket="([^"]*)"/g)].map((match) => match[1])
    expect(keys).toEqual(['OPS-142', 'OPS-141'])
    const headings = [...html.matchAll(/<h2\b[^>]*>([\s\S]*?)<\/h2>/g)].map((match) => text(match[1] ?? ''))
    expect(headings).toEqual(['To do 1', 'Done 1'])
    const first = text(rowOf(html, 'OPS-142'))
    expect(first).toContain('OPS-142')
    expect(first).toContain('Upgrade LangGraph from 1.2.14 to 1.2.16')
    expect(first).toContain('from a run')
    expect(first).toContain('3 Nov')
    expect(first).toContain('To Do')
    expect(text(rowOf(html, 'OPS-141'))).toMatch(/Done\b/)
    expect(rowOf(html, 'OPS-142')).toContain('href="/runs/run_01JB8"')
    expect(rowOf(html, 'OPS-141')).toContain('href="/runs/run_00A"')
  })

  it('leaves out a box with no tickets', () => {
    const headings = (html: string) => [...html.matchAll(/<h2\b[^>]*>([\s\S]*?)<\/h2>/g)].map((match) => text(match[1] ?? ''))
    expect(headings(render({ tickets: [FIRST] }))).toEqual(['To do 1'])
    expect(headings(render({ tickets: [OLDER] }))).toEqual(['Done 1'])
  })

  it('opens from the title, a real button, with no Details button and no control inside another', () => {
    const html = render()
    const row = rowOf(html, 'OPS-142')
    expect(buttons(row)).not.toContain('Details of OPS-142')
    expect(row).toMatch(/<button\b[^>]*aria-expanded="false"[^>]*>Upgrade LangGraph/)
    expect(row).not.toMatch(/<button\b[^>]*>(?:(?!<\/button>)[\s\S])*<(a|button)\b/)
  })

  it('shows no run link for a ticket that no run made, such as one made through the API by hand', () => {
    const byHand: MockJiraTicket = { ...FIRST, key: 'OPS-143', run_id: null, proposal_id: null }
    const html = render({ tickets: [byHand, FIRST] })
    expect(rowOf(html, 'OPS-143')).not.toContain('href="/runs/')
    expect(text(rowOf(html, 'OPS-143'))).not.toContain('from a run')
    expect(rowOf(html, 'OPS-142')).toContain('href="/runs/run_01JB8"')
  })

  it('shows Mark done on tickets that are not Done for an Operator', () => {
    const html = render()
    expect(buttons(rowOf(html, 'OPS-142'))).toContain('Mark done OPS-142')
    expect(buttons(rowOf(html, 'OPS-141')).join(' ')).not.toContain('Mark done')
  })

  it('shows no Mark done to an Approver who is not an Operator', () => {
    expect(buttons(render({ me: BOB })).join(' ')).not.toContain('Mark done')
  })

  it('keeps the description out of sight until a ticket is opened', () => {
    const html = render()
    expect(html).not.toContain('Proposed by the AI workflow builder')
    expect(rowOf(html, 'OPS-142')).toContain('aria-expanded="false"')
  })

  it('opens the ticket a link names, with its description, and says the toggle is expanded', () => {
    const html = render({ path: '/jira/OPS-142' })
    expect(text(rowOf(html, 'OPS-142'))).toContain('Proposed by the AI workflow builder')
    expect(text(rowOf(html, 'OPS-142'))).toMatch(/Created \w+ 3 Nov, \d\d?:\d\d/)
    expect(rowOf(html, 'OPS-142')).toContain('aria-expanded="true"')
    expect(rowOf(html, 'OPS-141')).toContain('aria-expanded="false"')
  })

  it('says when a linked ticket is not in the list, and still lists the others', () => {
    const html = render({ path: '/jira/OPS-99' })
    expect(text(html)).toContain('OPS-99 is not in the practice Jira.')
    expect(html).toContain('data-ticket="OPS-142"')
  })

  it('has an empty state', () => {
    const html = render({ tickets: [] })
    expect(text(html)).toContain('No tickets yet. When a run creates one, it shows here.')
    expect(html).not.toContain('data-ticket')
  })

  it('has an error state with Try again', () => {
    const html = render({ tickets: 'error' })
    expect(text(html)).toContain('The tickets could not be loaded.')
    expect(buttons(html)).toContain('Try again')
  })

  it('says the practice Jira is off here, with a way back to Workflows and no Try again, when the platform serves none', () => {
    for (const html of [render({ me: { ...ALICE, practice_jira: false } }), render({ tickets: 'missing' })]) {
      expect(text(html)).toContain('The practice Jira is not on here. This platform uses a real Jira, so ticket links open there.')
      expect(html).toMatch(/<a[^>]*href="\/workflows"[^>]*>Go to Workflows<\/a>/)
      expect(buttons(html)).not.toContain('Try again')
    }
  })

  it('keeps an empty status line on the page so a screen reader hears each message', () => {
    expect(render()).toMatch(/<p[^>]*role="status"[^>]*><\/p>/)
  })

  it('has a level 3 heading for each ticket, under its box’s level 2 heading', () => {
    const html = render()
    expect([...html.matchAll(/<h2\b/g)]).toHaveLength(2)
    expect([...html.matchAll(/<h3\b/g)]).toHaveLength(2)
  })
})
