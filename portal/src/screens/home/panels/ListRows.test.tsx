import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import saved from '../../../../../contracts/fixtures/builder/drafted.list.json'
import agentUseCase from '../../../../../contracts/fixtures/cards/use-case.json'
import watchlistUseCase from '../../../../../contracts/fixtures/builder/use-case.json'
import peopleList from '../../../../../contracts/fixtures/people/list.json'
import statuses from '../../../../../contracts/fixtures/watchlist/statuses.json'
import { ApiProvider } from '../../../api/context'
import { createDevSession } from '../../../api/session'
import type { DraftedItemView, Me, PersonOut, UseCaseView, WatchlistView } from '../../../api/types'
import { InChat } from '../../../ui/fromChat'
import type { PanelItem } from '../../../ui/sidePanel'
import { SoftwareRoute } from '../../software/SoftwarePage'
import { stateOf } from '../../software/software'
import type { LastRun } from '../../workflows/workflow'
import { WorkflowsPage } from '../../workflows/WorkflowsPage'
import { SidePanel } from '../SidePanel'
import { BehindAnswer, CheckWorkflowsAnswer } from '../StateAnswers'

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver'] }
const TEAM = (peopleList.people as PersonOut[]).filter((person) => ['alice', 'bob'].includes(person.id))
const NOW = new Date('2026-11-05T15:00:00+08:00')

const STATUSES = statuses as WatchlistView
const [FIRST] = STATUSES.software
if (!FIRST) throw new Error('the statuses fixture has rows')
/** Every state a software can be in: the fixture's, plus one GitHub can't find and one up to date with no version of ours known. */
const EVERY_SOFTWARE: WatchlistView = {
  ...STATUSES,
  software: [
    ...STATUSES.software,
    { ...FIRST, id: 'sw_gone', name: 'LangServe', status: 'cant_check', not_found: true },
    { ...FIRST, id: 'sw_watching', name: 'Vite', status: 'up_to_date', our_version: null, newest_version: '7.3.6' },
  ],
}
const NOT_CHECKED_ON_ITS_OWN: WatchlistView = { ...EVERY_SOFTWARE, schedule: null }

const lr = (change: Partial<LastRun>): LastRun => ({ run_id: 'run_x', state: 'succeeded', at: '2026-11-05T01:00:00Z', test: false, declined_by: null, decline_reason: null, approved_by: [], proposed: 0, written: 0, tickets: false, you_can_decide: false, you_can_open: false, retryable: false, reason: null, stop: null, ...change })
const AGENT = agentUseCase as UseCaseView
const SCHEDULE = (watchlistUseCase as UseCaseView).schedule
const flow = (id: string, change: Partial<UseCaseView>): UseCaseView => ({ ...AGENT, use_case_id: id, name: `Workflow ${id}`, ...change })
/** Every state a workflow row says: no runs, paused, stopped, a stopped test run, waiting for a yes, declined, written, and the Software watchlist. */
const EVERY_WORKFLOW: UseCaseView[] = [
  flow('uc_new', { schedule: null }),
  flow('uc_paused', { state: 'paused', schedule: SCHEDULE, last_run: lr({}) }),
  flow('uc_stopped', { needs_you: 'stopped', schedule: SCHEDULE, last_run: lr({ state: 'failed', you_can_open: true, retryable: true, reason: 'AgentError' }) }),
  flow('uc_test', { needs_you: 'stopped', last_run: lr({ state: 'failed', you_can_open: true, test: true, reason: 'AgentError' }) }),
  flow('uc_waiting', { schedule: SCHEDULE, last_run: lr({ state: 'awaiting_approval', proposed: 2, tickets: true }) }),
  flow('uc_declined', { last_run: lr({ state: 'rejected', declined_by: 'bob', decline_reason: 'Not this week' }) }),
  flow('uc_written', { last_run: lr({ written: 1, tickets: true, approved_by: ['bob'] }) }),
  { ...(watchlistUseCase as UseCaseView), last_run: lr({ state: 'awaiting_approval', proposed: 1, tickets: true }) },
]

function render(page: ReactNode, { watchlist = EVERY_SOFTWARE, path = '/', useCases = EVERY_WORKFLOW, drafts = [] }: { watchlist?: WatchlistView; path?: string; useCases?: UseCaseView[]; drafts?: DraftedItemView[] } = {}): string {
  const session = createDevSession({ getItem: () => ALICE.id, setItem: () => undefined })
  const scope = session.cacheScope()
  const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  client.setQueryData(['me', scope], ALICE)
  client.setQueryData(['people', scope], TEAM)
  client.setQueryData(['watchlist', scope], watchlist)
  client.setQueryData(['use-cases', scope], useCases)
  client.setQueryData(['drafted', scope, 'list', null], drafts)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[path]}>{page}</MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const panel = (item: PanelItem, watchlist?: WatchlistView) =>
  render(
    <InChat.Provider value>
      <SidePanel item={item} now={NOW} narrow={false} onClose={() => undefined} onOpen={() => undefined} />
    </InChat.Provider>,
    watchlist ? { watchlist } : {},
  )

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()

/** Each row's id and what it says, in the order shown. */
function rowsIn(html: string, attribute: 'data-software-id' | 'data-workflow-id'): [string, string][] {
  return [...html.matchAll(new RegExp(`<li[^>]*${attribute}="([^"]+)"[^>]*>([\\s\\S]*?)</li>`, 'g'))].map((match) => [match[1] ?? '', text(match[2] ?? '')])
}

/** Each workflow row's id, name and state pill. The page draws a row as a table row and the chat as a line, so these are what they share. */
function stateRowsIn(html: string): [string, string, string][] {
  return [...html.matchAll(/<li[^>]*data-workflow-id="([^"]+)"[^>]*>([\s\S]*?)<\/li>/g)].map((match) => [
    match[1] ?? '',
    text(/<b[^>]*>([\s\S]*?)<\/b>/.exec(match[2] ?? '')?.[1] ?? ''),
    text(/<span[^>]*data-life[^>]*>([\s\S]*?)<\/span>/.exec(match[2] ?? '')?.[1] ?? ''),
  ])
}

describe('a list in the chat says what its page says', () => {
  it('lists the watchlist in the panel row for row as the Watchlist page does, urgent first, for every state', () => {
    for (const watchlist of [EVERY_SOFTWARE, NOT_CHECKED_ON_ITS_OWN]) {
      const page = rowsIn(render(<SoftwareRoute now={NOW} />, { watchlist, path: '/software' }), 'data-software-id')
      expect(page).toHaveLength(watchlist.software.length)
      expect(new Set(watchlist.software.map((row) => stateOf(row).words))).toEqual(new Set(['Can’t check', 'Can’t find', 'Newer out', 'Watching', 'Up to date']))
      expect(rowsIn(panel({ kind: 'watchlist' }, watchlist), 'data-software-id')).toEqual(page)
    }
  })

  it('draws the behind card’s rows as the Watchlist page draws them', () => {
    const page = new Map(rowsIn(render(<SoftwareRoute now={NOW} />, { path: '/software' }), 'data-software-id'))
    const card = rowsIn(render(<BehindAnswer now={NOW} say={() => undefined} />), 'data-software-id')
    expect(card.map(([, said]) => said.endsWith('Newer out'))).toEqual([true, true, true])
    for (const [id, said] of card) expect(said).toBe(page.get(id))
  })

  it('lists the workflows in the panel row for row as the Workflows page does, for every state', () => {
    const html = render(<WorkflowsPage heading="Workflows" now={NOW} />, { path: '/workflows' })
    const page = stateRowsIn(html)
    expect(page).toHaveLength(EVERY_WORKFLOW.length)
    const said = rowsIn(html, 'data-workflow-id')
      .map(([, row]) => row)
      .join(' | ')
    for (const state of ['No runs yet', 'Paused', 'Live', 'Waiting for approval', 'Stopped', 'Declined by Bob', 'approved by Bob']) expect(said).toContain(state)
    expect(stateRowsIn(panel({ kind: 'workflows' }))).toEqual(page)
  })

  it('says each row’s last run in the same words on the page and in the chat, whatever the case', () => {
    const lastOf = (html: string) =>
      new Map(
        [...html.matchAll(/<li[^>]*data-workflow-id="([^"]+)"[^>]*>([\s\S]*?)<\/li>/g)].map((match) => [match[1] ?? '', text(/class="cLast"[^>]*>[\s\S]*?<span[^>]*class="[^"]*sub[^"]*"[^>]*>([\s\S]*?)<\/span>/.exec(match[2] ?? '')?.[1] ?? '').toLowerCase()]),
      )
    const page = lastOf(render(<WorkflowsPage heading="Workflows" now={NOW} />, { path: '/workflows' }))
    const chat = rowsIn(panel({ kind: 'workflows' }), 'data-workflow-id')
    expect(chat.length).toBeGreaterThan(0)
    for (const [id, said] of chat) {
      const words = page.get(id) ?? ''
      if (words !== '' && words !== 'no runs yet') expect(said.toLowerCase(), `${id} says its last run in the page's words`).toContain(words)
    }
  })

  it('draws the Workflows card’s rows as the Workflows page draws them', () => {
    const page = stateRowsIn(render(<WorkflowsPage heading="Workflows" now={NOW} />, { path: '/workflows' }))
    const card = stateRowsIn(render(<CheckWorkflowsAnswer useCaseId={null} now={NOW} say={() => undefined} />))
    expect(card).toEqual(page.slice(0, card.length))
    expect(card.length).toBeGreaterThan(0)
  })
})


describe('saved workflows in chat', () => {
  const [item, waiting] = saved.drafted as [DraftedItemView, DraftedItemView]
  const answer = (typed: string, drafts: DraftedItemView[], useCases: UseCaseView[] = []) => render(<CheckWorkflowsAnswer useCaseId={null} typed={typed} now={NOW} say={() => undefined} />, { drafts, useCases })

  it('offers the exact draft and explains why there is no next run', () => {
    const card = answer('When does the morning Hacker News digest run next?', [waiting, item])
    expect(text(card)).toContain('Morning Hacker News digest')
    expect(text(card)).toContain('no next run')
    expect(card).toContain('href="/?drafted=' + item.drafted_id + '"')
    expect(card).not.toContain('no workflows yet')
  })

  it('tells me where to check approval rather than answering a timing question', () => {
    const card = answer('Who needs to approve the Morning Hacker News digest?', [item])
    expect(text(card)).toContain('approval')
    expect(text(card)).not.toContain('next run')
    expect(card).toContain('href="/?drafted=' + item.drafted_id + '"')
  })

  it('keeps punctuation inside the name and matches quoted names as whole words', () => {
    const first = { ...item, name: 'Jira v1.2' }
    const second = { ...item, name: 'Jira v1 2', drafted_id: 'dw_other' }
    const card = answer('When does “Jira v1.2” run next?', [first, second])
    expect(card).toContain('href="/?drafted=' + item.drafted_id + '"')
    expect(answer('When does Jira v1 2 run?', [first])).not.toContain('?drafted=')
    expect(answer('Is Jira v1.20 live?', [first])).not.toContain('?drafted=')
  })

  it('does not choose from duplicate names or a matching workflow and draft', () => {
    const other = { ...item, drafted_id: 'dw_other' }
    const question = 'Is Morning Hacker News digest live?'
    const duplicates = answer(question, [item, other])
    expect(duplicates).not.toContain('?drafted=')
    expect(text(duplicates)).toContain('2 saved drafts')
    expect(answer(question, [item], [flow('uc_named', { name: item.name ?? '' })])).not.toContain('?drafted=')
  })

  it('keeps the draft list reachable without guessing from a fragment', () => {
    const card = answer('When does the morning check run next?', [item, waiting])
    expect(text(card)).toContain('2 saved drafts')
    expect(card).toContain('href="/workflows"')
    expect(card).not.toContain('?drafted=')
    expect(text(answer('List my workflows', []))).toContain('You have no workflows yet.')
  })

  it('takes an Approver to the waiting decision without making one', () => {
    const card = answer('Who approves Release check?', [{ ...waiting, approval_to_decide: 'apr_request' }])
    expect(card).toContain('href="/deploy-approvals/apr_request"')
    expect(card).not.toContain('?drafted=')
    expect(text(card)).toContain('waiting for approval')
  })
})
